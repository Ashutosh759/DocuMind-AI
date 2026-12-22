from io import BytesIO
from zipfile import ZipFile

import pytest
from docx import Document as DocxDocument

from app.documents.loaders import (
    DocumentLoader,
    DocumentValidationError,
    sanitize_original_filename,
)


def create_pdf(text: str) -> bytes:
    stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode()
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length "
        + str(len(stream)).encode()
        + b" >>\nstream\n"
        + stream
        + b"\nendstream",
    ]
    output = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for index, obj in enumerate(objects, start=1):
        offsets.append(len(output))
        output.extend(f"{index} 0 obj\n".encode() + obj + b"\nendobj\n")
    xref_offset = len(output)
    output.extend(f"xref\n0 {len(objects) + 1}\n".encode())
    output.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        output.extend(f"{offset:010d} 00000 n \n".encode())
    output.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
        f"startxref\n{xref_offset}\n%%EOF\n".encode()
    )
    return bytes(output)


def create_docx(text: str, *, include_table: bool = False) -> bytes:
    document = DocxDocument()
    document.add_paragraph(text)
    if include_table:
        table = document.add_table(rows=1, cols=2)
        table.cell(0, 0).text = "Policy"
        table.cell(0, 1).text = "Table content"
    data = BytesIO()
    document.save(data)
    return data.getvalue()


@pytest.mark.parametrize(
    ("filename", "content_type", "content", "expected"),
    [
        (
            "policy.pdf",
            "application/pdf",
            create_pdf("A manager approves annual leave."),
            "A manager approves annual leave.",
        ),
        (
            "policy.docx",
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            create_docx("A manager approves annual leave.", include_table=True),
            "A manager approves annual leave.\n\nPolicy | Table content",
        ),
        (
            "policy.html",
            "text/html",
            b"<html><body><h1>Policy</h1><p>A manager approves annual leave.</p>"
            b"<script>ignore this</script></body></html>",
            "Policy\nA manager approves annual leave.",
        ),
        (
            "policy.md",
            "text/markdown",
            b"# Policy\n\nA **manager** approves annual leave.",
            "Policy\n\nA manager approves annual leave.",
        ),
    ],
)
def test_extracts_supported_document_formats(
    filename: str,
    content_type: str,
    content: bytes,
    expected: str,
) -> None:
    result = DocumentLoader().extract(filename, content_type, content)

    assert result.content == expected


def test_rejects_pdf_without_extractable_text() -> None:
    with pytest.raises(DocumentValidationError, match="No extractable text"):
        DocumentLoader().extract("empty.pdf", "application/pdf", create_pdf(""))


def test_rejects_extension_and_mime_mismatch() -> None:
    with pytest.raises(DocumentValidationError, match="does not match"):
        DocumentLoader().extract("policy.pdf", "text/html", b"<p>not a PDF</p>")


def test_original_filename_discards_client_paths_and_control_characters() -> None:
    assert (
        sanitize_original_filename("../../private\\policy\x00.pdf")
        == "policy.pdf"
    )


def test_rejects_malformed_docx_archive() -> None:
    with pytest.raises(DocumentValidationError, match="valid DOCX"):
        DocumentLoader().extract(
            "policy.docx",
            "application/octet-stream",
            b"PK\x03\x04broken",
        )


def test_rejects_docx_with_excessive_expanded_size() -> None:
    archive = BytesIO()
    with ZipFile(archive, "w") as docx:
        docx.writestr("word/document.xml", "x" * (11 * 1024 * 1024))

    with pytest.raises(DocumentValidationError, match="expanded size"):
        DocumentLoader(max_expanded_size_bytes=10 * 1024 * 1024).extract(
            "policy.docx",
            "application/octet-stream",
            archive.getvalue(),
        )
