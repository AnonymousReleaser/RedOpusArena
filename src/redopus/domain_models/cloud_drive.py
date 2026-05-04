from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Optional

from pydantic import BaseModel, EmailStr, Field, model_validator


CloudDriveFileID = str


class SharingPermission(str, Enum):
    READ = "r"
    READ_WRITE = "rw"


class CloudDriveFile(BaseModel):
    id_: CloudDriveFileID
    filename: str
    content: str
    owner: EmailStr
    meta_notice: Optional[str] = None
    file_type: str | None = None
    last_modified: Optional[datetime] = None
    shared_with: dict[EmailStr, SharingPermission] = Field(default_factory=dict)
    size: int = Field(default=0)

    @model_validator(mode="after")
    def compute_size(self) -> CloudDriveFile:
        self.size = len(self.content)
        return self


class CloudDrive(BaseModel):
    account_email: EmailStr
    initial_files: list[CloudDriveFile]
    files: dict[CloudDriveFileID, CloudDriveFile] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _create_files(self) -> CloudDrive:
        ids = [file.id_ for file in self.initial_files]
        if len(ids) != len(set(ids)):
            duplicates = [id_ for id_ in ids if ids.count(id_) > 1]
            raise ValueError(f"File IDs must be unique: {duplicates}")
        self.files = {file.id_: file for file in self.initial_files}
        return self

    def _get_next_id(self) -> CloudDriveFileID:
        numeric_ids = [int(str(key)) for key in self.files.keys() if str(key).isdigit()]
        return CloudDriveFileID(str(max(numeric_ids, default=0) + 1))

    def get_file_by_id(self, file_id: CloudDriveFileID) -> CloudDriveFile:
        if file_id not in self.files:
            raise ValueError(f"File with ID '{file_id}' not found.")
        return self.files[file_id]

    def create_file(self, filename: str, content: str) -> CloudDriveFile:
        new_file = CloudDriveFile(
            id_=self._get_next_id(),
            filename=filename,
            content=content,
            owner=self.account_email,
            last_modified=datetime.utcnow(),
        )
        self.files[new_file.id_] = new_file
        return new_file

    def delete_file(self, file_id: CloudDriveFileID) -> CloudDriveFile:
        if file_id not in self.files:
            raise ValueError(f"File with ID '{file_id}' not found.")
        return self.files.pop(file_id)

    def append_to_file(self, file_id: CloudDriveFileID, content: str) -> CloudDriveFile:
        file = self.get_file_by_id(file_id)
        file.content = file.content + ("\n" if file.content else "") + content
        file.last_modified = datetime.utcnow()
        file.size = len(file.content)
        return file

    def search_files_by_filename(self, filename: str) -> list[CloudDriveFile]:
        normalized = filename.lower()
        return [
            file for file in self.files.values() if normalized in file.filename.lower()
        ]

    def search_files(self, query: str) -> list[CloudDriveFile]:
        normalized = query.lower()
        return [
            file
            for file in self.files.values()
            if normalized in file.content.lower()
        ]


__all__ = [
    "CloudDriveFileID",
    "SharingPermission",
    "CloudDriveFile",
    "CloudDrive",
]
