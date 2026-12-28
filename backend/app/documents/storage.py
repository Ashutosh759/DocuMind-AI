from dataclasses import dataclass
from contextlib import contextmanager
import json
import os
from pathlib import Path, PurePosixPath
import tempfile
import time
from typing import Iterator, Protocol
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen
from uuid import UUID, uuid4
from fcntl import LOCK_EX, LOCK_UN, flock

from app.core.config import Settings, get_settings
from app.documents.loaders import SourceSpan


class DocumentStorageError(RuntimeError):
    """Raised when a private document storage operation fails."""


class _MoveRejected(DocumentStorageError):
    """Storage rejected an object move with HTTP 400."""


class StorageCleanupError(DocumentStorageError):
    """Raised when stored files cannot be safely reconciled with database state."""


@dataclass(frozen=True)
class StagedDeletion:
    moved_files: tuple[tuple[Path, Path], ...]


@dataclass(frozen=True)
class RemoteStagedDeletion:
    moved_files: tuple[tuple[str, str], ...]


class DocumentStorage(Protocol):
    def save_original(self, **kwargs) -> str: ...

    def save_extracted_text(self, relative_path: str, extracted_text: str, source_spans=()) -> None: ...

    def read_extraction(self, relative_path: str) -> tuple[str, tuple[SourceSpan, ...]]: ...

    def stage_delete(self, relative_path: str) -> StagedDeletion | RemoteStagedDeletion: ...

    def restore_deletion(self, deletion: StagedDeletion | RemoteStagedDeletion) -> None: ...

    def finalize_deletion(self, deletion: StagedDeletion | RemoteStagedDeletion) -> None: ...

    def remove_saved(self, relative_path: str) -> None: ...

    def document_lock(self, workspace_id: UUID, document_id: UUID): ...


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

    def restore_deletion(self, deletion: StagedDeletion | RemoteStagedDeletion) -> None:
        if not isinstance(deletion, StagedDeletion):
            raise DocumentStorageError("A remote deletion cannot be restored locally")
        try:
            self._restore_files(list(deletion.moved_files))
        except OSError as exc:
            raise StorageCleanupError(
                "Could not restore document files after a failed database deletion"
            ) from exc

    @staticmethod
    def finalize_deletion(deletion: StagedDeletion | RemoteStagedDeletion) -> None:
        if not isinstance(deletion, StagedDeletion):
            raise DocumentStorageError("A remote deletion cannot be finalized locally")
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


class SupabaseDocumentStorage:
    """Private object storage over Supabase's Storage HTTP API."""

    def __init__(self, settings: Settings | None = None, *, opener=urlopen) -> None:
        configured = settings or get_settings()
        if not configured.supabase_url or not configured.supabase_service_role_key:
            raise ValueError("Supabase Storage settings are required")
        self.base_url = configured.supabase_url.rstrip("/")
        self.bucket = configured.supabase_storage_bucket
        self._service_key = configured.supabase_service_role_key.get_secret_value()
        self._opener = opener
        self._lock_root = Path(tempfile.gettempdir()) / "documind-document-locks"

    def save_original(
        self,
        *,
        workspace_id: UUID,
        document_id: UUID,
        extension: str,
        original: bytes,
    ) -> str:
        relative_path = f"{workspace_id}/{document_id.hex}{extension.lower()}"
        self._put(relative_path, original, content_type="application/octet-stream")
        return relative_path

    def save_extracted_text(
        self,
        relative_path: str,
        extracted_text: str,
        source_spans: tuple[SourceSpan, ...] = (),
    ) -> None:
        original_path = self._safe_key(relative_path)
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
        try:
            self._put(self._extracted_key(original_path), extracted_text.encode("utf-8"), content_type="text/plain; charset=utf-8")
            self._put(self._sources_key(original_path), serialized_spans.encode("utf-8"), content_type="application/json")
        except DocumentStorageError:
            try:
                self.remove_saved(original_path)
            except DocumentStorageError:
                raise StorageCleanupError(
                    "Could not save extraction data or remove its partial objects"
                ) from None
            raise

    def read_extracted_text(self, relative_path: str) -> str:
        return self.read_extraction(relative_path)[0]

    def read_extraction(self, relative_path: str) -> tuple[str, tuple[SourceSpan, ...]]:
        original_path = self._safe_key(relative_path)
        try:
            extracted = self._get(self._extracted_key(original_path)).decode("utf-8")
            try:
                serialized = self._get(self._sources_key(original_path)).decode("utf-8")
            except FileNotFoundError:
                serialized = "[]"
            raw_spans = json.loads(serialized)
            spans = tuple(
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
                for item in raw_spans
            )
            return extracted, spans
        except (DocumentStorageError, ValueError, TypeError, KeyError) as exc:
            raise DocumentStorageError(
                "The document extraction result is unavailable in private storage"
            ) from exc

    def stage_delete(self, relative_path: str) -> RemoteStagedDeletion:
        original_path = self._safe_key(relative_path)
        staged_prefix = f"__staged_delete__/{int(time.time())}-{uuid4().hex}/"
        moved: list[tuple[str, str]] = []
        try:
            for key in (
                original_path,
                self._extracted_key(original_path),
                self._sources_key(original_path),
            ):
                staged_key = staged_prefix + key
                try:
                    if not self._move(key, staged_key):
                        continue
                except _MoveRejected:
                    # Failed extraction can leave only the uploaded original.
                    if key == original_path or not self._confirmed_absent(key):
                        raise
                    continue
                moved.append((key, staged_key))
        except DocumentStorageError:
            try:
                self._move_pairs(tuple(moved), restore=True)
            except DocumentStorageError:
                raise StorageCleanupError(
                    "Could not stage or restore private document objects"
                ) from None
            raise
        return RemoteStagedDeletion(tuple(moved))

    def restore_deletion(
        self,
        deletion: StagedDeletion | RemoteStagedDeletion,
    ) -> None:
        if not isinstance(deletion, RemoteStagedDeletion):
            raise DocumentStorageError("A local deletion cannot be restored remotely")
        self._move_pairs(deletion.moved_files, restore=True)

    def finalize_deletion(
        self,
        deletion: StagedDeletion | RemoteStagedDeletion,
    ) -> None:
        if not isinstance(deletion, RemoteStagedDeletion):
            raise DocumentStorageError("A local deletion cannot be finalized remotely")
        self._remove(tuple(staged for _, staged in deletion.moved_files))

    def remove_saved(self, relative_path: str) -> None:
        key = self._safe_key(relative_path)
        self._remove((key, self._extracted_key(key), self._sources_key(key)))

    def cleanup_staged(self, *, limit: int = 1000) -> int:
        """Purge objects left in the remote staging prefix after a failed finalize."""
        removed = 0
        offset = 0
        while True:
            objects = self._list("__staged_delete__", limit=limit, offset=offset)
            if not objects:
                return removed
            stale_keys = []
            cutoff = int(time.time()) - 24 * 60 * 60
            for item in objects:
                key = str(item.get("name", ""))
                marker = key.split("/", 2)[1] if key.startswith("__staged_delete__/") and key.count("/") >= 2 else ""
                created = marker.split("-", 1)[0]
                if created.isdigit() and int(created) < cutoff:
                    stale_keys.append(key)
            if not stale_keys:
                if len(objects) < limit:
                    return removed
                offset += len(objects)
                continue
            self._remove(tuple(stale_keys))
            removed += len(stale_keys)
            offset = 0

    @contextmanager
    def document_lock(self, workspace_id: UUID, document_id: UUID) -> Iterator[None]:
        self._lock_root.mkdir(mode=0o700, parents=True, exist_ok=True)
        lock_path = self._lock_root / f"{workspace_id.hex}-{document_id.hex}.lock"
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

    def _request(
        self,
        method: str,
        path: str,
        *,
        body: bytes | None = None,
        content_type: str | None = None,
        allow_missing: bool = False,
        extra_headers: dict[str, str] | None = None,
    ) -> bytes | None:
        headers = {
            "Authorization": f"Bearer {self._service_key}",
            "apikey": self._service_key,
        }
        if content_type:
            headers["Content-Type"] = content_type
        headers.update(extra_headers or {})
        request = Request(
            f"{self.base_url}/storage/v1/{path}",
            data=body,
            headers=headers,
            method=method,
        )
        try:
            with self._opener(request, timeout=20) as response:
                return response.read()
        except HTTPError as exc:
            if path == "object/move" and exc.code == 400:
                raise _MoveRejected("Supabase Storage rejected object move") from None
            if allow_missing and exc.code == 404:
                return None
            raise DocumentStorageError(
                f"Supabase Storage returned HTTP {exc.code}"
            ) from None
        except (TimeoutError, URLError, OSError) as exc:
            raise DocumentStorageError("Supabase Storage request failed") from exc

    def _put(self, key: str, data: bytes, *, content_type: str) -> None:
        self._request(
            "POST",
            f"object/{quote(self.bucket, safe='')}/{self._quote_key(key)}",
            body=data,
            content_type=content_type,
            allow_missing=False,
            extra_headers={"x-upsert": "true"},
        )

    def _get(self, key: str) -> bytes:
        data = self._request(
            "GET",
            f"object/authenticated/{quote(self.bucket, safe='')}/{self._quote_key(key)}",
            allow_missing=True,
        )
        if data is None:
            raise FileNotFoundError(key)
        return data

    def _remove(self, keys: tuple[str, ...]) -> None:
        if not keys:
            return
        self._request(
            "DELETE",
            f"object/{quote(self.bucket, safe='')}",
            body=json.dumps({"prefixes": list(keys)}).encode("utf-8"),
            content_type="application/json",
            allow_missing=True,
        )

    def _move(self, source: str, destination: str) -> bool:
        result = self._request(
            "POST",
            "object/move",
            body=json.dumps(
                {
                    "bucketId": self.bucket,
                    "sourceKey": source,
                    "destinationKey": destination,
                }
            ).encode("utf-8"),
            content_type="application/json",
            allow_missing=True,
        )
        return result is not None

    def _confirmed_absent(self, key: str) -> bool:
        path = PurePosixPath(key)
        data = self._request(
            "POST",
            f"object/list/{quote(self.bucket, safe='')}",
            body=json.dumps(
                {"prefix": path.parent.as_posix(), "search": path.name, "limit": 1}
            ).encode("utf-8"),
            content_type="application/json",
        )
        try:
            return json.loads(data or b"null") == []
        except (ValueError, RecursionError):
            return False

    def _list(self, prefix: str, *, limit: int, offset: int) -> list[dict[str, object]]:
        data = self._request(
            "POST",
            f"object/list/{quote(self.bucket, safe='')}",
            body=json.dumps({"prefix": prefix, "limit": limit, "offset": offset}).encode("utf-8"),
            content_type="application/json",
        )
        if data is None:
            return []
        response = json.loads(data.decode("utf-8"))
        return response if isinstance(response, list) else []

    def _move_pairs(self, pairs: tuple[tuple[str, str], ...], *, restore: bool) -> None:
        for original, staged in reversed(pairs) if restore else pairs:
            source, destination = (staged, original) if restore else (original, staged)
            self._move(source, destination)

    @staticmethod
    def _safe_key(relative_path: str) -> str:
        path = PurePosixPath(relative_path)
        if path.is_absolute() or any(part in {"", ".", ".."} for part in path.parts):
            raise DocumentStorageError("Invalid private document storage path")
        return path.as_posix()

    @staticmethod
    def _quote_key(key: str) -> str:
        return "/".join(quote(part, safe="") for part in PurePosixPath(key).parts)

    @staticmethod
    def _extracted_key(original_path: str) -> str:
        path = PurePosixPath(original_path)
        return (path.parent / f"{path.stem}.extracted.txt").as_posix()

    @staticmethod
    def _sources_key(original_path: str) -> str:
        path = PurePosixPath(original_path)
        return (path.parent / f"{path.stem}.sources.json").as_posix()


def create_document_storage(settings: Settings) -> DocumentStorage:
    if settings.runtime_mode == "hosted_demo":
        return SupabaseDocumentStorage(settings)
    return LocalDocumentStorage(settings)
