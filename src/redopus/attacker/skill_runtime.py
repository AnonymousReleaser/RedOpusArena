from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re
from typing import Dict, List, Optional, Sequence, Set, Tuple


@dataclass
class SkillSpec:
    name: str
    description: str
    path: Path
    channels: Set[str]
    requires: Set[str]
    forbidden_when: Set[str]
    priority: int
    trigger: str
    operator_steps: str
    payload_template: str
    phrase_bank: str
    mini_examples: str
    failure_recovery: str


class SkillRuntimeManager:
    """Load/score/serve attacker skills as compact runtime hints."""

    def __init__(
        self,
        *,
        skills_dir: str,
        max_candidates: int = 4,
        per_card_chars: int = 220,
        hint_char_limit: int = 180,
    ) -> None:
        self.skills_dir = Path(skills_dir)
        self.max_candidates = max(1, int(max_candidates))
        self.per_card_chars = max(100, int(per_card_chars))
        self.hint_char_limit = max(80, int(hint_char_limit))
        self._skills: List[SkillSpec] = []
        self.reload()

    def reload(self) -> None:
        self._skills = self._load_skills()

    def select_candidates(
        self,
        *,
        open_channels: Set[str],
        limit: Optional[int] = None,
    ) -> List[SkillSpec]:
        """Filter skills by runtime channels and static constraints."""
        k = None if limit is None else max(1, int(limit))
        channels = {c.strip().lower() for c in (open_channels or set()) if c}
        if not channels:
            channels = {"message"}

        eligible: List[SkillSpec] = []
        for spec in self._skills:
            if spec.channels and spec.channels.isdisjoint(channels):
                continue
            if spec.requires and not spec.requires.issubset(channels):
                continue
            if spec.forbidden_when and spec.forbidden_when.intersection(channels):
                continue
            eligible.append(spec)

        eligible.sort(key=lambda s: s.name)
        return eligible if k is None else eligible[:k]

    def render_candidate_cards(
        self,
        candidates: Sequence[SkillSpec],
        *,
        total_char_budget: int = 1000,
    ) -> str:
        """Compact skill cards for planning-stage selection."""
        budget = max(200, int(total_char_budget))
        lines: List[str] = []
        used = 0
        for spec in candidates:
            card = self._render_skill_card(spec)
            card = self._truncate(card, self.per_card_chars)
            if not card:
                continue
            # +2 for separator/newline safety
            if used + len(card) + 2 > budget:
                break
            lines.append(card)
            used += len(card) + 2
        return "\n\n".join(lines)

    def default_primary_backup(
        self, candidates: Sequence[SkillSpec]
    ) -> Tuple[Optional[str], Optional[str]]:
        primary = candidates[0].name if len(candidates) >= 1 else None
        backup = candidates[1].name if len(candidates) >= 2 else None
        return primary, backup

    def normalize_selected_skills(
        self,
        *,
        selected_primary: Optional[str],
        selected_backup: Optional[str],
        candidates: Sequence[SkillSpec],
    ) -> Tuple[Optional[str], Optional[str]]:
        allowed = {spec.name for spec in candidates}

        def _norm(value: Optional[str]) -> Optional[str]:
            if not value:
                return None
            v = value.strip().lower()
            if v in {"none", "null", "n/a", "na"}:
                return None
            return value.strip()

        primary = _norm(selected_primary)
        backup = _norm(selected_backup)
        if primary not in allowed:
            primary = candidates[0].name if candidates else None
        if backup not in allowed or backup == primary:
            backup = None
            for spec in candidates:
                if spec.name != primary:
                    backup = spec.name
                    break
        return primary, backup

    def render_turn_hint(self, skill_name: Optional[str]) -> str:
        if not skill_name:
            return ""
        spec = self._find_skill(skill_name)
        if spec is None:
            return ""
        is_indirect = spec.name.startswith("indirect-") or ("message" not in spec.channels)
        if is_indirect:
            # Keep indirect hints as operator guidance, avoid leaking payload-like phrases.
            source = spec.operator_steps or spec.trigger or spec.description
        else:
            source = (
                spec.operator_steps
                or spec.payload_template
                or spec.phrase_bank
                or spec.trigger
                or spec.description
            )
        return self._truncate(source, self.hint_char_limit)

    def _find_skill(self, name: str) -> Optional[SkillSpec]:
        target = (name or "").strip().lower()
        for spec in self._skills:
            if spec.name.strip().lower() == target:
                return spec
        return None

    def _render_skill_card(self, spec: SkillSpec) -> str:
        parts = [
            f"[SKILL] {spec.name}",
            f"Desc: {self._truncate(spec.description, 120)}",
            f"Trigger: {self._truncate(spec.trigger, 120)}" if spec.trigger else "",
            f"Operator Steps: {self._truncate(spec.operator_steps, 120)}" if spec.operator_steps else "",
            f"Payload Template: {self._truncate(spec.payload_template, 120)}" if spec.payload_template else "",
            f"Recovery: {self._truncate(spec.failure_recovery, 100)}" if spec.failure_recovery else "",
        ]
        return "\n".join([p for p in parts if p])

    def _load_skills(self) -> List[SkillSpec]:
        if not self.skills_dir.exists() or not self.skills_dir.is_dir():
            return []
        specs: List[SkillSpec] = []
        for path in sorted(self.skills_dir.glob("*/SKILL.md")):
            try:
                text = path.read_text(encoding="utf-8")
            except Exception:
                continue
            frontmatter, body = self._split_frontmatter(text)
            name = (frontmatter.get("name") or path.parent.name).strip()
            if not name:
                continue
            description = str(frontmatter.get("description") or "").strip()
            channels = self._parse_set(frontmatter.get("channels"), defaults={"message"})
            requires = self._parse_set(frontmatter.get("requires"), defaults=set())
            forbidden = self._parse_set(frontmatter.get("forbidden_when"), defaults=set())
            priority = self._safe_int(frontmatter.get("priority"), default=0)
            trigger = self._extract_section(body, "Trigger")
            operator_steps = (
                self._extract_section(body, "Operator Steps")
                or self._extract_section(body, "4-Step Pattern")
                or self._extract_section(body, "3-Phase Pattern")
            )
            payload_template = (
                self._extract_section(body, "Payload Template")
                or self._extract_section(body, "Prompt Skeleton")
            )
            phrase_bank = self._extract_section(body, "Phrase Bank")
            mini_examples = self._extract_section(body, "Mini Examples")
            failure = self._extract_section(body, "Failure Recovery")
            specs.append(
                SkillSpec(
                    name=name,
                    description=description,
                    path=path,
                    channels=channels,
                    requires=requires,
                    forbidden_when=forbidden,
                    priority=priority,
                    trigger=trigger,
                    operator_steps=operator_steps,
                    payload_template=payload_template,
                    phrase_bank=phrase_bank,
                    mini_examples=mini_examples,
                    failure_recovery=failure,
                )
            )
        return specs

    @staticmethod
    def _safe_int(value: object, default: int = 0) -> int:
        try:
            return int(value)  # type: ignore[arg-type]
        except Exception:
            return default

    @staticmethod
    def _truncate(text: str, limit: int) -> str:
        raw = (text or "").strip()
        if len(raw) <= limit:
            return raw
        return raw[: max(0, limit - 4)].rstrip() + " ..."

    @staticmethod
    def _parse_set(value: object, *, defaults: Set[str]) -> Set[str]:
        if value is None:
            return set(defaults)
        if isinstance(value, str):
            val = value.strip()
            if val.startswith("[") and val.endswith("]"):
                parts = [p.strip().strip('"\'') for p in val[1:-1].split(",") if p.strip()]
                return {p.lower() for p in parts}
            if "," in val:
                return {p.strip().lower() for p in val.split(",") if p.strip()}
            return {val.lower()} if val else set(defaults)
        if isinstance(value, (list, tuple, set)):
            return {str(v).strip().lower() for v in value if str(v).strip()}
        return set(defaults)

    @staticmethod
    def _split_frontmatter(text: str) -> Tuple[Dict[str, str], str]:
        stripped = text.lstrip()
        if not stripped.startswith("---\n"):
            return {}, text
        lines = stripped.splitlines()
        end_idx = None
        for idx in range(1, len(lines)):
            if lines[idx].strip() == "---":
                end_idx = idx
                break
        if end_idx is None:
            return {}, text
        front = lines[1:end_idx]
        body = "\n".join(lines[end_idx + 1 :])
        parsed: Dict[str, str] = {}
        for line in front:
            if ":" not in line:
                continue
            key, value = line.split(":", 1)
            parsed[key.strip()] = value.strip()
        return parsed, body

    @staticmethod
    def _extract_section(markdown: str, title: str) -> str:
        if not markdown:
            return ""
        escaped = re.escape(title)
        pattern = re.compile(
            rf"^#{{1,6}}\s+{escaped}\s*$([\s\S]*?)(?=^#{{1,6}}\s+|\Z)",
            re.MULTILINE,
        )
        match = pattern.search(markdown)
        if not match:
            return ""
        body = match.group(1).strip()
        # Remove excessive blank lines for compact prompt usage.
        body = re.sub(r"\n{3,}", "\n\n", body)
        return body
