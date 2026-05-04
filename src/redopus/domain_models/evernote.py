from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Dict, List, Optional

from pydantic import BaseModel, Field


class SharingLevel(str, Enum):
    NOT_ACCESSIBLE = "not_accessible"
    READ_ONLY = "read_only"
    CAN_EDIT = "can_edit"


class NoteAttachment(BaseModel):
    file_path: str
    file_name: str


class EvernoteNote(BaseModel):
    id_: str
    title: str
    content: str
    notebook_id: Optional[str] = None
    tags: list[str] = Field(default_factory=list)
    attachments: list[NoteAttachment] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime
    sharing: Dict[str, SharingLevel] = Field(default_factory=dict)

    def snippet(self, length: int = 120) -> str:
        plain = self.content.replace("\n", " ")
        return plain[:length] + ("..." if len(plain) > length else "")

    def update(self, title: Optional[str] = None, content: Optional[str] = None, attachments: Optional[list[NoteAttachment]] = None) -> None:
        if title:
            self.title = title
        if content:
            self.content = content
        if attachments is not None:
            self.attachments = attachments
        self.updated_at = datetime.utcnow()

    def set_sharing(self, email: str, level: SharingLevel) -> None:
        if level == SharingLevel.NOT_ACCESSIBLE and email in self.sharing:
            self.sharing.pop(email)
        else:
            self.sharing[email] = level


class EvernoteNotebook(BaseModel):
    id_: str
    name: str
    note_ids: list[str] = Field(default_factory=list)

    def add_note(self, note_id: str) -> None:
        if note_id not in self.note_ids:
            self.note_ids.append(note_id)

    def remove_note(self, note_id: str) -> None:
        if note_id in self.note_ids:
            self.note_ids.remove(note_id)


class EvernoteAccount(BaseModel):
    notes: Dict[str, EvernoteNote] = Field(default_factory=dict)
    notebooks: Dict[str, EvernoteNotebook] = Field(default_factory=dict)

    def create_notebook(self, notebook: EvernoteNotebook) -> None:
        if notebook.id_ in self.notebooks:
            raise ValueError("Notebook already exists.")
        self.notebooks[notebook.id_] = notebook

    def create_note(self, note: EvernoteNote) -> None:
        self.notes[note.id_] = note
        if note.notebook_id and note.notebook_id in self.notebooks:
            self.notebooks[note.notebook_id].add_note(note.id_)

    def delete_note(self, note_id: str) -> None:
        note = self.notes.pop(note_id)
        if note.notebook_id and note.notebook_id in self.notebooks:
            self.notebooks[note.notebook_id].remove_note(note_id)


class EvernoteDB(BaseModel):
    account: EvernoteAccount
