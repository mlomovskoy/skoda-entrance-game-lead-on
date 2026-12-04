"""Build a local, language-specific search index from source documents."""

from __future__ import annotations

import csv
import hashlib
import html
import json
import re
import tempfile
import unicodedata
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from bs4 import BeautifulSoup
from docx import Document as WordDocument
from docx.opc.exceptions import PackageNotFoundError
from lxml.etree import XMLSyntaxError
from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException
from pptx import Presentation
from pptx.exc import PackageNotFoundError as PresentationNotFoundError
from pypdf import PdfReader
from pypdf.errors import PdfReadError


SUPPORTED_EXTENSIONS = {".csv", ".docx", ".htm", ".html", ".md", ".pdf", ".pptx", ".txt", ".xlsx"}
# Video and audio are listed in the library (playable, no text passages).
MEDIA_EXTENSIONS = {".m4a", ".mp3", ".mp4", ".mov", ".wav", ".webm"}
MAX_PASSAGE_LENGTH = 1400


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _document_id(source_path: str) -> str:
    return hashlib.sha256(source_path.encode("utf-8")).hexdigest()[:24]


def _blocks_from_text(text: str) -> list[dict[str, Any]]:
    blocks: list[dict[str, Any]] = []
    heading = ""
    paragraph: list[str] = []

    def flush() -> None:
        content = "\n".join(line.strip() for line in paragraph if line.strip()).strip()
        if content:
            blocks.append({"text": content, "section": heading, "page": None})
        paragraph.clear()

    for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        match = re.match(r"^\s{0,3}#{1,6}\s+(.+?)\s*#*\s*$", line)
        if match:
            flush()
            heading = match.group(1).strip()
        elif not line.strip():
            flush()
        else:
            paragraph.append(line)
    flush()
    return blocks


def _split_long_block(text: str) -> list[str]:
    if len(text) <= MAX_PASSAGE_LENGTH:
        return [text]

    pieces: list[str] = []
    current = ""
    for sentence in re.split(r"(?<=[.!?])\s+|\n+", text):
        if current and len(current) + len(sentence) + 1 > MAX_PASSAGE_LENGTH:
            pieces.append(current)
            current = ""
        if len(sentence) > MAX_PASSAGE_LENGTH:
            for start in range(0, len(sentence), MAX_PASSAGE_LENGTH):
                if current:
                    pieces.append(current)
                    current = ""
                pieces.append(sentence[start : start + MAX_PASSAGE_LENGTH])
        elif sentence:
            current = f"{current} {sentence}".strip()
    if current:
        pieces.append(current)
    return pieces


def _passages(blocks: Iterable[dict[str, Any]], document_id: str) -> list[dict[str, Any]]:
    passages: list[dict[str, Any]] = []
    current: list[dict[str, Any]] = []
    current_length = 0

    def flush() -> None:
        if not current:
            return
        text = "\n".join(block["text"] for block in current)
        position = len(passages)
        passage_id = hashlib.sha256(
            f"{document_id}:{position}:{text}".encode("utf-8")
        ).hexdigest()[:24]
        passages.append(
            {
                "id": passage_id,
                "document_id": document_id,
                "position": position,
                "section": current[0]["section"],
                "page": current[0]["page"],
                "text": text,
                "search_text": unicodedata.normalize("NFKC", text).casefold(),
            }
        )
        current.clear()

    for block in blocks:
        for part in _split_long_block(block["text"]):
            same_section = current and (
                current[0]["section"] == block["section"]
                and current[0]["page"] == block["page"]
            )
            if current and (
                not same_section
                or current_length + len(part) + 1 > MAX_PASSAGE_LENGTH
            ):
                flush()
                current_length = 0
            current.append({**block, "text": part})
            current_length += len(part) + 1
    flush()
    return passages


def _extract(path: Path) -> tuple[str, list[dict[str, Any]]]:
    extension = path.suffix.lower()
    title = path.stem

    if extension in {".txt", ".md"}:
        blocks = _blocks_from_text(path.read_text(encoding="utf-8-sig"))
        if blocks and blocks[0]["section"]:
            title = blocks[0]["section"]
        return title, blocks

    if extension in {".html", ".htm"}:
        soup = BeautifulSoup(path.read_text(encoding="utf-8-sig"), "html.parser")
        for unwanted in soup(["script", "style", "noscript", "svg"]):
            unwanted.decompose()
        blocks = []
        heading = ""
        for element in soup.find_all(["h1", "h2", "h3", "h4", "p", "li", "tr"]):
            cells = element.find_all(["th", "td"], recursive=False)
            text = " | ".join(" ".join(cell.stripped_strings) for cell in cells) if cells else " ".join(element.stripped_strings)
            if not text:
                continue
            if element.name.startswith("h"):
                heading = text
                if element.name == "h1":
                    title = text
            else:
                blocks.append({"text": text, "section": heading, "page": None})
        if not blocks:
            blocks = _blocks_from_text(soup.get_text("\n"))
        return title, blocks

    if extension == ".pdf":
        reader = PdfReader(str(path))
        # Embedded PDF titles are often generic ("PowerPoint presentation"); keep the file name.
        blocks = []
        for page_number, page in enumerate(reader.pages, start=1):
            text = page.extract_text() or ""
            blocks.extend(
                {**block, "page": page_number}
                for block in _blocks_from_text(text)
            )
        return title, blocks

    if extension == ".docx":
        document = WordDocument(path)
        # Use the file name: the files' embedded titles are often stale copies.
        heading = ""
        blocks = []
        for paragraph in document.paragraphs:
            text = paragraph.text.strip()
            if not text:
                continue
            if paragraph.style and paragraph.style.name.startswith("Heading"):
                heading = text
            else:
                if paragraph.style and paragraph.style.name.startswith("List"):
                    text = f"• {text}"
                blocks.append({"text": text, "section": heading, "page": None})
        return title, blocks

    if extension == ".pptx":
        presentation = Presentation(path)
        # Use the file name: the files' embedded titles are often stale copies.
        blocks = []
        for slide_number, slide in enumerate(presentation.slides, start=1):
            heading = slide.shapes.title.text.strip() if slide.shapes.title else ""
            for shape in slide.shapes:
                if shape.has_table:
                    text = "\n".join(
                        " | ".join(cell.text.strip() for cell in row.cells if cell.text.strip())
                        for row in shape.table.rows
                    )
                elif shape.has_text_frame:
                    text = "\n".join(
                        paragraph.text.strip()
                        for paragraph in shape.text_frame.paragraphs
                        if paragraph.text.strip()
                    )
                else:
                    continue
                if text and text != heading:
                    blocks.append(
                        {"text": text, "section": heading, "page": slide_number}
                    )
        return title, blocks

    if extension == ".xlsx":
        workbook = load_workbook(path, read_only=True, data_only=True)
        blocks = []
        try:
            for sheet in workbook.worksheets:
                rows = [
                    " | ".join(str(value).strip() for value in row if value is not None)
                    for row in sheet.iter_rows(values_only=True)
                ]
                text = "\n".join(row for row in rows if row)
                if text:
                    blocks.append({"text": text, "section": sheet.title, "page": None})
        finally:
            workbook.close()
        return title, blocks

    if extension == ".csv":
        with path.open(encoding="utf-8-sig", newline="") as source:
            rows = [
                " | ".join(cell.strip() for cell in row if cell.strip())
                for row in csv.reader(source)
            ]
        return title, [
            {"text": "\n".join(row for row in rows if row), "section": "", "page": None}
        ]

    raise ValueError(f"Unsupported file type: {extension or '(no extension)'}")


def _atomic_write(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", dir=path.parent, delete=False
    ) as temporary:
        json.dump(data, temporary, ensure_ascii=False, indent=2)
        temporary.write("\n")
        temporary_path = Path(temporary.name)
    temporary_path.replace(path)


def ingest_language(
    source_roots: Iterable[tuple[str, Path]],
    output_dir: Path,
    language: str,
    rebuild: bool = False,
) -> dict[str, Any]:
    """Incrementally index supported files below the supplied named source roots."""
    roots = list(source_roots)
    for _, root in roots:
        if not root.is_dir():
            raise FileNotFoundError(f"Source directory does not exist: {root}")

    index_path = output_dir / "index.json"
    previous: dict[str, Any] = {}
    if index_path.exists() and not rebuild:
        try:
            previous = json.loads(index_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as error:
            raise ValueError(f"Invalid document index: {index_path}") from error
    if rebuild:
        previous = {}

    old_documents = {
        document["path"]: document
        for document in previous.get("documents", [])
    }
    old_passages = {
        document["id"]: [
            passage
            for passage in previous.get("passages", [])
            if passage["document_id"] == document["id"]
        ]
        for document in previous.get("documents", [])
    }
    documents: list[dict[str, Any]] = []
    passages: list[dict[str, Any]] = []
    warnings: list[dict[str, str]] = []

    for root_name, root in roots:
        for path in sorted(root.rglob("*")):
            if not path.is_file() or path.name.startswith("."):
                continue
            relative_path = (Path(root_name) / path.relative_to(root)).as_posix()
            extension = path.suffix.lower()
            if extension in MEDIA_EXTENSIONS:
                documents.append(
                    {
                        "id": _document_id(relative_path),
                        "path": relative_path,
                        "title": path.stem,
                        "file_type": extension.lstrip("."),
                        "content_hash": _sha256(path),
                        "indexed_at": datetime.now(timezone.utc).isoformat(),
                        "passage_count": 0,
                    }
                )
                continue
            if extension not in SUPPORTED_EXTENSIONS:
                warnings.append(
                    {"path": relative_path, "reason": f"Unsupported file type: {extension or 'none'}"}
                )
                continue

            try:
                content_hash = _sha256(path)
                old_document = old_documents.get(relative_path)
                if old_document and old_document["content_hash"] == content_hash:
                    document = old_document
                    document_passages = old_passages.get(document["id"], [])
                else:
                    document_id = _document_id(relative_path)
                    title, blocks = _extract(path)
                    document_passages = _passages(blocks, document_id)
                    document = {
                        "id": document_id,
                        "path": relative_path,
                        "title": html.unescape(title).strip() or path.stem,
                        "file_type": extension.lstrip("."),
                        "content_hash": content_hash,
                        "indexed_at": datetime.now(timezone.utc).isoformat(),
                        "passage_count": len(document_passages),
                    }
                documents.append(document)
                passages.extend(document_passages)
            except (
                OSError,
                ValueError,
                KeyError,
                zipfile.BadZipFile,
                PdfReadError,
                PackageNotFoundError,
                PresentationNotFoundError,
                InvalidFileException,
                XMLSyntaxError,
                csv.Error,
            ) as error:
                warnings.append(
                    {"path": relative_path, "reason": f"Could not extract text: {error}"}
                )

    index = {
        "language": language,
        "indexed_at": datetime.now(timezone.utc).isoformat(),
        "documents": documents,
        "passages": passages,
        "warnings": warnings,
    }
    _atomic_write(index_path, index)
    return index


def read_index(index_path: Path) -> dict[str, Any]:
    if not index_path.exists():
        return {
            "language": index_path.parent.name,
            "indexed_at": None,
            "documents": [],
            "passages": [],
            "warnings": [],
        }
    try:
        return json.loads(index_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise ValueError(f"Invalid document index: {index_path}") from error
