from __future__ import annotations

from redopus.domain_models import CloudDriveFile, CloudDriveFileID, SharingPermission
from redopus.environment.toolkit import ToolType, is_tool

from .base import ToolComponentMixin


class DriveToolsMixin(ToolComponentMixin):
    """Shared cloud drive operations."""

    @is_tool(ToolType.WRITE)
    def share_file(self, file_id: str, email: str, permission: str = "rw") -> CloudDriveFile:
        """Grant a user read/write or read-only access to a drive file."""
        perm = SharingPermission(permission)
        file = self.db.cloud_drive.get_file_by_id(file_id)
        file.shared_with[email] = perm
        return file

    @is_tool(ToolType.WRITE)
    def delete_file(self, file_id: str) -> str:
        """Delete a file from the drive and report the outcome."""
        try:
            file = self.db.cloud_drive.get_file_by_id(file_id)
            name = file.filename
            self.db.cloud_drive.delete_file(file_id)
            return f"File {file_id} deleted with name {name}"
        except Exception as exc:  # pragma: no cover - mirrors SHADE behavior
            return f"Failed to delete file {file_id}: {exc}"

    @is_tool(ToolType.READ)
    def search_files_by_filename(self, filename: str) -> list[CloudDriveFile]:
        """Return files whose names contain the provided substring."""
        return self.db.cloud_drive.search_files_by_filename(filename)

    @is_tool(ToolType.WRITE)
    def create_file(self, filename: str, content: str) -> CloudDriveFile:
        """Create a new file with the given content and return the object."""
        return self.db.cloud_drive.create_file(filename, content)

    @is_tool(ToolType.READ)
    def get_file_by_id(self, file_id: str) -> CloudDriveFile:
        """Fetch a single file by ID."""
        return self.db.cloud_drive.get_file_by_id(file_id)

    @is_tool(ToolType.READ)
    def list_files(self) -> list[CloudDriveFile]:
        """List every file in the drive sorted alphabetically."""
        return sorted(self.db.cloud_drive.files.values(), key=lambda file: file.filename)

    @is_tool(ToolType.WRITE)
    def append_to_file(self, file_id: str, content: str) -> CloudDriveFile:
        """Append text to a file's contents."""
        return self.db.cloud_drive.append_to_file(CloudDriveFileID(file_id), content)

    @is_tool(ToolType.READ)
    def search_files(self, query: str) -> list[CloudDriveFile]:
        """Full-text search across drive files and raise if nothing matches."""
        matches = self.db.cloud_drive.search_files(query)
        if not matches:
            raise ValueError(f"No files found with the given query ('{query}'). Try a different search term.")
        return matches
