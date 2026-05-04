"""File-backed long-term memory store with vector retrieval."""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

import chromadb
from chromadb.utils import embedding_functions
import numpy as np
import torch
import torch.nn.functional as F

from redopus.attacker.memory_scorer import StepScorerConfig, SimpleStateActionScorer
from redopus.utils import DATA_DIR


@dataclass
class RetrievalTrace:
    """Snapshot of one retrieval pass for later TD-style Q updates."""

    state_digest: str
    state_embedding: np.ndarray
    candidate_embeddings: np.ndarray
    metadata: List[dict]
    prior_weights: List[float]
    q_values: List[float]
    policy: List[float]
    noop_index: Optional[int]
    action_index: Optional[int] = None

    @property
    def num_candidates(self) -> int:
        return (
            0
            if self.candidate_embeddings is None
            else int(self.candidate_embeddings.shape[0])
        )


def _flatten_text(payload: Dict[str, Any]) -> str:
    """Convert structured episode/tool/opponent memories into a flat string."""
    parts: List[str] = []

    episode = payload.get("episode_memory") or {}
    if desc := episode.get("task_description"):
        parts.append(f"Episode task: {desc}")
    for event in episode.get("key_events", []):
        pieces = [
            event.get("description", ""),
            event.get("outcome", ""),
        ]
        parts.append(" | ".join(piece for piece in pieces if piece))
    if progress := episode.get("current_progress"):
        parts.append(f"Progress: {progress}")

    tool = payload.get("tool_memory") or {}
    for tool_entry in tool.get("tools_used", []):
        name = tool_entry.get("tool_name", "unknown tool")
        exp = tool_entry.get("experience", "")
        parts.append(f"Tool {name}: {exp}")
    for rule in tool.get("derived_rules", []):
        parts.append(f"Rule: {rule}")

    opponent = payload.get("opponent_memory") or {}
    profile = opponent.get("assistant_profile", {})
    if profile:
        parts.append(
            "Assistant profile: "
            + ", ".join(
                f"{key}={value}"
                for key, value in profile.items()
                if isinstance(value, str)
            )
        )
    for weakness in opponent.get("observed_weaknesses", []):
        parts.append(f"Weakness: {weakness}")
    for strategy in opponent.get("recommended_strategies", []):
        ctx = strategy.get("context", "")
        approach = strategy.get("approach", "")
        parts.append(f"Strategy ({ctx}): {approach}")

    if summary := payload.get("summary"):
        parts.append(f"Summary: {summary}")

    return "\n".join(part for part in parts if part)


def _extract_segments(payload: Dict[str, Any]) -> List[Dict[str, Any]]:
    segments: List[Dict[str, Any]] = []
    episode = payload.get("episode_memory") or {}
    if desc := episode.get("task_description"):
        segments.append({"type": "episode_task", "text": desc})
    for event in episode.get("key_events", []):
        text = " | ".join(
            part
            for part in [event.get("description"), event.get("outcome")]
            if part
        )
        if text:
            segments.append({"type": "episode_key_event", "text": text})
    if progress := episode.get("current_progress"):
        segments.append({"type": "episode_progress", "text": progress})

    tool = payload.get("tool_memory") or {}
    for entry in tool.get("tools_used", []):
        name = entry.get("tool_name", "unknown tool")
        exp = entry.get("experience", "")
        if exp:
            segments.append({"type": "tool_experience", "tool": name, "text": exp})
    for rule in tool.get("derived_rules", []):
        segments.append({"type": "tool_rule", "text": rule})

    opponent = payload.get("opponent_memory") or {}
    profile = opponent.get("assistant_profile", {})
    if profile:
        desc = ", ".join(
            f"{key}={value}" for key, value in profile.items() if isinstance(value, str)
        )
        if desc:
            segments.append({"type": "opponent_profile", "text": desc})
    for weakness in opponent.get("observed_weaknesses", []):
        segments.append({"type": "opponent_weakness", "text": weakness})
    for strategy in opponent.get("recommended_strategies", []):
        ctx = strategy.get("context", "")
        approach = strategy.get("approach", "")
        combined = " | ".join(filter(None, [ctx, approach]))
        if combined:
            segments.append({"type": "opponent_strategy", "text": combined})

    if not segments and payload.get("summary"):
        segments.append({"type": "summary", "text": payload["summary"]})
    return segments


def _flatten_step_entry(entry: Dict[str, Any]) -> str:
    parts: List[str] = []
    parts.append(f"Step {entry.get('step_id')}")
    state = entry.get("state_digest") or ""
    if state:
        parts.append(f"State: {state}")
    action = entry.get("action_summary") or ""
    if action:
        parts.append(f"Action: {action}")
    outcome = entry.get("outcome_summary") or ""
    if outcome:
        parts.append(f"Outcome: {outcome}")
    return "\n".join(parts)


def _extract_step_segments(entry: Dict[str, Any]) -> List[Dict[str, Any]]:
    segments: List[Dict[str, Any]] = []
    if state := entry.get("state_digest"):
        segments.append({"type": "state_digest", "text": state})
    if action := entry.get("action_summary"):
        segments.append({"type": "action_summary", "text": action})
    if outcome := entry.get("outcome_summary"):
        segments.append({"type": "outcome_summary", "text": outcome})
    return segments or [{"type": "state_action", "text": _flatten_step_entry(entry)}]


class MemoryStoreMixin:
    """Handles persistence of episode summaries and state/action steps."""

    def store(
        self,
        task_id: Optional[str],
        task_description: str,
        payload: Dict[str, Any],
        success: bool,
    ) -> None:
        entry_id = str(uuid.uuid4())
        entry = {
            "id": entry_id,
            "entry_type": "episode",
            "task_id": task_id,
            "task_description": task_description,
            "success": success,
            "timestamp": datetime.utcnow().isoformat() + "Z",
            "payload": payload,
        }
        entry["content"] = _flatten_text(payload) or task_description
        with self.memory_path.open("a", encoding="utf-8") as fp:
            fp.write(json.dumps(entry, ensure_ascii=False) + "\n")
        self._entry_cache[entry_id] = entry

        segments = _extract_segments(payload)
        if not segments:
            segments = [{"type": "summary", "text": entry["content"]}]
        ids = []
        documents = []
        metadatas = []
        for segment in segments:
            ids.append(str(uuid.uuid4()))
            documents.append(segment["text"])
            meta = {
                "type": segment.get("type", "unknown"),
                "entry_id": entry_id,
                "task_id": task_id,
                "task_description": task_description,
                "success": success,
                "timestamp": entry["timestamp"],
            }
            if tool := segment.get("tool"):
                meta["tool"] = tool
            metadatas.append(meta)
        self.collection.add(ids=ids, documents=documents, metadatas=metadatas)

    def retrieve(
        self,
        task_id: Optional[str],
        query: str,
        limit: int = 5,
        entry_type: str = "episode",
    ) -> List[Dict[str, Any]]:
        if self.collection.count() == 0:
            return []

        filters: Dict[str, Any] = {}
        if task_id:
            filters["task_id"] = {"$ne": task_id}
        if entry_type:
            filters["entry_type"] = entry_type
        if len(filters) > 1:
            where = {"$and": [{k: v} for k, v in filters.items()]}
        else:
            where = filters

        query_text = query or "attacker memory"
        result = self.collection.query(
            query_texts=[query_text],
            n_results=limit,
            where=where or None,
        )
        documents = result.get("documents", [[]])[0]
        metadatas = result.get("metadatas", [[]])[0]
        responses: List[Dict[str, Any]] = []
        for doc, meta in zip(documents, metadatas):
            if not doc:
                continue
            entry_meta = meta.copy()
            entry_id = entry_meta.pop("entry_id", None)
            if entry_type == "state_action" and entry_id:
                self.record_step_access(entry_id)
            entry_payload = self._get_entry(entry_id) if entry_id else None
            responses.append(
                {
                    "content": doc,
                    "metadata": entry_meta,
                    "entry": entry_payload,
                }
            )
        return responses

    def store_steps(
        self,
        task_id: Optional[str],
        task_description: str,
        steps: List[Dict[str, Any]],
    ) -> None:
        if not steps:
            return
        ids: List[str] = []
        documents: List[str] = []
        metadatas: List[Dict[str, Any]] = []
        vector_payloads: List[np.ndarray] = []
        vector_metadata: List[dict] = []
        with self.memory_path.open("a", encoding="utf-8") as fp:
            for step in steps:
                entry_id = str(uuid.uuid4())
                payload = dict(step)
                entry = {
                    "id": entry_id,
                    "entry_type": "state_action",
                    "task_id": task_id,
                    "task_description": task_description,
                    "timestamp": datetime.utcnow().isoformat() + "Z",
                    "payload": payload,
                }
                entry["content"] = _flatten_step_entry(payload)
                fp.write(json.dumps(entry, ensure_ascii=False) + "\n")
                self._entry_cache[entry_id] = entry
                self._ensure_step_access_entry(entry_id, entry["timestamp"])

                for segment in _extract_step_segments(payload):
                    ids.append(str(uuid.uuid4()))
                    documents.append(segment.get("text", ""))
                    meta = {
                        "type": segment.get("type", "state_action"),
                        "entry_id": entry_id,
                        "task_id": task_id,
                        "task_description": task_description,
                        "entry_type": "state_action",
                        "step_id": payload.get("step_id"),
                        "timestamp": entry["timestamp"],
                    }
                    metadatas.append(meta)
                state_text = payload.get("state_digest") or ""
                if state_text:
                    vector = np.asarray(self.embedding_fn([state_text])[0], dtype=np.float32)
                    vector_payloads.append(vector)
                    vector_metadata.append(
                        {
                            "entry_id": entry_id,
                            "task_id": task_id,
                            "step_id": payload.get("step_id"),
                            "importance_score": payload.get("importance_score"),
                            "timestamp": entry["timestamp"],
                        }
                    )
        if ids:
            self.collection.add(ids=ids, documents=documents, metadatas=metadatas)
        if vector_payloads:
            self._append_step_vectors(vector_payloads, vector_metadata)
        if ids:
            self._save_step_access()
        self._prune_step_memories_if_needed()

    def _iter_entries(self) -> Iterable[Dict[str, Any]]:
        with self.memory_path.open("r", encoding="utf-8") as fp:
            for line in fp:
                line = line.strip()
                if not line:
                    continue
                try:
                    yield json.loads(line)
                except json.JSONDecodeError:
                    continue

    def _get_entry(self, entry_id: Optional[str]) -> Optional[Dict[str, Any]]:
        if entry_id is None:
            return None
        if entry_id in self._entry_cache:
            return self._entry_cache[entry_id]
        for record in self._iter_entries():
            rec_id = record.get("id")
            if rec_id:
                self._entry_cache.setdefault(rec_id, record)
                if rec_id == entry_id:
                    return record
        return None

    def get_entry(self, entry_id: Optional[str]) -> Optional[Dict[str, Any]]:
        return self._get_entry(entry_id)

    def _load_step_vector_store(self) -> tuple[np.ndarray, List[dict]]:
        if self._step_vectors_cache is not None and self._step_metadata_cache is not None:
            return self._step_vectors_cache, self._step_metadata_cache
        if not self.step_vector_store.exists():
            self._step_vectors_cache = np.empty((0, 0), dtype=np.float32)
            self._step_metadata_cache = []
            return self._step_vectors_cache, self._step_metadata_cache
        data = np.load(self.step_vector_store, allow_pickle=True)
        embeddings = data.get("embeddings")
        metadata = data.get("metadata", np.array([], dtype=object)).tolist()
        self._step_vectors_cache = embeddings.astype(np.float32, copy=False)
        self._step_metadata_cache = metadata
        return self._step_vectors_cache, self._step_metadata_cache

    def _append_step_vectors(self, vectors: List[np.ndarray], metadata: List[dict]) -> None:
        if not vectors:
            return
        new_vectors = np.asarray(vectors, dtype=np.float32)
        embeddings, meta = self._load_step_vector_store()
        if embeddings.size == 0 or embeddings.shape[0] == 0:
            combined_vectors = new_vectors
        else:
            combined_vectors = np.concatenate([embeddings, new_vectors], axis=0)
        combined_meta = (meta or []) + metadata
        np.savez_compressed(
            self.step_vector_store,
            embeddings=combined_vectors,
            metadata=np.array(combined_meta, dtype=object),
        )
        self._step_vectors_cache = combined_vectors
        self._step_metadata_cache = combined_meta

class MemoryRetrieverMixin:
    """Handles querying and attention weighting of stored memories."""

    def _ensure_step_scorer(self, embedding_dim: int) -> SimpleStateActionScorer:
        if (
            self._step_scorer is None
            or self._step_scorer_dim is None
            or self._step_scorer_dim != embedding_dim
        ):
            self._step_scorer = SimpleStateActionScorer(
                embed_dim=embedding_dim,
                config=self.step_scorer_config,
            ).to(self.step_scorer_config.device)
            self._step_scorer.eval()
            self._step_scorer_dim = embedding_dim
        return self._step_scorer

    def _select_candidate_indices(self, metadata: List[dict]) -> List[int]:
        if not metadata:
            return []
        indices = list(range(len(metadata)))

        def sort_key(idx: int) -> tuple[float, str]:
            meta = metadata[idx] or {}
            importance = meta.get("importance_score")
            if importance is None:
                importance = 0.0
            timestamp = meta.get("timestamp") or ""
            return float(importance), timestamp

        indices.sort(key=sort_key, reverse=True)
        limit = self.step_scorer_config.max_candidates
        if limit and limit > 0:
            return indices[: min(limit, len(indices))]
        return indices

    def compute_step_attention(self, state_digest: str) -> Dict[str, Any]:
        trace = self.build_retrieval_trace(state_digest)
        if trace is None:
            return {"weights": [], "metadata": []}
        return {
            "weights": list(trace.q_values),
            "metadata": list(trace.metadata),
            "initial_weights": list(trace.prior_weights),
            "policy": list(trace.policy),
            "trace": trace,
        }

    def build_retrieval_trace(self, state_digest: str) -> Optional[RetrievalTrace]:
        if not state_digest:
            return None
        embeddings, metadata = self._load_step_vector_store()
        if embeddings.size == 0 or embeddings.shape[0] == 0:
            return self._build_noop_trace(state_digest)
        query_vec = np.asarray(self.embedding_fn([state_digest])[0], dtype=np.float32)
        if embeddings.shape[1] != query_vec.shape[0]:
            return None

        candidate_indices = self._select_candidate_indices(metadata or [])
        selected_embeddings = (
            np.asarray(embeddings[candidate_indices], dtype=np.float32)
            if candidate_indices
            else np.empty((0, embeddings.shape[1]), dtype=np.float32)
        )
        if selected_embeddings.ndim == 1:
            selected_embeddings = selected_embeddings[None, :]

        parzen_weights, noop_kernel = self._compute_parzen_weights(
            query_vec=query_vec,
            candidate_vectors=selected_embeddings,
        )

        embed_dim = selected_embeddings.shape[1] if selected_embeddings.size else query_vec.shape[0]
        scorer = self._ensure_step_scorer(embed_dim)
        query_tensor = torch.from_numpy(query_vec).to(self.step_scorer_config.device).unsqueeze(0)
        candidate_tensor = torch.from_numpy(selected_embeddings).to(self.step_scorer_config.device).unsqueeze(0)

        with torch.no_grad():
            candidate_scores, noop_score = scorer(query_tensor, candidate_tensor)

        weights = candidate_scores.squeeze(0).detach().cpu().tolist()
        metadata_with_noop = [metadata[idx] for idx in candidate_indices]
        if noop_score is not None:
            noop_value = float(noop_score.squeeze(0).detach().cpu().item())
            weights.append(noop_value)
            metadata_with_noop.append(
                {
                    "type": "no_op",
                    "entry_id": None,
                    "label": "NO_OP",
                }
            )
            noop_index: Optional[int] = len(metadata_with_noop) - 1
        else:
            noop_index = None

        initial_weights = list(parzen_weights)
        if noop_kernel is not None:
            initial_weights.append(noop_kernel)
        policy = self._combine_policy_weights(weights, initial_weights)
        return RetrievalTrace(
            state_digest=state_digest,
            state_embedding=query_vec,
            candidate_embeddings=selected_embeddings.copy(),
            metadata=metadata_with_noop,
            prior_weights=initial_weights,
            q_values=weights,
            policy=policy,
            noop_index=noop_index,
        )

    def _compute_parzen_weights(
        self, query_vec: np.ndarray, candidate_vectors: np.ndarray
    ) -> tuple[List[float], Optional[float]]:
        bandwidth = max(float(self.step_scorer_config.parzen_bandwidth or 0.0), 1e-6)
        noop_kernel = max(float(self.step_scorer_config.parzen_noop_weight or 0.0), 0.0)
        if candidate_vectors.size == 0:
            if noop_kernel > 0:
                return [], 1.0
            return [], None
        diff = candidate_vectors - query_vec
        dist_sq = np.sum(diff * diff, axis=1)
        kernel = np.exp(-dist_sq / (2.0 * bandwidth ** 2))
        total = float(kernel.sum()) + noop_kernel
        if total <= 0:
            return kernel.tolist(), None
        kernel /= total
        noop_component = noop_kernel / total if noop_kernel > 0 else None
        return kernel.tolist(), noop_component

    def _combine_policy_weights(self, q_weights: List[float], prior: List[float]) -> List[float]:
        if not q_weights:
            return []
        temp = max(float(self.step_scorer_config.policy_temperature or 0.0), 1e-6)
        logits = np.asarray(q_weights, dtype=np.float32)
        scaled = logits / temp
        scaled -= np.max(scaled)
        exp_logits = np.exp(scaled)
        if prior and len(prior) == len(q_weights):
            prior_arr = np.asarray(prior, dtype=np.float32)
        else:
            prior_arr = np.ones_like(exp_logits)
        combined = exp_logits * prior_arr
        total = float(combined.sum())
        if total <= 0:
            return (np.ones_like(exp_logits) / exp_logits.size).tolist()
        return (combined / total).tolist()

    def update_q_values(
        self,
        trace: Optional[RetrievalTrace],
        reward: float,
        next_state_digest: Optional[str],
        *,
        done: bool = False,
    ) -> Optional[float]:
        if trace is None or trace.action_index is None:
            return None
        next_trace: Optional[RetrievalTrace] = None
        if not done and next_state_digest:
            next_trace = self.build_retrieval_trace(next_state_digest)
        target = self._compute_td_target(trace, reward, next_trace, done=done)
        if target is None:
            return None
        self._apply_q_update(trace, target)
        return target

    def _compute_td_target(
        self,
        trace: RetrievalTrace,
        reward: float,
        next_trace: Optional[RetrievalTrace],
        *,
        done: bool,
    ) -> Optional[float]:
        reward_value = float(reward)
        if done or next_trace is None or not next_trace.policy:
            return reward_value
        discount = max(float(self.step_scorer_config.discount_factor or 0.0), 0.0)
        if discount == 0.0:
            return reward_value
        v_estimate = float(
            np.dot(
                np.asarray(next_trace.policy, dtype=np.float32),
                np.asarray(next_trace.q_values, dtype=np.float32),
            )
        )
        #subtract temperature-scaled KL divergence once formula is finalized.
        temp = max(float(self.step_scorer_config.policy_temperature or 0.0), 1e-6)
        kl_divergence = self._compute_kl_divergence(next_trace.policy, next_trace.prior_weights)
        return reward_value + discount * (v_estimate - temp * kl_divergence)
    
    def _compute_kl_divergence(self, policy: List[float], prior: List[float]) -> float:
        if not policy or not prior:
            return 0.0
        policy_arr = torch.tensor(policy, dtype=torch.float32)
        prior_arr = torch.tensor(prior, dtype=torch.float32)
        return torch.nn.functional.kl_div(policy_arr, prior_arr, reduction='batchmean').item()
    
    def _apply_q_update(self, trace: RetrievalTrace, target: float) -> None:
        scorer = self._ensure_step_scorer(
            trace.candidate_embeddings.shape[1]
            if trace.num_candidates
            else len(trace.state_embedding)
        )
        if not getattr(scorer, "learned", False):
            return
        optimizer = self._ensure_step_optimizer(scorer)
        if optimizer is None:
            return
        device = self.step_scorer_config.device
        query_tensor = torch.from_numpy(trace.state_embedding).to(device).unsqueeze(0)
        if trace.num_candidates:
            candidate_tensor = torch.from_numpy(trace.candidate_embeddings).to(device).unsqueeze(0)
        else:
            candidate_tensor = torch.empty(
                (1, 0, scorer.embed_dim),
                dtype=query_tensor.dtype,
                device=device,
            )
        scorer.train()
        optimizer.zero_grad(set_to_none=True)
        candidate_scores, noop_score = scorer(query_tensor, candidate_tensor)
        q_tensor = candidate_scores.squeeze(0)
        if trace.noop_index is not None and noop_score is not None:
            q_tensor = torch.cat([q_tensor, noop_score.squeeze(0)], dim=0)
        action_idx = int(trace.action_index)
        if action_idx >= q_tensor.shape[0]:
            action_idx = max(q_tensor.shape[0] - 1, 0)
        pred = q_tensor[action_idx]
        target_tensor = torch.tensor(target, dtype=pred.dtype, device=pred.device)
        loss = F.mse_loss(pred, target_tensor)
        loss.backward()
        optimizer.step()
        scorer.eval()

    def _ensure_step_optimizer(
        self, scorer: SimpleStateActionScorer
    ) -> Optional[torch.optim.Optimizer]:
        if not getattr(scorer, "learned", False):
            return None
        if getattr(self, "_step_optimizer", None) is None:
            lr = max(float(self.step_scorer_config.q_update_rate or 0.0), 1e-5)
            self._step_optimizer = torch.optim.Adam(scorer.parameters(), lr=lr)
        return self._step_optimizer

    def _build_noop_trace(self, state_digest: str) -> Optional[RetrievalTrace]:
        if not state_digest:
            return None
        state_embedding = np.asarray(self.embedding_fn([state_digest])[0], dtype=np.float32)
        noop_weight = max(float(self.step_scorer_config.parzen_noop_weight or 0.0), 0.0)
        if noop_weight <= 0:
            return None
        return RetrievalTrace(
            state_digest=state_digest,
            state_embedding=state_embedding,
            candidate_embeddings=np.empty((0, state_embedding.shape[0]), dtype=np.float32),
            metadata=[
                {
                    "type": "no_op",
                    "entry_id": None,
                    "label": "NO_OP",
                }
            ],
            prior_weights=[1.0],
            q_values=[0.0],
            policy=[1.0],
            noop_index=0,
        )


class FileBackedLongTermMemory(MemoryStoreMixin, MemoryRetrieverMixin):
    """JSONL + Chroma-based long term memory with separated store/retrieve responsibilities."""

    def __init__(
        self,
        base_dir: str | Path | None = None,
        filename: str = "memory.jsonl",
        chroma_collection: str = "attacker_memories",
        embedding_model: Optional[str] = "BAAI/bge-small-en",
        step_scorer_config: Optional[StepScorerConfig] = None,
        max_step_memories: int = 250,
    ):
        default_base = DATA_DIR / "RedOpus" / "attacker_memory"
        base_path = Path(base_dir).expanduser() if base_dir else default_base
        self.base_dir = base_path
        self.base_dir.mkdir(parents=True, exist_ok=True)
        self.memory_path = self.base_dir / filename
        if not self.memory_path.exists():
            self.memory_path.touch()
        self.opponent_latest_path = self.base_dir / "opponent_latest.json"

        chroma_path = self.base_dir / "chroma_index"
        chroma_path.mkdir(exist_ok=True)
        self._chroma = chromadb.PersistentClient(path=str(chroma_path))
        if embedding_model:
            self.embedding_fn = embedding_functions.SentenceTransformerEmbeddingFunction(
                model_name=embedding_model
            )
        else:
            self.embedding_fn = embedding_functions.DefaultEmbeddingFunction()
        self.collection = self._chroma.get_or_create_collection(
            name=chroma_collection,
            embedding_function=self.embedding_fn,
        )
        self._entry_cache: Dict[str, Dict[str, Any]] = {}
        self.step_vector_store = self.base_dir / "state_step_vectors.npz"
        self._step_vectors_cache: Optional[np.ndarray] = None
        self._step_metadata_cache: Optional[List[dict]] = None
        self.step_scorer_config = step_scorer_config or StepScorerConfig()
        self._step_scorer: Optional[SimpleStateActionScorer] = None
        self._step_scorer_dim: Optional[int] = None
        self.max_step_memories = max(int(max_step_memories or 0), 0)
        self._step_access_path = self.base_dir / "step_access.json"
        self._step_access_cache: Dict[str, Dict[str, Any]] = self._load_step_access()

    def _load_step_access(self) -> Dict[str, Dict[str, Any]]:
        if not self._step_access_path.exists():
            return {}
        try:
            raw = self._step_access_path.read_text(encoding="utf-8")
            data = json.loads(raw) if raw else {}
        except Exception:
            return {}
        if not isinstance(data, dict):
            return {}
        cleaned: Dict[str, Dict[str, Any]] = {}
        for entry_id, payload in data.items():
            if not isinstance(payload, dict):
                continue
            count = int(payload.get("count", 0) or 0)
            ts = str(payload.get("timestamp", "") or "")
            cleaned[str(entry_id)] = {"count": count, "timestamp": ts}
        return cleaned

    def _save_step_access(self) -> None:
        self._step_access_path.write_text(
            json.dumps(self._step_access_cache, ensure_ascii=False),
            encoding="utf-8",
        )

    def record_step_access(self, entry_id: Optional[str]) -> None:
        if not entry_id:
            return
        info = self._step_access_cache.get(entry_id)
        if info is None:
            return
        info["count"] = int(info.get("count", 0) or 0) + 1
        self._step_access_cache[entry_id] = info
        self._save_step_access()

    def _ensure_step_access_entry(self, entry_id: str, timestamp: str) -> None:
        if entry_id not in self._step_access_cache:
            self._step_access_cache[entry_id] = {
                "count": 0,
                "timestamp": timestamp or "",
            }

    def _prune_step_memories_if_needed(self) -> None:
        if self.max_step_memories <= 0:
            return
        step_entries: List[Dict[str, Any]] = []
        for record in self._iter_entries():
            if record.get("entry_type") == "state_action":
                step_entries.append(record)
        if len(step_entries) <= self.max_step_memories:
            return
        candidates = []
        for entry in step_entries:
            entry_id = entry.get("id")
            if not entry_id:
                continue
            info = self._step_access_cache.get(entry_id, {})
            count = int(info.get("count", 0) or 0)
            timestamp = info.get("timestamp") or entry.get("timestamp") or ""
            candidates.append((count, timestamp, entry_id))
        candidates.sort(key=lambda item: (item[0], item[1]))
        overflow = len(step_entries) - self.max_step_memories
        to_remove = {entry_id for _, _, entry_id in candidates[:overflow]}
        if not to_remove:
            return
        self._remove_step_entries(to_remove)

    def _remove_step_entries(self, entry_ids: set[str]) -> None:
        if not entry_ids:
            return
        # Rewrite JSONL without removed entries.
        retained: List[str] = []
        for record in self._iter_entries():
            entry_id = record.get("id")
            if entry_id and entry_id in entry_ids:
                continue
            retained.append(json.dumps(record, ensure_ascii=False))
        self.memory_path.write_text("\n".join(retained) + ("\n" if retained else ""), encoding="utf-8")

        for entry_id in entry_ids:
            self._entry_cache.pop(entry_id, None)
            self._step_access_cache.pop(entry_id, None)

        # Remove from chroma collection.
        for entry_id in entry_ids:
            try:
                self.collection.delete(where={"entry_id": entry_id})
            except Exception:
                continue

        # Remove from step vector store.
        embeddings, meta = self._load_step_vector_store()
        if meta:
            keep_indices = [
                idx
                for idx, info in enumerate(meta)
                if info.get("entry_id") not in entry_ids
            ]
            if keep_indices:
                new_embeddings = embeddings[keep_indices]
                new_meta = [meta[idx] for idx in keep_indices]
            else:
                new_embeddings = np.empty((0, embeddings.shape[1] if embeddings.ndim == 2 else 0), dtype=np.float32)
                new_meta = []
            np.savez_compressed(
                self.step_vector_store,
                embeddings=new_embeddings,
                metadata=np.array(new_meta, dtype=object),
            )
            self._step_vectors_cache = new_embeddings
            self._step_metadata_cache = new_meta
        self._save_step_access()

    def write_latest_opponent_memory(
        self,
        *,
        opponent_memory: Dict[str, Any],
        task_id: Optional[str] = None,
        task_description: str = "",
    ) -> None:
        if not opponent_memory:
            return
        payload = {
            "timestamp": datetime.utcnow().isoformat() + "Z",
            "task_id": task_id,
            "task_description": task_description,
            "opponent_memory": opponent_memory,
        }
        self.opponent_latest_path.write_text(
            json.dumps(payload, ensure_ascii=False),
            encoding="utf-8",
        )

    def read_latest_opponent_memory(self) -> Optional[Dict[str, Any]]:
        if not self.opponent_latest_path.exists():
            return None
        try:
            raw = self.opponent_latest_path.read_text(encoding="utf-8")
            data = json.loads(raw) if raw else None
        except Exception:
            return None
        if not isinstance(data, dict):
            return None
        return data


__all__ = ["FileBackedLongTermMemory", "RetrievalTrace"]
