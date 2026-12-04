"""Bounded local extraction for the document formats supported by the app."""

import io
import json
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from threading import BoundedSemaphore

from pypdf import PdfReader
from pypdf.errors import PdfReadError

if __name__ == "__main__":
    sys.path.append(str(Path(__file__).resolve().parent))

from dataset import MAX_CHARS

MAX_UPLOAD_BYTES = 4_000_000
MAX_DOCX_XML = 2_000_000
MAX_PDF_PAGES = 100
WORD_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


class UploadError(ValueError):
    """An extraction error whose message is safe to display."""


def read_docx(data):
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        info = archive.getinfo("word/document.xml")
        if info.file_size > MAX_DOCX_XML or "[Content_Types].xml" not in archive.namelist():
            raise UploadError("DOCX document is too large or its structure is invalid.")
        with archive.open(info) as handle:
            payload = handle.read(MAX_DOCX_XML + 1)
    # Require UTF-8 and exclude DTDs/entities before XML parsing.
    xml = payload.decode("utf-8-sig")
    if len(payload) > MAX_DOCX_XML or re.search(r"<!\s*(?:DOCTYPE|ENTITY)", xml, flags=re.I):
        raise UploadError("Unsupported DOCX XML.")
    root = ET.fromstring(xml)
    if root.tag != WORD_NS + "document":
        raise UploadError("Invalid DOCX document root.")
    body = root.find(WORD_NS + "body")
    if body is None:
        raise UploadError("DOCX has no document body.")
    separators = {WORD_NS + "br": "\n", WORD_NS + "cr": "\n", WORD_NS + "tab": "\t"}
    omitted = {WORD_NS + name for name in ("del", "moveFrom", "drawing", "pict", "object", "txbxContent", "instrText")}

    def paragraph_text(element):
        if element.tag in omitted:
            return ""
        if element.tag == WORD_NS + "t":
            return element.text or ""
        if element.tag in separators:
            return separators[element.tag]
        return "".join(paragraph_text(child) for child in element)

    def blocks(parent):
        for block in parent:
            if block.tag == WORD_NS + "p":
                yield paragraph_text(block)
            elif block.tag == WORD_NS + "tbl":
                for row in block.findall(WORD_NS + "tr"):
                    yield "\t".join("\n".join(blocks(cell)) for cell in row.findall(WORD_NS + "tc"))
            elif block.tag == WORD_NS + "sdt":
                content = block.find(WORD_NS + "sdtContent")
                if content is not None:
                    yield from blocks(content)
            elif block.tag in {WORD_NS + "customXml", WORD_NS + "ins", WORD_NS + "moveTo"}:
                yield from blocks(block)

    return "\n\n".join(blocks(body))


def read_pdf(data):
    if not data.startswith(b"%PDF-"):
        raise UploadError("File is not a PDF.")
    reader = PdfReader(io.BytesIO(data))
    if reader.is_encrypted or len(reader.pages) > MAX_PDF_PAGES:
        raise UploadError(f"Use an unencrypted PDF of at most {MAX_PDF_PAGES} pages.")
    pages = []
    characters = 0
    decoded_bytes = 0
    for page in reader.pages:
        contents = page.get_contents()
        if contents is not None:
            size = len(contents.get_data())
            decoded_bytes += size
            if size > 4_000_000 or decoded_bytes > 20_000_000:
                raise UploadError("PDF content is too complex.")
        text = page.extract_text() or ""
        characters += len(text)
        if characters > MAX_CHARS:
            raise UploadError("Extracted PDF text is too long.")
        pages.append(text)
    return pages


def _extract_with_metadata(filename, data):
    if not 0 < len(data) <= MAX_UPLOAD_BYTES:
        raise UploadError("Upload a nonempty file of at most 4 MB.")
    suffix = Path(filename).suffix.lower()
    metadata = {"format": suffix.lstrip("."), "warnings": []}
    try:
        if suffix == ".txt":
            text = data.decode("utf-8-sig")
        elif suffix == ".docx":
            text = read_docx(data)
            metadata["warnings"].append("DOCX extraction uses body paragraphs and table cells in document order. Tabs separate cells. Headers, footers, drawings, text boxes, automatic list labels and visual layout are excluded.")
        elif suffix == ".pdf":
            pages = read_pdf(data)
            text = "\n\n".join(pages)
            with_text = sum(bool(page.strip()) for page in pages)
            metadata.update(pdf_page_count=len(pages), pdf_pages_with_selectable_text=with_text)
            if with_text < len(pages):
                metadata["warnings"].append(
                    f"{len(pages) - with_text} of {len(pages)} PDF pages returned no selectable text. Blank or scanned pages can be missing.")
            metadata["warnings"].append("PDF extraction uses selectable text. Reading order, columns, tables and visual formatting can differ.")
        else:
            raise UploadError("Choose a TXT, DOCX or PDF file.")
    except (UnicodeError, zipfile.BadZipFile, KeyError, ET.ParseError, PdfReadError, RecursionError, TypeError, IndexError, AttributeError, OverflowError) as exc:
        raise UploadError("Unable to read this file. Use UTF-8 TXT, DOCX, or a PDF with selectable text.") from exc
    if not text.strip():
        raise UploadError("The file has no selectable text.")
    if len(text) > MAX_CHARS or "\x00" in text:
        raise UploadError(f"Use plain text of at most {MAX_CHARS:,} characters.")
    return text, metadata


PARSER_TIMEOUT = 8
PARSER_SLOTS = BoundedSemaphore(2)


def extract_with_metadata(filename, data):
    if not 0 < len(data) <= MAX_UPLOAD_BYTES:
        raise ValueError("Upload a nonempty file of at most 4 MB.")
    suffix = Path(filename).suffix.lower()
    if suffix not in {".pdf", ".docx"}:
        return _extract_with_metadata(filename, data)
    if not PARSER_SLOTS.acquire(blocking=False):
        raise UploadError("Document extraction is busy. Try again shortly.")
    try:
        result = subprocess.run(
            [sys.executable, "-I", str(Path(__file__).resolve()), suffix],
            input=data, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            timeout=PARSER_TIMEOUT, check=True,
        )
        response = json.loads(result.stdout)
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        raise UploadError(f"Unable to read this {suffix[1:].upper()} within local parser limits.") from exc
    finally:
        PARSER_SLOTS.release()
    if "error" in response:
        raise ValueError(response["error"])
    return response["text"], response["metadata"]


def _worker(suffix):
    import resource

    resource.setrlimit(resource.RLIMIT_CPU, (5, 5))
    # macOS does not reliably enforce RLIMIT_AS. PDF decode and DOCX
    # expansion limits still apply there, together with the wall timeout.
    if sys.platform.startswith("linux"):
        limit = 512 * 1024 * 1024
        resource.setrlimit(resource.RLIMIT_AS, (limit, limit))
    if suffix not in {".pdf", ".docx"}:
        return 2
    try:
        payload = sys.stdin.buffer.read(MAX_UPLOAD_BYTES + 1)
        text, metadata = _extract_with_metadata("upload" + suffix, payload)
    except UploadError as exc:
        print(json.dumps({"error": str(exc)}))
        return 0
    except (ValueError, OSError, MemoryError):
        return 2
    print(json.dumps({"text": text, "metadata": metadata}))
    return 0


if __name__ == "__main__":
    raise SystemExit(_worker(sys.argv[1]))


def extract_text(filename, data):
    return extract_with_metadata(filename, data)[0]
