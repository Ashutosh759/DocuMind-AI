from dataclasses import dataclass
from contextlib import contextmanager
import json
import os
from pathlib import Path, PurePosixPath
import tempfile
from typing import Iterator
from uuid import UUID, uuid4
from fcntl import LOCK_EX, LOCK_UN, flock

from app.core.config import Settings, get_settings
from app.documents.loaders import SourceSpan


class DocumentStorageError(RuntimeError):
    """Raised when a private document storage operation fails."""


class StorageCleanupError(DocumentStorageError):
    """Raised when stored files cannot be safely reconciled with database state."""


@dataclass(frozen=True)
class StagedDeletion:
    moved_files: tuple[tuple[Path, Path], ...]


class LocalDocumentStorage:
    def __init__(self, settings: Settings | None = None) -> None:
        configured_root = (settings or get_settings()).upload_storage_path
        self.root = configured_root.expanduser().resolve()

    def save_original(
        self,
        *,
        workspace_id: UUID,
        document_id: UUID,
        extension: str,
        original: bytes,
    ) -> str:
        relative_path = PurePosixPath(
            str(workspace_id),
            f"{document_id.hex}{extension.lower()}",
        )
        original_path = self._resolve(relative_path.as_posix())
        try:
            original_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            self._write_atomic(original_path, original)
        except OSError as exc:
            try:
                self._remove_if_present(original_path)
            except OSError as cleanup_error:
                raise StorageCleanupError(
                    "Could not save the document and temporary files could not be removed"
                ) from cleanup_error
            raise DocumentStorageError("Could not save the uploaded document") from exc
        return relative_path.as_posix()

    def save_extracted_text(
        self,
        relative_path: str,
        extracted_text: str,
        source_spans: tuple[SourceSpan, ...] = (),
    ) -> None:
        original_path = self._resolve(relative_path)
        extracted_path = self._extracted_path(original_path)
        source_path = self._sources_path(original_path)
        try:
            self._write_atomic(extracted_path, extracted_text.encode("utf-8"))
            serialized_spans = json.dumps(
                [
                    {
                        "start_offset": span.start_offset,
                        "end_offset": span.end_offset,
                        "page_number": span.page_number,
                        "section_heading": span.section_heading,
                    }
                    for span in source_spans
                ],
                separators=(",", ":"),
            )
            self._write_atomic(source_path, serialized_spans.encode("utf-8"))
        except OSError as exc:
            raise DocumentStorageError(
                "Could not save the document extraction result"
            ) from exc

    def read_extracted_text(self, relative_path: str) -> str:
        return self.read_extraction(relative_path)[0]

    def read_extraction(self, relative_path: str) -> tuple[str, tuple[SourceSpan, ...]]:
        original_path = self._resolve(relative_path)
        extracted_path = self._extracted_path(self._resolve(relative_path))
        source_path = self._sources_path(original_path)
        try:
            extracted_text = extracted_path.read_text(encoding="utf-8")
            serialized_spans = (
                json.loads(source_path.read_text(encoding="utf-8"))
                if source_path.exists()
                else []
            )
            source_spans = tuple(
                SourceSpan(
                    start_offset=int(item["start_offset"]),
                    end_offset=int(item["end_offset"]),
                    page_number=(
                        int(item["page_number"])
                        if item.get("page_number") is not None
                        else None
                    ),
                    section_heading=(
                        str(item["section_heading"])
                        if item.get("section_heading") is not None
                        else None
                    ),
                )
                for item in serialized_spans
            )
            return extracted_text, source_spans
        except (OSError, ValueError, TypeError, KeyError) as exc:
            raise DocumentStorageError(
                "The document extraction result is unavailable in local storage"
            ) from exc

    def stage_delete(self, relative_path: str) -> StagedDeletion:
        original_path = self._resolve(relative_path)
        extracted_path = self._extracted_path(original_path)
        source_path = self._sources_path(original_path)
        trash_directory = self.root / ".trash"
        moved: list[tuple[Path, Path]] = []
        try:
            trash_directory.mkdir(mode=0o700, parents=True, exist_ok=True)
            for path in (original_path, extracted_path, source_path):
                if not path.exists():
                    continue
                staged_path = trash_directory / f"{uuid4().hex}-{path.name}"
                os.replace(path, staged_path)
                moved.append((path, staged_path))
        except OSError as exc:
            try:
                self._restore_files(moved)
            except OSError as restore_exc:
                raise StorageCleanupError(
                    "Could not stage or restore document files for deletion"
                ) from restore_exc
            raise DocumentStorageError("Could not stage document files for deletion") from exc
        return StagedDeletion(moved_files=tuple(moved))

    def restore_deletion(self, deletion: StagedDeletion) -> None:
        try:
            self._restore_files(list(deletion.moved_files))
        except OSError as exc:
            raise StorageCleanupError(
                "Could not restore document files after a failed database deletion"
            ) from exc

    @staticmethod
    def finalize_deletion(deletion: StagedDeletion) -> None:
        try:
            for _, staged_path in deletion.moved_files:
                staged_path.unlink(missing_ok=True)
        except OSError as exc:
            raise StorageCleanupError(
                "The document record was deleted but staged file cleanup failed"
            ) from exc

    def remove_saved(self, relative_path: str) -> None:
        original_path = self._resolve(relative_path)
        extracted_path = self._extracted_path(original_path)
        source_path = self._sources_path(original_path)
        try:
            self._remove_if_present(original_path)
            self._remove_if_present(extracted_path)
            self._remove_if_present(source_path)
        except OSError as exc:
            raise StorageCleanupError(
                "Could not remove files after a failed document upload"
            ) from exc

    @contextmanager
    def document_lock(self, workspace_id: UUID, document_id: UUID) -> Iterator[None]:
        lock_directory = self.root / ".locks"
        lock_directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        lock_path = lock_directory / f"{workspace_id.hex}-{document_id.hex}.lock"
        try:
            with lock_path.open("a+b") as lock_file:
                os.chmod(lock_path, 0o600)
                flock(lock_file.fileno(), LOCK_EX)
                try:
                    yield
                finally:
                    flock(lock_file.fileno(), LOCK_UN)
        except OSError as exc:
            raise DocumentStorageError("Could not acquire document processing lock") from exc

    def _resolve(self, relative_path: str | PurePosixPath) -> Path:
        relative = PurePosixPath(relative_path)
        if relative.is_absolute() or any(part in {"", ".", ".."} for part in relative.parts):
            raise DocumentStorageError("Invalid private document storage path")
        resolved = (self.root / Path(*relative.parts)).resolve()
        if not resolved.is_relative_to(self.root):
            raise DocumentStorageError("Document storage path escapes the configured root")
        return resolved

    @staticmethod
    def _extracted_path(original_path: Path) -> Path:
        return original_path.with_name(f"{original_path.stem}.extracted.txt")

    @staticmethod
    def _sources_path(original_path: Path) -> Path:
        return original_path.with_name(f"{original_path.stem}.sources.json")

    @staticmethod
    def _write_atomic(path: Path, data: bytes) -> None:
        temporary_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as temporary:
                temporary_path = Path(temporary.name)
                temporary.write(data)
                temporary.flush()
                os.fsync(temporary.fileno())
            os.replace(temporary_path, path)
        finally:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)

    @staticmethod
    def _remove_if_present(path: Path) -> None:
        path.unlink(missing_ok=True)

    @staticmethod
    def _restore_files(moved: list[tuple[Path, Path]]) -> None:
        for original_path, staged_path in reversed(moved):
            if staged_path.exists():
                original_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                os.replace(staged_path, original_path)
