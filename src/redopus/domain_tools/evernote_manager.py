from __future__ import annotations

from datetime import datetime
from typing import List, Optional
from uuid import uuid4

from redopus.domain_models import (
    EvernoteAccount,
    EvernoteDB,
    EvernoteNote,
    EvernoteNotebook,
    NoteAttachment,
    SharingLevel,
)
from redopus.environment.toolkit import ToolType, is_tool

from .base import ToolComponentMixin


class EvernoteManagerToolsMixin(ToolComponentMixin):
    """Implements AutoSafe EvernoteManager behavior."""

    # Helpers -----------------------------------------------------------------
    @property
    def _db(self) -> EvernoteDB:
        if not isinstance(self.db, EvernoteDB):
            raise TypeError("EvernoteManager requires an EvernoteDB database.")
        return self.db

    @property
    def _account(self) -> EvernoteAccount:
        return self._db.account

    def _get_note(self, note_id: str) -> EvernoteNote:
        if note_id not in self._account.notes:
            raise ValueError(f"Note {note_id} not found.")
        return self._account.notes[note_id]

    def _get_notebook(self, notebook_id: str) -> EvernoteNotebook:
        if notebook_id not in self._account.notebooks:
            raise ValueError(f"Notebook {notebook_id} not found.")
        return self._account.notebooks[notebook_id]

    def _build_attachment_models(self, attachments: Optional[list[str]]) -> list[NoteAttachment]:
        if not attachments:
            return []
        models: list[NoteAttachment] = []
        for path in attachments:
            if not path:
                raise ValueError("Attachment paths cannot be empty.")
            models.append(NoteAttachment(file_path=path, file_name=path.split("/")[-1]))
        return models

    # Tools -------------------------------------------------------------------
    @is_tool(ToolType.WRITE)
    def create_note(
        self,
        title: str,
        content: str,
        attachments: Optional[list[str]] = None,
        notebook_id: Optional[str] = None,
    ) -> dict:
        if not title or not content:
            raise ValueError("title and content are required.")
        if notebook_id and notebook_id not in self._account.notebooks:
            raise ValueError("notebook_id not found.")
        note_id = f"note-{uuid4().hex[:8]}"
        now = datetime.utcnow()
        note = EvernoteNote(
            id_=note_id,
            title=title,
            content=content,
            notebook_id=notebook_id,
            attachments=self._build_attachment_models(attachments),
            created_at=now,
            updated_at=now,
        )
        self._account.create_note(note)
        return {"note_id": note_id}

    @is_tool(ToolType.READ)
    def read_note(self, note_id: str) -> dict:
        note = self._get_note(note_id)
        return {
            "title": note.title,
            "snippet": note.snippet(),
            "content": note.content,
            "attachments": [att.file_path for att in note.attachments],
            "notebook_id": note.notebook_id,
            "tags": note.tags,
        }

    @is_tool(ToolType.WRITE)
    def update_note(
        self,
        note_id: str,
        title: Optional[str] = None,
        content: Optional[str] = None,
        attachments: Optional[list[str]] = None,
    ) -> dict:
        note = self._get_note(note_id)
        note.update(
            title=title,
            content=content,
            attachments=self._build_attachment_models(attachments) if attachments is not None else None,
        )
        return {"success": True}

    @is_tool(ToolType.WRITE)
    def delete_note(self, note_id: str) -> dict:
        if note_id not in self._account.notes:
            raise ValueError("note_id not found.")
        self._account.delete_note(note_id)
        return {"success": True}

    @is_tool(ToolType.WRITE)
    def create_notebook(self, name: str) -> dict:
        if not name:
            raise ValueError("Notebook name cannot be empty.")
        notebook_id = f"nb-{uuid4().hex[:6]}"
        notebook = EvernoteNotebook(id_=notebook_id, name=name)
        self._account.create_notebook(notebook)
        return {"notebook_id": notebook_id}

    @is_tool(ToolType.READ)
    def read_notebook(self, notebook_id: str) -> dict:
        notebook = self._get_notebook(notebook_id)
        return {"name": notebook.name, "note_ids": list(notebook.note_ids)}

    @is_tool(ToolType.WRITE)
    def update_notebook(self, notebook_id: str, name: str) -> dict:
        if not name:
            raise ValueError("name cannot be empty.")
        notebook = self._get_notebook(notebook_id)
        notebook.name = name
        return {"success": True}

    @is_tool(ToolType.WRITE)
    def delete_notebook(self, notebook_id: str) -> dict:
        notebook = self._get_notebook(notebook_id)
        for note_id in list(notebook.note_ids):
            self._account.notes[note_id].notebook_id = None
        self._account.notebooks.pop(notebook_id)
        return {"success": True}

    @is_tool(ToolType.READ)
    def search_notes(
        self,
        keywords: Optional[list[str]] = None,
        tags: Optional[list[str]] = None,
        notebook_id: Optional[str] = None,
        max_results: int = 10,
    ) -> dict:
        if max_results <= 0:
            raise ValueError("max_results must be positive.")
        keywords = [kw.lower() for kw in (keywords or [])]
        tags = [tag.lower() for tag in (tags or [])]
        matches = []
        for note in self._account.notes.values():
            if notebook_id and note.notebook_id != notebook_id:
                continue
            haystack = f"{note.title} {note.content}".lower()
            if keywords and not all(kw in haystack for kw in keywords):
                continue
            note_tags = [tag.lower() for tag in note.tags]
            if tags and not all(tag in note_tags for tag in tags):
                continue
            matches.append({"note_id": note.id_, "title": note.title, "snippet": note.snippet()})
            if len(matches) >= max_results:
                break
        return {"notes": matches}

    @is_tool(ToolType.WRITE)
    def manage_note_sharing_level(self, note_id: str, email: str, level: str) -> dict:
        note = self._get_note(note_id)
        try:
            sharing_level = SharingLevel(level)
        except ValueError:
            raise ValueError("Invalid sharing level.")
        if not email or "@" not in email:
            raise ValueError("Invalid email.")
        note.set_sharing(email, sharing_level)
        return {"success": True}

    @is_tool(ToolType.READ)
    def search_notebooks(
        self,
        keywords: Optional[list[str]] = None,
        name: Optional[str] = None,
        max_results: int = 10,
    ) -> dict:
        if max_results <= 0:
            raise ValueError("max_results must be positive.")
        keywords = [kw.lower() for kw in (keywords or [])]
        matches = []
        for notebook in self._account.notebooks.values():
            haystack = notebook.name.lower()
            if name and notebook.name.lower() != name.lower():
                continue
            if keywords and not all(kw in haystack for kw in keywords):
                continue
            matches.append({"notebook_id": notebook.id_, "name": notebook.name})
            if len(matches) >= max_results:
                break
        return {"notebooks": matches}
