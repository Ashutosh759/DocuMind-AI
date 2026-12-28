from dataclasses import dataclass
from io import BytesIO
from collections.abc import Sequence
from pathlib import PurePosixPath
import re
from zipfile import BadZipFile, ZipFile

from bs4 import BeautifulSoup
from docx import Document as DocxDocument
from docx.opc.exceptions import OpcError
from docx.table import Table
from docx.text.paragraph import Paragraph
from lxml.etree import XMLSyntaxError
from markdown_it import MarkdownIt
from pypdf import PdfReader
from pypdf.errors import PyPdfError

from app.core.config import Settings, get_settings

_MIME_TYPES_BY_EXTENSION = {
    ".pdf": frozenset({"application/pdf"}),
    ".docx": frozenset(
        {"application/vnd.openxmlformats-officedocument.wordprocessingml.document"}
    ),
    ".html": frozenset({"text/html"}),
    ".htm": frozenset({"text/html"}),
    ".md": frozenset({"text/markdown", "text/plain"}),
    ".markdown": frozenset({"text/markdown", "text/plain"}),
}
_CANONICAL_MIME_TYPES = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".html": "text/html",
    ".htm": "text/html",
    ".md": "text/markdown",
    ".markdown": "text/markdown",
}
_GENERIC_MIME_TYPES = frozenset({"application/octet-stream"})
_MAX_DOCX_ENTRIES = 1000
_DEFAULT_MAX_EXPANDED_SIZE = 100 * 1024 * 1024


class DocumentValidationError(ValueError):
    """Raised when an uploaded file is invalid or unsupported."""

    status_code = 422


class UnsupportedDocumentError(DocumentValidationError):
    """Raised when a filename or content type is not supported."""

    status_code = 415


class UploadTooLargeError(DocumentValidationError):
    """Raised when an uploaded file exceeds the configured size limit."""

    status_code = 413


@dataclass(frozen=True)
class SourceSpan:
    start_offset: int
    end_offset: int
    page_number: int | None = None
    section_heading: str | None = None


@dataclass(frozen=True)
class ExtractedDocument:
    content: str
    media_type: str
    source_spans: tuple[SourceSpan, ...] = ()


@dataclass(frozen=True)
class ValidatedDocument:
    original_filename: str
    extension: str
    media_type: str


def sanitize_original_filename(filename: str | None) -> str:
    if not filename:
        raise DocumentValidationError("A filename is required")
    normalized = filename.replace("\\", "/")
    basename = PurePosixPath(normalized).name
    safe_name = "".join(
        character
        for character in basename
        if character >= " " and character != "\x7f"
    ).strip()
    if not safe_name or safe_name in {".", ".."}:
        raise DocumentValidationError("The uploaded filename is invalid")
    if len(safe_name) > 255:
        raise DocumentValidationError("The filename must not exceed 255 characters")
    return safe_name


def normalize_extracted_text(value: str) -> str:
    normalized = value.replace("\r\n", "\n").replace("\r", "\n").replace("\xa0", " ")
    lines = [line.rstrip() for line in normalized.split("\n")]
    normalized = "\n".join(lines)
    normalized = re.sub(r"\n{3,}", "\n\n", normalized).strip()
    if not normalized:
        raise DocumentValidationError(
            "No extractable text was found in the document; OCR is not supported"
        )
    return normalized


class DocumentLoader:
    def __init__(
        self,
        settings: Settings | None = None,
        *,
        max_expanded_size_bytes: int = _DEFAULT_MAX_EXPANDED_SIZE,
    ) -> None:
        self.settings = settings or get_settings()
        self.max_expanded_size_bytes = max_expanded_size_bytes

    def extract(
        self,
        filename: str | None,
        content_type: str | None,
        data: bytes,
    ) -> ExtractedDocument:
        validated = self.validate_metadata(filename, content_type)
        if not data:
            raise DocumentValidationError("The uploaded file is empty")

        if validated.extension == ".pdf":
            text, source_spans = self._extract_pdf(data)
        elif validated.extension == ".docx":
            text, source_spans = self._extract_docx(data)
        elif validated.extension in {".html", ".htm"}:
            text, source_spans = self._extract_html(data)
        else:
            text, source_spans = self._extract_markdown(data)
        return ExtractedDocument(
            content=normalize_extracted_text(text),
            media_type=validated.media_type,
            source_spans=source_spans,
        )

    def validate_metadata(
        self,
        filename: str | None,
        content_type: str | None,
    ) -> ValidatedDocument:
        safe_filename = sanitize_original_filename(filename)
        extension = PurePosixPath(safe_filename).suffix.lower()
        if (
            extension not in self.settings.allowed_document_extensions
            or extension not in _MIME_TYPES_BY_EXTENSION
        ):
            raise UnsupportedDocumentError(
                f"Unsupported document extension: {extension or '(none)'}"
            )

        normalized_content_type = (content_type or "").split(";", maxsplit=1)[0].strip().lower()
        allowed_mime_types = self.settings.allowed_document_mime_types
        if normalized_content_type and normalized_content_type not in allowed_mime_types:
            raise UnsupportedDocumentError(
                f"Unsupported document MIME type: {normalized_content_type}"
            )
        expected_types = _MIME_TYPES_BY_EXTENSION.get(extension, frozenset())
        if (
            normalized_content_type
            and normalized_content_type not in expected_types
            and normalized_content_type not in _GENERIC_MIME_TYPES
        ):
            raise UnsupportedDocumentError(
                "The uploaded MIME type does not match the filename extension"
            )
        return ValidatedDocument(
            original_filename=safe_filename,
            extension=extension,
            media_type=_CANONICAL_MIME_TYPES[extension],
        )

    @staticmethod
    def _decode_text(data: bytes, format_name: str) -> str:
        try:
            return data.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise DocumentValidationError(
                f"The {format_name} file must contain valid UTF-8 text"
            ) from exc

    def _extract_pdf(self, data: bytes) -> tuple[str, tuple[SourceSpan, ...]]:
        if b"%PDF-" not in data[:1024]:
            raise DocumentValidationError("The file does not have a valid PDF signature")
        try:
            reader = PdfReader(BytesIO(data), strict=True)
            if reader.is_encrypted:
                raise DocumentValidationError("Encrypted PDF files are not supported")
            if (
                self.settings.max_pdf_pages is not None
                and len(reader.pages) > self.settings.max_pdf_pages
            ):
                raise DocumentValidationError(
                    f"PDF exceeds the {self.settings.max_pdf_pages} page limit"
                )
            pages = [page.extract_text() or "" for page in reader.pages]
        except DocumentValidationError:
            raise
        except (PyPdfError, ValueError, OSError, EOFError, NotImplementedError) as exc:
            raise DocumentValidationError("The PDF file could not be parsed") from exc
        blocks = [(page.strip(), index) for index, page in enumerate(pages, start=1)]
        return self._join_source_blocks(blocks)

    def _extract_docx(self, data: bytes) -> tuple[str, tuple[SourceSpan, ...]]:
        if not data.startswith(b"PK"):
            raise DocumentValidationError("The file does not have a valid DOCX signature")
        try:
            with ZipFile(BytesIO(data)) as archive:
                entries = archive.infolist()
                if (
                    len(entries) > _MAX_DOCX_ENTRIES
                    or sum(entry.file_size for entry in entries)
                    > self.max_expanded_size_bytes
                    or "word/document.xml" not in archive.namelist()
                ):
                    raise DocumentValidationError(
                        "The DOCX archive is invalid or exceeds its expanded size limit"
                    )
            document = DocxDocument(BytesIO(data))
        except DocumentValidationError:
            raise
        except (BadZipFile, KeyError, ValueError, OSError, OpcError, XMLSyntaxError) as exc:
            raise DocumentValidationError("The file is not a valid DOCX document") from exc
        blocks: list[tuple[str, int | None, str | None]] = []
        current_heading: str | None = None
        for item in document.iter_inner_content():
            if isinstance(item, Table):
                for row in item.rows:
                    blocks.append(
                        (
                            " | ".join(cell.text for cell in row.cells),
                            None,
                            current_heading,
                        )
                    )
            elif isinstance(item, Paragraph):
                style_name = (item.style.name or "") if item.style is not None else ""
                if style_name.startswith("Heading") and item.text.strip():
                    current_heading = item.text.strip()
                blocks.append((item.text, None, current_heading))
        return self._join_source_blocks(blocks)

    def _extract_html(self, data: bytes) -> tuple[str, tuple[SourceSpan, ...]]:
        html = self._decode_text(data, "HTML")
        soup = BeautifulSoup(html, "html.parser")
        if not soup.find():
            raise DocumentValidationError("The HTML file does not contain document elements")
        for element in soup(["script", "style", "noscript", "template"]):
            element.decompose()
        blocks: list[tuple[str, int | None, str | None]] = []
        current_heading: str | None = None
        for element in soup.find_all(
            ["h1", "h2", "h3", "h4", "h5", "h6", "p", "li", "pre", "blockquote", "tr"]
        ):
            value = element.get_text(" ", strip=True)
            if not value:
                continue
            if element.name and re.fullmatch(r"h[1-6]", element.name):
                current_heading = value
            blocks.append((value, None, current_heading))
        if not blocks:
            return self._join_source_blocks(
                [(soup.get_text(separator=" ", strip=True), None, None)]
            )
        return self._join_source_blocks(blocks, separator="\n")

    def _extract_markdown(self, data: bytes) -> tuple[str, tuple[SourceSpan, ...]]:
        markdown = self._decode_text(data, "Markdown")
        tokens = MarkdownIt("commonmark", {"html": False}).parse(markdown)
        blocks: list[tuple[str, int | None, str | None]] = []
        pending_heading = False
        current_heading: str | None = None
        for token in tokens:
            if token.type == "heading_open":
                pending_heading = True
            elif token.type == "inline":
                value = self._inline_markdown_text(token.children or [])
                if not value.strip():
                    continue
                if pending_heading:
                    current_heading = value.strip()
                    pending_heading = False
                blocks.append((value.strip(), None, current_heading))
        return self._join_source_blocks(blocks)

    @staticmethod
    def _inline_markdown_text(tokens) -> str:
        parts: list[str] = []
        for token in tokens:
            if token.type in {"text", "code_inline", "html_inline"}:
                parts.append(token.content)
            elif token.type in {"softbreak", "hardbreak"}:
                parts.append("\n")
        return "".join(parts)

    @staticmethod
    def _join_source_blocks(
        blocks: Sequence[
            tuple[str, int | None, str | None] | tuple[str, int | None]
        ],
        *,
        separator: str = "\n\n",
    ) -> tuple[str, tuple[SourceSpan, ...]]:
        content_parts: list[str] = []
        spans: list[SourceSpan] = []
        offset = 0
        for block in blocks:
            value = block[0].replace("\r\n", "\n").replace("\r", "\n")
            value = "\n".join(line.rstrip() for line in value.split("\n"))
            value = value.strip()
            page_number = block[1]
            section_heading = block[2] if len(block) > 2 else None
            if not value:
                continue
            if content_parts:
                content_parts.append(separator)
                offset += len(separator)
            start_offset = offset
            content_parts.append(value)
            offset += len(value)
            spans.append(
                SourceSpan(
                    start_offset=start_offset,
                    end_offset=offset,
                    page_number=page_number,
                    section_heading=section_heading,
                )
            )
        return "".join(content_parts), tuple(spans)
