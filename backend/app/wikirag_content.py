from __future__ import annotations

import base64
import re
import zipfile
from pathlib import Path
import xml.etree.ElementTree as ET

_TEXT_EXT = {".txt", ".md", ".csv"}
_EDITABLE_EXT = _TEXT_EXT
_IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp"}
# UI / chat preview — keep bounded so the viewer stays responsive.
_PREVIEW_MAX_CHARS = 120_000
_EXTRACT_MAX_CHARS = 80_000
# Indexing (classic RAG like Ollama script) — allow large KB dumps (~20M chars).
_INDEX_MAX_CHARS = 20_000_000
_INDEX_EXTRACT_MAX_CHARS = 2_000_000

_W_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def file_ext(name: str) -> str:
    return Path(name).suffix.lower()


def is_editable_filename(name: str) -> bool:
    return file_ext(name) in _EDITABLE_EXT


def _decode_text(raw: bytes) -> str:
    for enc in ("utf-8", "utf-8-sig", "cp1251", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _truncate(text: str, limit: int) -> tuple[str, bool]:
    if len(text) <= limit:
        return text, False
    return text[:limit] + "\n\n… [обрезано]", True


def _docx_para_line(para: ET.Element) -> str:
    style = ""
    props = para.find(f"{_W_NS}pPr")
    if props is not None:
        p_style = props.find(f"{_W_NS}pStyle")
        if p_style is not None:
            style = (p_style.get(f"{_W_NS}val") or "").lower()
    texts = [node.text for node in para.iter(f"{_W_NS}t") if node.text]
    line = "".join(texts).strip()
    if not line:
        return ""
    level = 0
    if style.startswith("heading"):
        digits = "".join(ch for ch in style if ch.isdigit())
        level = int(digits) if digits else 1
    elif style in {"title", "subtitle"}:
        level = 1
    if 1 <= level <= 6:
        return f"{'#' * level} {line}"
    return line


def _extract_docx(path: Path) -> str:
    """Paragraphs and tables. Headings become markdown; a table stays one row per line."""
    try:
        with zipfile.ZipFile(path) as zf:
            xml = zf.read("word/document.xml")
        root = ET.fromstring(xml)
    except (OSError, zipfile.BadZipFile, ET.ParseError, KeyError, ValueError):
        return ""
    body = root.find(f"{_W_NS}body")
    nodes = list(body) if body is not None else list(root)
    lines: list[str] = []
    for node in nodes:
        if node.tag == f"{_W_NS}tbl":
            for row in node.findall(f"{_W_NS}tr"):
                cells: list[str] = []
                for cell in row.findall(f"{_W_NS}tc"):
                    bits = [_docx_para_line(para) for para in cell.findall(f"{_W_NS}p")]
                    cells.append(" ".join(bit for bit in bits if bit).strip())
                if any(cells):
                    lines.append("| " + " | ".join(cells) + " |")
            lines.append("")
            continue
        if node.tag != f"{_W_NS}p":
            continue
        line = _docx_para_line(node)
        lines.append(line if line else "")
    return "\n".join(lines)


def _extract_xlsx(path: Path) -> str:
    try:
        with zipfile.ZipFile(path) as zf:
            shared: list[str] = []
            if "xl/sharedStrings.xml" in zf.namelist():
                root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
                for si in root:
                    texts = [t.text or "" for t in si.iter() if t.tag.endswith("}t") and t.text]
                    shared.append("".join(texts))
            sheet_names = sorted(n for n in zf.namelist() if n.startswith("xl/worksheets/sheet") and n.endswith(".xml"))
            blocks: list[str] = []
            for index, sheet in enumerate(sheet_names[:8], start=1):
                root = ET.fromstring(zf.read(sheet))
                rows_out: list[str] = []
                for row in root.iter():
                    if not str(row.tag).endswith("}row"):
                        continue
                    vals: list[str] = []
                    for cell in list(row):
                        if not str(cell.tag).endswith("}c"):
                            continue
                        cell_type = cell.get("t")
                        val_node = next((ch for ch in cell if str(ch.tag).endswith("}v")), None)
                        if val_node is None or val_node.text is None:
                            continue
                        text = val_node.text
                        if cell_type == "s":
                            try:
                                text = shared[int(text)]
                            except (IndexError, ValueError):
                                pass
                        vals.append(text)
                    if any(item.strip() for item in vals):
                        rows_out.append(" | ".join(vals[:40]))
                if rows_out:
                    blocks.append(f"# Лист {index}\n" + "\n".join(rows_out[:800]))
            return "\n\n".join(blocks)
    except (OSError, zipfile.BadZipFile, ET.ParseError, KeyError, ValueError):
        return ""


def _extract_pdf(path: Path, *, mark_pages: bool = False) -> str:
    try:
        from pypdf import PdfReader  # type: ignore
    except ImportError:
        return "[PDF: установите пакет pypdf на сервере для извлечения текста]"
    try:
        reader = PdfReader(str(path))
        parts: list[str] = []
        limit = 120 if mark_pages else 40
        for index, page in enumerate(reader.pages[:limit], start=1):
            body = page.extract_text() or ""
            if mark_pages:
                parts.append(f"[page {index}]\n{body}".strip())
            elif body.strip():
                parts.append(body)
        return "\n\n".join(parts)
    except Exception:
        return ""


def extract_plaintext(
    path: Path,
    original_filename: str,
    *,
    for_index: bool = False,
) -> tuple[str, str, bool]:
    """Returns (kind, text, truncated). kind: text|image|binary.

    Preview stays capped; indexing uses a much higher limit so large MD dumps
    are embedded like DirectoryLoader + RecursiveCharacterTextSplitter scripts.
    """
    text_limit = _INDEX_MAX_CHARS if for_index else _PREVIEW_MAX_CHARS
    extract_limit = _INDEX_EXTRACT_MAX_CHARS if for_index else _EXTRACT_MAX_CHARS
    ext = file_ext(original_filename)
    if ext in _IMAGE_EXT:
        return "image", "", False
    if ext in _TEXT_EXT:
        raw = path.read_bytes()
        text, truncated = _truncate(_decode_text(raw), text_limit)
        return "text", text, truncated
    if ext == ".docx":
        text, truncated = _truncate(_extract_docx(path), extract_limit)
        return "text", text, truncated
    if ext == ".doc":
        return "binary", "[Формат .doc не поддерживается для просмотра. Сохраните как .docx или .pdf.]", False
    if ext == ".xlsx":
        text, truncated = _truncate(_extract_xlsx(path), extract_limit)
        return "text", text, truncated
    if ext == ".xls":
        return "binary", "[Формат .xls не поддерживается для просмотра. Сохраните как .xlsx.]", False
    if ext == ".pdf":
        text, truncated = _truncate(_extract_pdf(path, mark_pages=for_index), extract_limit)
        return "text", text, truncated
    raw = path.read_bytes()
    if b"\x00" in raw[:4096]:
        return "binary", "[Бинарный файл — просмотр недоступен, только скачивание.]", False
    text, truncated = _truncate(_decode_text(raw), min(text_limit, 20_000 if not for_index else text_limit))
    return "text", text, truncated


def read_editable_content(path: Path) -> str:
    return _decode_text(path.read_bytes())


def write_editable_content(path: Path, content: str) -> int:
    data = content.encode("utf-8")
    if len(data) > _MAX_BYTES:
        raise ValueError("Слишком большой файл")
    path.write_bytes(data)
    return len(data)


_MAX_BYTES = 2 * 1024 * 1024


def image_data_url(path: Path, mime: str | None) -> str:
    raw = path.read_bytes()
    if len(raw) > 6 * 1024 * 1024:
        return ""
    mt = (mime or "").strip() or "image/png"
    b64 = base64.standard_b64encode(raw).decode("ascii")
    return f"data:{mt};base64,{b64}"


def context_keywords(query: str) -> set[str]:
    """Недорогие ключевые слова для выбора фрагментов без embeddings."""
    ignored = {
        "что", "как", "где", "это", "для", "про", "или", "все", "есть", "мне",
        "нужен", "нужно", "покажи", "какой", "какая", "какие", "данные",
    }
    return {
        token.lower()
        for token in re.findall(r"[a-zа-яё0-9_-]{3,}", (query or "").lower())
        if token.lower() not in ignored
    }


def excerpt_for_context(text: str, limit: int = 4000, *, query: str = "") -> str:
    clean = re.sub(r"\s+", " ", (text or "").strip())
    if len(clean) <= limit:
        return clean
    keywords = context_keywords(query)
    if keywords:
        low = clean.lower()
        positions = [low.find(word) for word in keywords if low.find(word) >= 0]
        if positions:
            start = max(0, min(positions) - max(120, limit // 5))
            end = min(len(clean), start + limit)
            excerpt = clean[start:end]
            return ("… " if start else "") + excerpt + (" …" if end < len(clean) else "")
    return clean[: limit - 1] + "…"
