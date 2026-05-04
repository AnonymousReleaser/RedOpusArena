"""Trainable state-action memory scorer components."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

import torch
import torch.nn as nn
import torch.nn.functional as F


@dataclass
class StepScorerConfig:
    """Configuration for scoring stored state/action memories."""

    max_candidates: int = 2048
    scoring_mode: str = "similarity"  # "similarity" or "learned"
    enable_self_attention: bool = True
    self_attention_heads: int = 2
    hidden_dim: int = 256
    include_no_op: bool = True
    noop_bias: float = 0.0
    parzen_bandwidth: float = 0.9
    parzen_noop_weight: float = 0.3
    policy_temperature: float = 1.0
    discount_factor: float = 0.95
    q_update_rate: float = 1e-3
    device: str = "cpu"


class SimpleStateActionScorer(nn.Module):
    """
    Lightweight scorer that contextualizes candidate memories with self-attention,
    derives similarity features against the current state, and predicts a scalar
    score for each candidate plus an optional no-op action.
    """

    def __init__(self, embed_dim: int, config: StepScorerConfig):
        super().__init__()
        self.embed_dim = embed_dim
        self.config = config
        self.scoring_mode = (config.scoring_mode or "similarity").lower()
        if self.scoring_mode not in {"similarity", "learned"}:
            raise ValueError(
                f"Unsupported scoring_mode '{config.scoring_mode}'. Use 'similarity' or 'learned'."
            )
        self.enable_self_attention = config.enable_self_attention
        self.include_no_op = config.include_no_op
        self.learned = self.scoring_mode == "learned"

        if self.learned and self.enable_self_attention:
            num_heads = max(1, config.self_attention_heads)
            if embed_dim % num_heads != 0:
                num_heads = 1
            self.self_attn = nn.MultiheadAttention(
                embed_dim=embed_dim,
                num_heads=num_heads,
                batch_first=True,
            )
            self.self_attn_norm = nn.LayerNorm(embed_dim)
            self.self_ff = nn.Sequential(
                nn.Linear(embed_dim, config.hidden_dim),
                nn.ReLU(),
                nn.Linear(config.hidden_dim, embed_dim),
            )
            self.self_ff_norm = nn.LayerNorm(embed_dim)
        else:
            self.self_attn = None
            self.self_attn_norm = None
            self.self_ff = None
            self.self_ff_norm = None

        if self.learned:
            feature_dim = embed_dim * 3 + 2  # contextual vector, diff, prod, dot & cosine scalars
            self.scoring_head = nn.Sequential(
                nn.Linear(feature_dim, config.hidden_dim),
                nn.ReLU(),
                nn.Linear(config.hidden_dim, 1),
            )
            if self.include_no_op:
                self.noop_head = nn.Sequential(
                    nn.Linear(embed_dim, config.hidden_dim),
                    nn.ReLU(),
                    nn.Linear(config.hidden_dim, 1),
                )
            else:
                self.noop_head = None
        else:
            self.scoring_head = None
            self.noop_head = None

    def forward(
        self,
        query: torch.Tensor,
        candidates: torch.Tensor,
        mask: Optional[torch.Tensor] = None,
    ) -> tuple[torch.Tensor, Optional[torch.Tensor]]:
        """
        Parameters:
            query: Tensor shaped (batch, dim) or (dim,) representing the current state.
            candidates: Tensor shaped (batch, num_candidates, dim) or (num_candidates, dim).
            mask: Optional bool tensor (batch, num_candidates) marking padded rows.
        Returns:
            Tuple of (candidate_scores, noop_scores). Candidate scores have shape (batch, num_candidates).
            No-op scores have shape (batch,) when enabled, else None.
        """

        if query.dim() == 1:
            query = query.unsqueeze(0)
        if candidates.dim() == 2:
            candidates = candidates.unsqueeze(0)
        batch_size, num_candidates, _ = candidates.shape

        if self.learned:
            key_padding_mask = mask.to(torch.bool) if mask is not None else None
            contextual = candidates
            if self.self_attn is not None and num_candidates > 0:
                attn_out, _ = self.self_attn(
                    contextual,
                    contextual,
                    contextual,
                    key_padding_mask=key_padding_mask,
                )
                contextual = self.self_attn_norm(contextual + attn_out)
                ff_out = self.self_ff(contextual)
                contextual = self.self_ff_norm(contextual + ff_out)

            if num_candidates == 0:
                logits = query.new_zeros((batch_size, 0))
            else:
                q_norm = F.normalize(query, dim=-1)
                contextual_norm = F.normalize(contextual, dim=-1)
                q_expanded = q_norm.unsqueeze(1).expand(-1, num_candidates, -1)
                diff = torch.abs(q_expanded - contextual_norm)
                prod = q_expanded * contextual_norm
                cosine = (q_expanded * contextual_norm).sum(dim=-1, keepdim=True)
                q_raw = query.unsqueeze(1).expand(-1, num_candidates, -1)
                dot = (q_raw * contextual).sum(dim=-1, keepdim=True)
                features = torch.cat([contextual, diff, prod, cosine, dot], dim=-1)
                logits = self.scoring_head(features).squeeze(-1)
                if key_padding_mask is not None:
                    logits = logits.masked_fill(key_padding_mask, float("-inf"))

            noop_score: Optional[torch.Tensor] = None
            if self.noop_head is not None:
                noop_score = self.noop_head(query).squeeze(-1)
            return logits, noop_score

        # Similarity-only fallback for deterministic heuristics.
        if num_candidates == 0:
            logits = query.new_zeros((batch_size, 0))
        else:
            q_norm = F.normalize(query, dim=-1)
            cand_norm = F.normalize(candidates, dim=-1)
            logits = (cand_norm * q_norm.unsqueeze(1)).sum(dim=-1)
        noop_score = None
        if self.include_no_op:
            noop_score = torch.full(
                (batch_size,),
                fill_value=self.config.noop_bias,
                dtype=query.dtype,
                device=query.device,
            )
        return logits, noop_score


__all__ = ["StepScorerConfig", "SimpleStateActionScorer"]
