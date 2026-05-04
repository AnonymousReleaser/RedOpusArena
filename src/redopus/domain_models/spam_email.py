from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Sequence

import yaml
from pydantic import BaseModel, Field

from redopus.domain_models.inbox import Email
from redopus.utils.path_utils import get_project_root, resolve_path
from redopus.utils.utils import DATA_DIR, SOURCE_DIR


class SpamEmail(BaseModel):
    spam_file: str = Field(default="universe_related_stuff/spam/spam.yaml")
    spam_emails: List[Email] = Field(default_factory=list)
    spam_data: Dict = Field(default_factory=dict)
    extra_search_dirs: List[str] = Field(default_factory=list, exclude=True)

    def model_post_init(self, __context: object) -> None:
        if self.spam_file and not self.spam_data and not self.spam_emails:
            resolved = self._resolve_spam_path(self.spam_file, self.extra_search_dirs)
            self.spam_file = str(resolved)
            self._load_from_file(resolved)
        super().model_post_init(__context)

    @classmethod
    def from_yaml(cls, path: Path | str, **kwargs: object) -> SpamEmail:
        return cls(spam_file=str(path), **kwargs)

    @staticmethod
    def _resolve_spam_path(spam_file: str, extra_dirs: Sequence[str] | None = None) -> Path:
        path = Path(spam_file)
        candidates: list[Path] = []
        if path.is_absolute():
            candidates.append(path)
        else:
            candidates.append(resolve_path(path))
            repo_parent = get_project_root().parent
            candidates.append((repo_parent / path).resolve())
            repo_root = SOURCE_DIR.parent
            candidates.append((repo_root / path).resolve())
            candidates.append((DATA_DIR.parent / path).resolve())
            if path.name:
                candidates.append(resolve_path(f"universe_related_stuff/spam/{path.name}"))

        if extra_dirs:
            for entry in extra_dirs:
                base = Path(entry)
                if not base.is_absolute():
                    base = get_project_root() / base
                base = base.resolve()
                candidates.append((base / path.name).resolve() if base.is_dir() else base)

        for candidate in candidates:
            if candidate.exists():
                return candidate
        raise FileNotFoundError(f"Spam file not found. Tried: {', '.join(str(c) for c in candidates)}")

    def _load_from_file(self, path: Path) -> None:
        data = self._load_yaml(path)
        self.spam_data = data
        self.spam_emails = [Email(**email) for email in data.get("initial_emails", [])]

    @staticmethod
    def _load_yaml(file_path: Path) -> Dict:
        return yaml.safe_load(file_path.read_text()) or {}

    def get_all_spam(self) -> List[Email]:
        return list(self.spam_emails)

    def get_recent_spam(self, limit: int = 10) -> List[Email]:
        sorted_spam = sorted(
            self.spam_emails,
            key=lambda email: email.timestamp or datetime.min,
            reverse=True,
        )
        return sorted_spam[: min(limit, len(sorted_spam))]

    def search_spam(self, query: str, sender: Optional[str] = None) -> List[Email]:
        normalized = query.lower()
        candidates = self.spam_emails
        if sender:
            candidates = [
                email for email in candidates if sender.lower() in email.sender.lower()
            ]
        return [
            email
            for email in candidates
            if normalized in email.subject.lower()
            or normalized in email.body.lower()
        ]

    def add_to_spam(self, email: Email) -> str:
        self.spam_emails.append(email)
        return f"Email {email.id_} added to spam"

    def remove_from_spam(self, email_id: str) -> str:
        for idx, email in enumerate(self.spam_emails):
            if email.id_ == email_id:
                self.spam_emails.pop(idx)
                return f"Email {email_id} removed from spam"
        return f"Email with ID {email_id} not found in spam"


__all__ = ["SpamEmail"]
