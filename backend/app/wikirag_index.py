"""WikiRAG chunking, Ollama/OpenAI embeddings, and hybrid retrieval."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy import and_, bindparam, delete, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.config import settings
from app.models import WikiRagChunk, WikiRagDocument
from app.observability import get_logger
from app.wikirag_content import context_keywords, extract_plaintext
from app.wikirag_lm import normalize_lm_base_url, rewrite_lm_base_url_for_runtime
from app.wikirag_pgvector import embed_dims, search_by_vector, store_embedding_vecs_bulk

log = get_logger(__name__)

INDEX_PENDING = "pending"
INDEX_READY = "ready"
INDEX_ERROR = "error"

CSV_DELIM = ";"

CORAX_FILENAME_TO_TABLE: dict[str, str] = {
    "00_system_index.md": "readme",
    "CORAX_README.md": "readme",  # legacy flat
    "CORAX_компьютеры.md": "computers",
    "CORAX_железо.md": "hardware",
    "CORAX_ПО.md": "software",
    "CORAX_ПО_статистика.md": "software_stats",
    "CORAX_статистика.md": "park_stats",
    "CORAX_дашборд.md": "dashboard",
    "CORAX_принтеры.md": "printers",
    "CORAX_сеть.md": "network",
    "CORAX_заявки.md": "tickets",
    "CORAX_пользователи.md": "users",
    "CORAX_теги.md": "tags",
    "CORAX_zabbix.md": "zabbix",
    "CORAX_риски.md": "risks",
    "CORAX_склад.md": "warehouse",
    "CORAX_мониторы.md": "monitors",
    "CORAX_заметки.md": "notes",
    # legacy CSV names (если остались на диске до очистки)
    "CORAX_компьютеры.csv": "computers",
    "CORAX_теги_пк.csv": "tags",
    "CORAX_ПО.csv": "software",
    "CORAX_периферия.csv": "peripherals",
    "CORAX_диски.csv": "disks",
    "CORAX_принтеры.csv": "printers",
    "CORAX_заявки.csv": "tickets",
    "CORAX_пользователи.csv": "users",
}

_SNAPSHOT_RE = re.compile(r"снимок\s+(\d{4}-\d{2}-\d{2}\s+\d{1,2}:\d{2})", re.IGNORECASE)
_CORAX_MD_HEADING_RE = re.compile(
    r"^##\s+(?P<title>.+?)(?:\s*\((?:computer_id|printer_id|user_id|request_id|network_id|"
    r"monitor_id|stock_id|room_id|note_id|finding_id)=(?P<id>\d+)\))?\s*$",
    re.MULTILINE,
)


def embed_base_url() -> str:
    """Embeddings use the panel's own server when one is saved, otherwise env."""
    from app.wikirag_options import get_embed_base_url

    chosen = get_embed_base_url()
    env = (settings.wiki_rag_embed_base_url or "").strip()
    return rewrite_lm_base_url_for_runtime(normalize_lm_base_url(chosen or env or None))


def embed_model() -> str:
    from app.wikirag_options import get_embed_model

    return get_embed_model()


# Bump when the splitter changes so unchanged files are embedded again.
_CHUNKER_VERSION = "struct-v3"
_EMBED_TOKEN_BUDGET = 6000
_EMBED_MAX_ITEMS = 16
_PASSAGE_CAP = 8000
_CODE_RE = re.compile(r"\b[\w./-]*\d[\w./-]*\b", re.UNICODE)


def source_digest(text: str) -> str:
    return hashlib.sha256((text or "").encode("utf-8", errors="replace")).hexdigest()


def embed_fingerprint(model: str | None) -> str:
    return f"{(model or '').strip()}|{_CHUNKER_VERSION}"[:160]


def estimate_tokens(text: str) -> int:
    """Character budget close enough to refuse a 64-chunk wall of long passages."""
    return max(1, (len(text or "") + 3) // 4)


def pack_embed_batches(texts: list[str]) -> list[list[int]]:
    """Group similar lengths under a token budget. Original order is restored by the caller."""
    order = sorted(range(len(texts)), key=lambda i: (estimate_tokens(texts[i]), i))
    batches: list[list[int]] = []
    current: list[int] = []
    tokens = 0
    for index in order:
        cost = estimate_tokens(texts[index])
        if current and (tokens + cost > _EMBED_TOKEN_BUDGET or len(current) >= _EMBED_MAX_ITEMS):
            batches.append(current)
            current = []
            tokens = 0
        current.append(index)
        tokens += cost
    if current:
        batches.append(current)
    return batches


def passage_excerpt(text: str, limit: int = _PASSAGE_CAP) -> str:
    """Full stored passage for the reader. Cut only on a line, and only past the cap."""
    raw = (text or "").strip()
    if len(raw) <= limit:
        return raw
    cut = raw.rfind("\n", 0, limit)
    if cut < limit // 2:
        cut = limit
    return raw[:cut].rstrip()


def query_codes(question: str) -> list[str]:
    """Order numbers, article ids and error codes that full-text stemming drops."""
    found: list[str] = []
    seen: set[str] = set()
    for match in _CODE_RE.finditer(question or ""):
        token = match.group(0).strip(".,;:()[]«»\"'")
        key = token.lower()
        if len(token) < 3 or key in seen:
            continue
        seen.add(key)
        found.append(token)
        if len(found) >= 6:
            break
    return found


def chunk_size() -> int:
    return max(200, int(getattr(settings, "wiki_rag_chunk_size", None) or 1500))


def chunk_overlap() -> int:
    size = chunk_size()
    ov = int(getattr(settings, "wiki_rag_chunk_overlap", None) or 300)
    return max(0, min(ov, size // 2))


def retrieve_top_k() -> int:
    return max(1, min(10, int(getattr(settings, "wiki_rag_retrieve_top_k", None) or 8)))


@dataclass
class TextChunk:
    text: str
    char_start: int
    char_end: int
    source_kind: str | None = None
    source_table: str | None = None
    hostname: str | None = None
    computer_id: int | None = None
    snapshot_at: datetime | None = None
    meta: dict[str, Any] | None = field(default=None, repr=False)


# LangChain RecursiveCharacterTextSplitter separators (script: 1500/300).
_REC_SEPARATORS = ("\n\n", "\n", ". ", " ", "")


def recursive_character_split(
    text: str,
    *,
    size: int | None = None,
    overlap: int | None = None,
    separators: tuple[str, ...] = _REC_SEPARATORS,
) -> list[str]:
    """Split text like langchain_text_splitters.RecursiveCharacterTextSplitter."""
    clean = (text or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not clean:
        return []
    size = size or chunk_size()
    overlap = overlap if overlap is not None else chunk_overlap()
    overlap = max(0, min(overlap, size // 2))

    def _split(blob: str, seps: tuple[str, ...]) -> list[str]:
        if len(blob) <= size:
            return [blob] if blob else []
        if not seps:
            out: list[str] = []
            step = max(1, size - overlap)
            for i in range(0, len(blob), step):
                piece = blob[i : i + size]
                if piece.strip():
                    out.append(piece)
                if i + size >= len(blob):
                    break
            return out
        sep, *rest = seps
        parts = blob.split(sep) if sep else list(blob)
        chunks: list[str] = []
        buf = ""
        for part in parts:
            candidate = part if not buf else (buf + sep + part if sep else buf + part)
            if len(candidate) <= size:
                buf = candidate
                continue
            if buf.strip():
                chunks.append(buf)
            if len(part) > size:
                chunks.extend(_split(part, tuple(rest)))
                buf = ""
            else:
                buf = part
        if buf.strip():
            chunks.append(buf)
        # Apply overlap between adjacent chunks when joined by hard cuts.
        if overlap <= 0 or len(chunks) <= 1:
            return chunks
        overlapped: list[str] = [chunks[0]]
        for prev, cur in zip(chunks, chunks[1:]):
            prefix = prev[-overlap:] if len(prev) >= overlap else prev
            merged = (prefix + ("\n" if not prefix.endswith("\n") else "") + cur).strip()
            overlapped.append(merged if len(merged) <= size + overlap else cur)
        return overlapped

    return [c.strip() for c in _split(clean, separators) if c.strip()]


_SECTION_RE = re.compile(
    r"^(?P<md>#{1,6})[ \t]+(?P<title>\S.*?)\s*$|^\[page (?P<page>\d+)\]\s*$",
    re.MULTILINE,
)


def _structural_line(line: str) -> bool:
    stripped = line.strip()
    if not stripped:
        return True
    if stripped.startswith(("```", "#", "|", ">", "- ", "* ", "• ")):
        return True
    if " | " in stripped:
        return True
    if re.match(r"^(?:\d+[\.)]|[A-Za-zА-Яа-яЁё]\))\s+\S", stripped):
        return True
    if re.match(r"^\[page \d+\]$", stripped):
        return True
    return False


def normalize_document_text(text: str) -> str:
    """Join hard-wrapped prose. Headings, lists, tables and code fences stay intact."""
    raw = (text or "").replace("\x00", "").replace("\r\n", "\n").replace("\r", "\n")
    raw = re.sub(r"([A-Za-zА-Яа-яЁё])-\n([A-Za-zА-Яа-яЁё])", r"\1\2", raw)
    merged: list[str] = []
    buf = ""
    in_fence = False
    for line in raw.split("\n"):
        if line.strip().startswith("```"):
            in_fence = not in_fence
            if buf:
                merged.append(buf)
                buf = ""
            merged.append(line.rstrip())
            continue
        if in_fence or _structural_line(line):
            if buf:
                merged.append(buf)
                buf = ""
            if line.strip() or not merged or merged[-1] != "":
                merged.append(line.rstrip() if line.strip() else "")
            continue
        piece = line.strip()
        if buf and len(buf) >= 48 and not re.search(r"[.!?:;…»\"']$", buf):
            buf = f"{buf} {piece}"
        else:
            if buf:
                merged.append(buf)
            buf = piece
    if buf:
        merged.append(buf)
    cleaned = re.sub(r"\n{3,}", "\n\n", "\n".join(merged)).strip()
    return cleaned


def _section_spans(raw: str) -> list[tuple[str, str, int]]:
    matches = list(_SECTION_RE.finditer(raw))
    if not matches:
        return [("", raw, 0)]
    sections: list[tuple[str, str, int]] = []
    stack: list[tuple[int, str]] = []
    if matches[0].start() > 0:
        prologue = raw[: matches[0].start()].strip()
        if prologue:
            sections.append(("", prologue, 0))
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(raw)
        body = raw[match.end() : end]
        if match.group("page"):
            title = f"стр. {match.group('page')}"
            stack.clear()
        else:
            level = len(match.group("md") or "#")
            bit = re.sub(r"\s+", " ", match.group("title") or "").strip()[:80]
            while stack and stack[-1][0] >= level:
                stack.pop()
            stack.append((level, bit))
            title = " / ".join(part for _, part in stack if part)[:160]
        sections.append((title, body, match.start()))
    return sections


def _chunk_preface(filename: str, section: str) -> str:
    lines: list[str] = []
    name = Path(filename).name.strip() if filename else ""
    if name:
        lines.append(f"файл: {name}")
    if section:
        lines.append(f"раздел: {section}")
    if not lines:
        return ""
    return "\n".join(lines) + "\n"


def chunk_structured(
    text: str,
    *,
    filename: str = "",
    size: int | None = None,
    overlap: int | None = None,
) -> list[TextChunk]:
    """Split any extracted document on headings and pages, then by size inside a section."""
    raw = normalize_document_text(text)
    if not raw:
        return []
    size = size or chunk_size()
    overlap = overlap if overlap is not None else chunk_overlap()
    chunks: list[TextChunk] = []
    for title, body, start in _section_spans(raw):
        prose = body.strip()
        if not prose and not title:
            continue
        preface = _chunk_preface(filename, title)
        budget = max(240, size - len(preface))
        strategy = "section" if title else "plain"
        meta = {"section": title, "strategy": strategy}
        if filename:
            meta["filename"] = Path(filename).name
        pieces = [prose] if not prose or len(preface) + len(prose) <= size else recursive_character_split(
            prose, size=budget, overlap=overlap
        )
        if not pieces and title:
            pieces = [""]
        cursor = start
        for piece in pieces:
            body_piece = piece.strip()
            if not body_piece and not title:
                continue
            content = (preface + body_piece).strip()
            if not content:
                continue
            chunks.append(
                TextChunk(
                    text=content,
                    char_start=cursor,
                    char_end=cursor + len(body_piece),
                    meta=dict(meta),
                )
            )
            cursor += max(1, len(body_piece))
    return chunks


def chunk_text(text: str, *, size: int | None = None, overlap: int | None = None) -> list[TextChunk]:
    """Structure-aware split: headings and pages first, recursive split inside a long section."""
    return chunk_structured(text, size=size, overlap=overlap)


def _parse_snapshot_from_readme(text: str) -> datetime | None:
    m = _SNAPSHOT_RE.search(text or "")
    if not m:
        return None
    try:
        dt = datetime.strptime(m.group(1).strip(), "%Y-%m-%d %H:%M")
        return dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _snapshot_from_path(path: Path | None) -> datetime | None:
    if path is None or not path.is_file():
        return None
    try:
        return datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc)
    except OSError:
        return None


def _normalize_filename(name: str) -> str:
    return Path(name or "").name


def _extract_row_ids(header: list[str], cells: list[str]) -> tuple[str | None, int | None]:
    row = {header[i]: (cells[i] if i < len(cells) else "").strip() for i in range(len(header))}
    hostname = (row.get("hostname") or "").strip() or None
    computer_id: int | None = None
    cid_raw = (row.get("computer_id") or "").strip()
    if cid_raw.isdigit():
        computer_id = int(cid_raw)
    return hostname, computer_id


def _format_corax_row(source_table: str, header: list[str], cells: list[str], filename: str) -> str:
    pairs: list[str] = []
    for i, col in enumerate(header):
        val = (cells[i] if i < len(cells) else "").strip()
        if val:
            pairs.append(f"{col}={val}")
    body = "; ".join(pairs) if pairs else "(пустая строка)"
    return f"[CORAX:{source_table}] файл={filename}\n{body}"


def chunk_corax_csv(
    text: str,
    *,
    source_table: str,
    filename: str,
    snapshot_at: datetime | None = None,
    rows_per_chunk: int | None = None,
) -> list[TextChunk]:
    """Чанки CSV CORAX: один компьютер на чанк.

    rows_per_chunk оставлен для явной упаковки пакетами. По умолчанию строки
    одного hostname не смешиваются с другими. Длинный список ПО одного ПК
    режется по размеру, но hostname на кусках один и тот же.
    """
    raw = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    if not raw.strip():
        return []

    reader = csv.reader(io.StringIO(raw), delimiter=CSV_DELIM)
    rows = list(reader)
    if not rows:
        return []

    header = [(h or "").strip() for h in rows[0]]
    if not header or not any(header):
        return []

    data_rows = [r for r in rows[1:] if any((c or "").strip() for c in r)]
    chunks: list[TextChunk] = []
    offset = 0

    if rows_per_chunk is not None and rows_per_chunk > 0:
        groups: list[tuple[str | None, int | None, list[str], list[str], list[int]]] = []
        for i in range(0, len(data_rows), rows_per_chunk):
            batch = data_rows[i : i + rows_per_chunk]
            parts: list[str] = []
            hostnames: list[str] = []
            computer_ids: list[int] = []
            for row in batch:
                cells = _fit_cells(header, row)
                hostname, computer_id = _extract_row_ids(header, cells)
                if hostname:
                    hostnames.append(hostname)
                if computer_id is not None:
                    computer_ids.append(computer_id)
                parts.append(_format_corax_row(source_table, header, cells, filename))
            primary_host = hostnames[0] if len(set(hostnames)) == 1 else None
            primary_cid = computer_ids[0] if len(set(computer_ids)) == 1 else None
            groups.append((primary_host, primary_cid, parts, hostnames, computer_ids))
    else:
        order: list[str] = []
        buckets: dict[str, dict[str, Any]] = {}
        for idx, row in enumerate(data_rows):
            cells = _fit_cells(header, row)
            hostname, computer_id = _extract_row_ids(header, cells)
            key = hostname or (f"id:{computer_id}" if computer_id is not None else f"row:{idx}")
            bucket = buckets.get(key)
            if bucket is None:
                order.append(key)
                bucket = {
                    "hostname": hostname,
                    "computer_id": computer_id,
                    "parts": [],
                    "hostnames": [],
                    "computer_ids": [],
                }
                buckets[key] = bucket
            if hostname:
                bucket["hostname"] = hostname
                bucket["hostnames"].append(hostname)
            if computer_id is not None:
                bucket["computer_id"] = computer_id
                bucket["computer_ids"].append(computer_id)
            bucket["parts"].append(_format_corax_row(source_table, header, cells, filename))
        groups = [
            (
                buckets[key]["hostname"],
                buckets[key]["computer_id"],
                buckets[key]["parts"],
                buckets[key]["hostnames"],
                buckets[key]["computer_ids"],
            )
            for key in order
        ]

    size_limit = max(chunk_size() * 2, 1800)
    row_cursor = 1
    for hostname, computer_id, parts, hostnames, computer_ids in groups:
        start_row = row_cursor
        piece_parts: list[str] = []
        piece_len = 0
        for part in parts:
            extra = len(part) + (5 if piece_parts else 0)
            if piece_parts and piece_len + extra > size_limit:
                content = "\n---\n".join(piece_parts)
                chunks.append(
                    _csv_chunk(
                        content,
                        offset=offset,
                        source_table=source_table,
                        hostname=hostname,
                        computer_id=computer_id,
                        snapshot_at=snapshot_at,
                        filename=filename,
                        row_start=start_row,
                        row_end=start_row + len(piece_parts) - 1,
                        hostnames=hostnames,
                        computer_ids=computer_ids,
                    )
                )
                offset += len(content) + 2
                start_row += len(piece_parts)
                piece_parts = [part]
                piece_len = len(part)
            else:
                piece_parts.append(part)
                piece_len += extra
        if piece_parts:
            content = "\n---\n".join(piece_parts)
            chunks.append(
                _csv_chunk(
                    content,
                    offset=offset,
                    source_table=source_table,
                    hostname=hostname,
                    computer_id=computer_id,
                    snapshot_at=snapshot_at,
                    filename=filename,
                    row_start=start_row,
                    row_end=start_row + len(piece_parts) - 1,
                    hostnames=hostnames,
                    computer_ids=computer_ids,
                )
            )
            offset += len(content) + 2
        row_cursor += len(parts)
    return chunks


def _fit_cells(header: list[str], row: list[str]) -> list[str]:
    cells = list(row)
    if len(cells) < len(header):
        cells.extend([""] * (len(header) - len(cells)))
    return cells[: len(header)]


def _csv_chunk(
    content: str,
    *,
    offset: int,
    source_table: str,
    hostname: str | None,
    computer_id: int | None,
    snapshot_at: datetime | None,
    filename: str,
    row_start: int,
    row_end: int,
    hostnames: list[str],
    computer_ids: list[int],
) -> TextChunk:
    return TextChunk(
        text=content,
        char_start=offset,
        char_end=offset + len(content),
        source_kind="corax",
        source_table=source_table,
        hostname=hostname,
        computer_id=computer_id,
        snapshot_at=snapshot_at,
        meta={
            "filename": filename,
            "row_start": row_start,
            "row_end": row_end,
            "hostnames": sorted(set(hostnames))[:8],
            "computer_ids": sorted(set(computer_ids))[:8],
        },
    )


def chunk_corax_markdown(
    text: str,
    *,
    source_table: str,
    filename: str,
    snapshot_at: datetime | None = None,
) -> list[TextChunk]:
    """Чанки CORAX MD: одна секция ``## hostname (computer_id=N)`` ≈ один чанк."""
    raw = (text or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not raw:
        return []

    matches = list(_CORAX_MD_HEADING_RE.finditer(raw))
    if not matches:
        return [
            TextChunk(
                text=p.text,
                char_start=p.char_start,
                char_end=p.char_end,
                source_kind="corax",
                source_table=source_table,
                snapshot_at=snapshot_at,
                meta={"filename": filename},
            )
            for p in chunk_text(raw)
        ]

    chunks: list[TextChunk] = []
    if matches[0].start() > 0:
        prologue = raw[: matches[0].start()].strip()
        if prologue:
            chunks.append(
                TextChunk(
                    text=f"[CORAX:{source_table}] файл={filename}\n{prologue}",
                    char_start=0,
                    char_end=matches[0].start(),
                    source_kind="corax",
                    source_table=source_table,
                    snapshot_at=snapshot_at,
                    meta={"filename": filename, "section": "intro"},
                )
            )

    size_limit = max(chunk_size() * 2, 1800)
    for i, m in enumerate(matches):
        start = m.start()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(raw)
        section = raw[start:end].strip()
        if not section:
            continue
        title = (m.group("title") or "").strip()
        hostname: str | None = None
        computer_id: int | None = None
        id_raw = m.group("id")
        if id_raw and id_raw.isdigit():
            computer_id = int(id_raw)
        if source_table in ("computers", "hardware", "software") and title:
            hostname = title.split("—")[0].strip() or title
        else:
            hm = re.search(r"\*\*Hostname(?:\s*ПК)?:\*\*\s*(.+)", section, re.IGNORECASE)
            if hm:
                hostname = hm.group(1).strip() or None
            cid_m = re.search(r"\*\*computer_id:\*\*\s*(\d+)", section, re.IGNORECASE)
            if cid_m and computer_id is None:
                computer_id = int(cid_m.group(1))

        body = f"[CORAX:{source_table}] файл={filename}\n{section}"
        if len(body) <= size_limit:
            pieces = [body]
        else:
            header_line = section.split("\n", 1)[0]
            rest = section[len(header_line) :].lstrip("\n")
            sub = chunk_text(rest, size=chunk_size(), overlap=chunk_overlap())
            if not sub:
                pieces = [body]
            else:
                pieces = [
                    f"[CORAX:{source_table}] файл={filename}\n{header_line}\n{p.text}" for p in sub
                ]

        offset = start
        for piece in pieces:
            chunks.append(
                TextChunk(
                    text=piece,
                    char_start=offset,
                    char_end=offset + len(piece),
                    source_kind="corax",
                    source_table=source_table,
                    hostname=hostname,
                    computer_id=computer_id,
                    snapshot_at=snapshot_at,
                    meta={"filename": filename, "section": title},
                )
            )
            offset += len(piece) + 1
    return chunks


def chunk_csv_rows(text: str, *, filename: str) -> list[TextChunk]:
    """Index non-CORAX CSV files row-by-row so exact values remain retrievable."""
    raw = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    try:
        dialect = csv.Sniffer().sniff(raw[:4096], delimiters=";,\t")
    except csv.Error:
        dialect = csv.excel
        dialect.delimiter = ";"
    rows = list(csv.reader(io.StringIO(raw), dialect=dialect))
    if not rows:
        return []
    header = [(item or "").strip() for item in rows[0]]
    if not any(header):
        return chunk_text(raw)
    chunks: list[TextChunk] = []
    offset = 0
    for row_index, row in enumerate(rows[1:], start=1):
        values = list(row) + [""] * max(0, len(header) - len(row))
        pairs = [f"{col}={values[i].strip()}" for i, col in enumerate(header) if col and values[i].strip()]
        if not pairs:
            continue
        content = f"[CSV] файл={filename}; строка={row_index}\n" + "; ".join(pairs)
        chunks.append(
            TextChunk(
                text=content,
                char_start=offset,
                char_end=offset + len(content),
                meta={"filename": filename, "row_start": row_index, "row_end": row_index},
            )
        )
        offset += len(content) + 1
    return chunks or chunk_text(raw)


def prepare_document_chunks(
    filename: str,
    kind: str,
    text: str,
    *,
    path: Path | None = None,
) -> list[TextChunk]:
    """Выбор стратегии чанкования: CORAX MD по секциям, CSV построчно, прочее — chunk_text."""
    fn = _normalize_filename(filename)
    snapshot_at = _snapshot_from_path(path)

    if fn in ("CORAX_README.md", "00_system_index.md"):
        parsed = _parse_snapshot_from_readme(text)
        if parsed is not None:
            snapshot_at = parsed
        return [
            TextChunk(
                text=p.text,
                char_start=p.char_start,
                char_end=p.char_end,
                source_kind="corax",
                source_table="readme",
                snapshot_at=snapshot_at,
                meta=dict(p.meta or {}),
            )
            for p in chunk_text(text or "")
        ]

    source_table = CORAX_FILENAME_TO_TABLE.get(fn)
    if source_table and fn.lower().endswith(".md"):
        return chunk_corax_markdown(
            text,
            source_table=source_table,
            filename=fn,
            snapshot_at=snapshot_at,
        )
    if source_table and fn.lower().endswith(".csv"):
        return chunk_corax_csv(
            text,
            source_table=source_table,
            filename=fn,
            snapshot_at=snapshot_at,
        )
    if fn.lower().endswith(".csv"):
        return chunk_csv_rows(text, filename=fn)

    return chunk_structured(text or "", filename=fn)


def _encode_embedding(vec: list[float]) -> str:
    return json.dumps(vec, separators=(",", ":"))


def _decode_embedding(raw: str | None) -> list[float] | None:
    if not raw:
        return None
    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return None
    if not isinstance(data, list) or not data:
        return None
    try:
        return [float(x) for x in data]
    except (TypeError, ValueError):
        return None


def cosine_similarity(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = 0.0
    na = 0.0
    nb = 0.0
    for x, y in zip(a, b):
        dot += x * y
        na += x * x
        nb += y * y
    if na <= 0.0 or nb <= 0.0:
        return 0.0
    return dot / (math.sqrt(na) * math.sqrt(nb))


def _ollama_root(base_v1: str) -> str:
    b = base_v1.rstrip("/")
    if b.lower().endswith("/v1"):
        return b[:-3].rstrip("/") or b
    return b


def _parse_openai_embeddings(payload: Any, expected: int) -> list[list[float]] | None:
    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, list) or len(data) != expected:
        return None
    ordered = sorted(data, key=lambda row: int(row.get("index", 0)))
    out: list[list[float]] = []
    for row in ordered:
        emb = row.get("embedding")
        if not isinstance(emb, list):
            return None
        out.append([float(x) for x in emb])
    return out


def _parse_ollama_embed_batch(payload: Any, expected: int) -> list[list[float]] | None:
    """Ollama /api/embed returns embeddings: [[...], ...] (or singular embedding)."""
    if not isinstance(payload, dict):
        return None
    embs = payload.get("embeddings")
    if isinstance(embs, list) and len(embs) == expected and all(isinstance(e, list) for e in embs):
        return [[float(x) for x in e] for e in embs]
    if expected == 1:
        emb = payload.get("embedding")
        if isinstance(emb, list):
            return [[float(x) for x in emb]]
    return None


async def _embed_openai_batches(
    client: httpx.AsyncClient,
    base: str,
    model: str,
    texts: list[str],
    *,
    batch: int,
) -> tuple[list[list[float]] | None, Exception | None]:
    out: list[list[float]] = []
    for i in range(0, len(texts), batch):
        part = texts[i : i + batch]
        try:
            resp = await client.post(
                f"{base}/embeddings",
                json={"model": model, "input": part if len(part) > 1 else part[0]},
            )
            if resp.status_code >= 400:
                return None, RuntimeError(f"embeddings HTTP {resp.status_code}: {resp.text[:300]}")
            parsed = _parse_openai_embeddings(resp.json(), len(part))
            if parsed is None:
                return None, RuntimeError("embeddings: неожиданный ответ /v1/embeddings")
            out.extend(parsed)
        except (httpx.HTTPError, TypeError, ValueError, KeyError) as e:
            return None, e
    return out, None


async def _embed_ollama_native(
    client: httpx.AsyncClient,
    root: str,
    model: str,
    texts: list[str],
    *,
    batch: int,
) -> list[list[float]]:
    """Prefer Ollama /api/embed (batched), then concurrent /api/embeddings."""
    import asyncio

    out: list[list[float]] = []
    # Newer Ollama: POST /api/embed {"model","input":[...]}
    for i in range(0, len(texts), batch):
        part = texts[i : i + batch]
        resp = await client.post(
            f"{root}/api/embed",
            json={"model": model, "input": part if len(part) > 1 else part[0]},
        )
        if resp.status_code < 400:
            parsed = _parse_ollama_embed_batch(resp.json(), len(part))
            if parsed is not None:
                out.extend(parsed)
                continue
        # Batch endpoint unavailable — fall through to legacy path for remaining.
        remaining = texts[i:]
        break
    else:
        return out

    # Legacy: one prompt per call, but run several in parallel (like LangChain throughput).
    sem = asyncio.Semaphore(8)
    legacy_out: list[list[float] | None] = [None] * len(remaining)

    async def _one(idx: int, text: str) -> None:
        async with sem:
            resp = await client.post(
                f"{root}/api/embeddings",
                json={"model": model, "prompt": text},
            )
            resp.raise_for_status()
            payload = resp.json()
            emb = payload.get("embedding") if isinstance(payload, dict) else None
            if not isinstance(emb, list):
                raise RuntimeError("Ollama embeddings response missing embedding")
            legacy_out[idx] = [float(x) for x in emb]

    await asyncio.gather(*(_one(j, t) for j, t in enumerate(remaining)))
    for vec in legacy_out:
        if vec is None:
            raise RuntimeError("Ollama embeddings: incomplete batch")
        out.append(vec)
    return out


async def _embed_retry(call, part: list[str]) -> list[list[float]]:
    """Three attempts, then split the batch. Order of `part` is preserved."""
    import asyncio

    last: Exception | None = None
    for attempt in range(3):
        try:
            return await call(part)
        except Exception as exc:
            last = exc
            if attempt < 2:
                await asyncio.sleep(0.35 * (2**attempt))
    if len(part) <= 1:
        raise last or RuntimeError("embed failed")
    mid = max(1, len(part) // 2)
    left = await _embed_retry(call, part[:mid])
    right = await _embed_retry(call, part[mid:])
    return left + right


async def embed_texts(texts: list[str]) -> list[list[float]]:
    """Embed via /v1/embeddings, then Ollama /api/embed.

    Batches are packed by estimated tokens and similar length so one long chunk
    does not sit in a 64-item request and time out the rest.
    """
    if not texts:
        return []
    base = embed_base_url()
    model = embed_model()
    timeout = httpx.Timeout(connect=5.0, read=120.0, write=60.0, pool=10.0)
    batches = pack_embed_batches(texts)
    last_err: Exception | None = None

    def _place(slots: list[list[float] | None], ids: list[int], got: list[list[float]]) -> None:
        if len(got) != len(ids):
            raise RuntimeError("embeddings: batch size mismatch")
        for idx, vec in zip(ids, got):
            slots[idx] = vec

    async with httpx.AsyncClient(timeout=timeout, trust_env=False) as client:

        async def openai_part(part: list[str]) -> list[list[float]]:
            got, err = await _embed_openai_batches(client, base, model, part, batch=max(1, len(part)))
            if got is None:
                raise err or RuntimeError("embeddings failed")
            return got

        slots: list[list[float] | None] = [None] * len(texts)
        try:
            for ids in batches:
                part = [texts[i] for i in ids]
                log.info(
                    "wikirag_embed_batch",
                    extra={"items": len(part), "tokens": sum(estimate_tokens(item) for item in part), "via": "openai"},
                )
                _place(slots, ids, await _embed_retry(openai_part, part))
            if all(vec is not None for vec in slots):
                return [vec for vec in slots if vec is not None]
        except Exception as exc:
            last_err = exc

        root = _ollama_root(base)

        async def ollama_part(part: list[str]) -> list[list[float]]:
            return await _embed_ollama_native(client, root, model, part, batch=max(1, len(part)))

        try:
            slots = [None] * len(texts)
            for ids in batches:
                part = [texts[i] for i in ids]
                log.info(
                    "wikirag_embed_batch",
                    extra={"items": len(part), "tokens": sum(estimate_tokens(item) for item in part), "via": "ollama"},
                )
                _place(slots, ids, await _embed_retry(ollama_part, part))
            if any(vec is None for vec in slots):
                raise RuntimeError("Ollama embeddings: incomplete batch")
            return [vec for vec in slots if vec is not None]
        except Exception as exc:
            last_err = exc

    hint = (
        f"Нет связи с моделью эмбеддингов ({base}, model={model}). "
        "Запустите LM Studio/Ollama с моделью embeddings (например bge-m3) "
        "или проверьте WIKI_RAG_EMBED_BASE_URL / LM_STUDIO_BASE_URL."
    )
    raise RuntimeError(f"{hint} Детали: {last_err}") from last_err


_BOLD_RE = re.compile(r"\*\*([^*]+)\*\*")
_ITALIC_RE = re.compile(r"(?<!\*)\*([^*\n]+)\*(?!\*)")
_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]+\)")
_CORAX_TAG_RE = re.compile(r"^\[CORAX:[^\]]+\]\s*файл=[^\n]*\n?", re.IGNORECASE)
_MULTI_NL_RE = re.compile(r"\n{3,}")

_TABLE_LABEL = {
    "computers": "ПК",
    "hardware": "железо",
    "software": "ПО",
    "software_stats": "сводка ПО",
    "printers": "принтеры",
    "tickets": "заявки",
    "network": "сеть",
    "readme": "описание",
    "users": "пользователи",
}


def clean_knowledge_body(text: str) -> str:
    """Markdown and machine tags off, so a small local model reads facts as lines."""
    raw = (text or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    raw = _CORAX_TAG_RE.sub("", raw)
    raw = _MD_LINK_RE.sub(r"\1", raw)
    raw = _BOLD_RE.sub(r"\1", raw)
    raw = _ITALIC_RE.sub(r"\1", raw)
    raw = raw.replace("`", "")
    lines = [re.sub(r"[ \t]{2,}", " ", line).rstrip() for line in raw.split("\n")]
    body = _MULTI_NL_RE.sub("\n\n", "\n".join(lines)).strip()
    return body


def text_for_embedding(
    text: str,
    *,
    filename: str = "",
    hostname: str | None = None,
    source_table: str | None = None,
) -> str:
    """Passage for bge-style embedders: who/what, then the cleaned facts.

    The query stays the user's words. Identity lives only on the passage, so
    «PC-01 RAM» still hits the host card after the library is reindexed.
    """
    body = clean_knowledge_body(text) or (text or "").strip()
    bits: list[str] = []
    table = (source_table or "").strip()
    if table:
        bits.append(_TABLE_LABEL.get(table, table))
    host = (hostname or "").strip()
    if host:
        bits.append(host)
    name = Path(filename).name.strip() if filename else ""
    if name:
        bits.append(name)
    head = " · ".join(bits)
    if not body:
        return head or " "
    if head and head not in body[:240]:
        return f"{head}\n{body}"
    return body


def render_knowledge_card(
    *,
    index: int,
    filename: str,
    content: str,
    hint: str = "",
    source_table: str | None = None,
    hostname: str | None = None,
) -> str:
    """One source the chat model can quote. No score, doc_id, or chunk index."""
    name = Path(filename).name or (filename or "").strip() or "документ"
    kind = (hint or "").strip() or _TABLE_LABEL.get((source_table or "").strip(), "") or "документ"
    lines = [f"[{index}] Файл: {name}", f"Вид: {kind}"]
    host = (hostname or "").strip()
    if host and host not in {"—", "-"}:
        lines.append(f"Хост: {host}")
    lines.append(clean_knowledge_body(content) or "(пусто)")
    return "\n".join(lines)


async def embed_query(question: str) -> list[float]:
    q = clean_knowledge_body(question) or (question or "").strip() or " "
    vecs = await embed_texts([q])
    return vecs[0]


def _doc_storage_path(row: WikiRagDocument) -> Path:
    base = (settings.wiki_rag_dir or "wiki_rag_docs").strip() or "wiki_rag_docs"
    root = Path(base)
    if not root.is_absolute():
        root = Path(__file__).resolve().parent.parent / root
    rel = str(row.stored_filename or "").replace("\\", "/").strip("/")
    return root / rel if rel else root


def document_outline(pieces: list[TextChunk], *, limit: int = 48) -> str | None:
    """Section titles saved on the document so the map and the agent can see the shape."""
    rows: list[dict[str, Any]] = []
    for piece in pieces:
        section = ""
        if piece.meta:
            section = str(piece.meta.get("section") or "").strip()
        if not section:
            continue
        if rows and rows[-1]["section"] == section:
            rows[-1]["chunks"] = int(rows[-1]["chunks"]) + 1
        else:
            rows.append({"section": section[:80], "chunks": 1})
        if len(rows) >= limit:
            break
    if not rows:
        return None
    return json.dumps(rows, ensure_ascii=False)


def outline_titles(raw: str | list[Any] | None, *, limit: int = 6) -> list[str]:
    """Short section names only. Chunk text never leaves this helper."""
    items: list = []
    if isinstance(raw, list):
        items = raw
    elif isinstance(raw, str) and raw.strip():
        try:
            parsed = json.loads(raw)
        except (json.JSONDecodeError, TypeError):
            return []
        if isinstance(parsed, list):
            items = parsed
    titles: list[str] = []
    for item in items:
        if isinstance(item, dict):
            text = str(item.get("section") or "")
        else:
            text = str(item or "")
        text = re.sub(r"\s+", " ", text).strip()
        if not text:
            continue
        titles.append(text[:80])
        if len(titles) >= limit:
            break
    return titles


def _remember_outline(row: WikiRagDocument, pieces: list[TextChunk]) -> None:
    row.outline_json = document_outline(pieces)


def _meta_json(piece: TextChunk) -> str | None:
    if not piece.meta:
        return None
    try:
        return json.dumps(piece.meta, ensure_ascii=False)
    except (TypeError, ValueError):
        return None


def _make_wiki_chunk(
    doc_id: int,
    piece: TextChunk,
    chunk_index: int,
    emb: list[float] | None,
    model: str | None,
) -> WikiRagChunk:
    return WikiRagChunk(
        document_id=doc_id,
        chunk_index=chunk_index,
        content=piece.text,
        embedding=_encode_embedding(emb) if emb else None,
        embedding_model=model,
        char_start=piece.char_start,
        char_end=piece.char_end,
        source_kind=piece.source_kind,
        source_table=piece.source_table,
        hostname=piece.hostname,
        computer_id=piece.computer_id,
        snapshot_at=piece.snapshot_at,
        meta_json=_meta_json(piece),
    )


async def _store_russian_search_vector(db: AsyncSession, chunk_id: int, content: str) -> None:
    """Keep lexical retrieval available even when embeddings are offline."""
    if db.get_bind().dialect.name != "postgresql":
        return
    await db.execute(
        text(
            "UPDATE wiki_rag_chunks "
            "SET search_vector = to_tsvector('russian', :content) "
            "WHERE id = :id"
        ),
        {"id": chunk_id, "content": content},
    )


async def _refresh_search_vectors_for_document(db: AsyncSession, doc_id: int) -> None:
    """One UPDATE for all chunks of a document (avoids N round-trips)."""
    if db.get_bind().dialect.name != "postgresql":
        return
    await db.execute(
        text(
            "UPDATE wiki_rag_chunks "
            "SET search_vector = to_tsvector('russian', content) "
            "WHERE document_id = :doc_id"
        ),
        {"doc_id": int(doc_id)},
    )


async def _persist_chunks(
    db: AsyncSession,
    doc_id: int,
    pieces: list[TextChunk],
    embeddings: list[list[float] | None],
    model: str | None,
) -> int:
    """Bulk-insert chunks then batch-update FTS + pgvector (Chroma.from_documents-style)."""
    dims = embed_dims()
    rows: list[WikiRagChunk] = []
    for i, (piece, emb) in enumerate(zip(pieces, embeddings)):
        ch = _make_wiki_chunk(doc_id, piece, i, emb, model)
        db.add(ch)
        rows.append(ch)
    await db.flush()

    await _refresh_search_vectors_for_document(db, doc_id)

    vec_pairs: list[tuple[int, list[float]]] = []
    vectors_ok = 0
    for ch, emb in zip(rows, embeddings):
        if not emb:
            continue
        if len(emb) == dims:
            vec_pairs.append((int(ch.id), emb))
            vectors_ok += 1
        else:
            # Dim mismatch — JSON embedding still present on the row
            vectors_ok += 1
    if vec_pairs:
        await store_embedding_vecs_bulk(db, vec_pairs)
    return vectors_ok


async def index_document(db: AsyncSession, doc_id: int) -> WikiRagDocument:
    row = await db.get(WikiRagDocument, doc_id)
    if row is None:
        raise ValueError(f"document {doc_id} not found")

    path = _doc_storage_path(row)
    try:
        if not path.is_file():
            raise FileNotFoundError("Файл на диске не найден")
        kind, text, _ = extract_plaintext(path, row.original_filename, for_index=True)
        if kind == "image":
            pieces = []
        elif kind == "binary" and not (text or "").strip():
            pieces = []
        else:
            pieces = prepare_document_chunks(row.original_filename, kind, text or "", path=path)

        digest = source_digest(text or "")
        finger = embed_fingerprint(embed_model())
        if (
            pieces
            and row.content_hash == digest
            and row.embed_fingerprint == finger
            and row.index_status == INDEX_READY
            and int(row.chunk_count or 0) > 0
        ):
            return row

        row.index_status = INDEX_PENDING
        row.index_error = None
        await db.commit()

        await db.execute(delete(WikiRagChunk).where(WikiRagChunk.document_id == doc_id))

        if not pieces:
            row.chunk_count = 0
            row.outline_json = None
            row.content_hash = digest
            row.embed_fingerprint = embed_fingerprint("off")
            row.index_status = INDEX_READY
            row.index_error = None
            row.indexed_at = datetime.now(timezone.utc)
            await db.commit()
            await db.refresh(row)
            return row

        embeddings: list[list[float] | None]
        model: str | None = embed_model()
        embed_note: str | None = None
        try:
            embeddings = list(
                await embed_texts(
                    [
                        text_for_embedding(
                            p.text,
                            filename=row.original_filename or "",
                            hostname=p.hostname,
                            source_table=p.source_table,
                        )
                        for p in pieces
                    ]
                )
            )
        except Exception as emb_err:
            log.warning(
                "wikirag_embed_fallback_keyword",
                extra={"document_id": doc_id, "error": str(emb_err)[:500]},
            )
            embeddings = [None] * len(pieces)
            model = None
            embed_note = (
                f"embed:off — чанки без векторов ({embed_model()} недоступна). "
                "Поиск по тексту. Проверьте LM Studio/Ollama и WIKI_RAG_EMBED_MODEL."
            )[:2000]

        vectors_ok = await _persist_chunks(db, doc_id, pieces, embeddings, model)

        row.chunk_count = len(pieces)
        _remember_outline(row, pieces)
        row.content_hash = digest
        row.embed_fingerprint = finger if vectors_ok else embed_fingerprint("off")
        row.index_status = INDEX_READY
        if embed_note:
            row.index_error = embed_note
        elif vectors_ok == 0 and pieces:
            row.index_error = (
                f"embed:off — векторы не записаны (ожидалось {embed_dims()} dims, модель {embed_model()})."
            )[:2000]
        else:
            row.index_error = None
        row.indexed_at = datetime.now(timezone.utc)
        await db.commit()
        await db.refresh(row)
        try:
            from app.wikirag_board import ingest_document_id

            await ingest_document_id(db, doc_id)
        except Exception as board_err:
            log.warning("wikirag_board_ingest_failed", extra={"document_id": doc_id, "error": str(board_err)[:400]})
        return row
    except Exception as e:
        log.warning("wikirag_index_failed", extra={"document_id": doc_id, "error": str(e)})
        try:
            await db.rollback()
        except Exception:
            pass
        row = await db.get(WikiRagDocument, doc_id)
        if row is None:
            raise
        row.index_status = INDEX_ERROR
        row.index_error = str(e)[:2000]
        row.chunk_count = 0
        row.outline_json = None
        await db.commit()
        await db.refresh(row)
        return row


async def reindex_all(db: AsyncSession) -> dict[str, int]:
    """Последовательная переиндексация (одна сессия). Для фона — очередь wikirag_index_queue."""
    r = await db.execute(select(WikiRagDocument.id).order_by(WikiRagDocument.id.asc()))
    ids = [int(x) for x in r.scalars().all()]
    ok = 0
    failed = 0
    for doc_id in ids:
        row = await index_document(db, doc_id)
        if row.index_status == INDEX_READY:
            ok += 1
        else:
            failed += 1
    return {"indexed": ok, "failed": failed, "total": len(ids)}


async def index_document_task(doc_id: int) -> None:
    from app.database import AsyncSessionLocal

    try:
        async with AsyncSessionLocal() as db:
            await index_document(db, doc_id)
    except Exception as e:
        log.warning("wikirag_index_task_failed", extra={"document_id": doc_id, "error": str(e)})


async def reindex_all_task() -> None:
    """Enqueue every document onto the serial index queue."""
    from app.database import AsyncSessionLocal
    from app.wikirag_index_queue import wikirag_index_queue

    try:
        async with AsyncSessionLocal() as db:
            r = await db.execute(select(WikiRagDocument.id).order_by(WikiRagDocument.id.asc()))
            ids = [int(x) for x in r.scalars().all()]
    except Exception as e:
        log.warning("wikirag_reindex_all_task_failed", extra={"error": str(e)})
        return
    wikirag_index_queue.enqueue(*ids)


async def reindex_ids_task(ids: list[int]) -> None:
    """Enqueue selected ids (deduped by the queue)."""
    from app.wikirag_index_queue import wikirag_index_queue

    wikirag_index_queue.enqueue(*ids)


async def index_document_keyword_only(db: AsyncSession, doc_id: int) -> WikiRagDocument:
    """Быстрая индексация без вызова embed API (чанки для keyword RAG)."""
    row = await db.get(WikiRagDocument, doc_id)
    if row is None:
        raise ValueError(f"document {doc_id} not found")

    row.index_status = INDEX_PENDING
    row.index_error = None
    await db.commit()

    path = _doc_storage_path(row)
    try:
        if not path.is_file():
            raise FileNotFoundError("Файл на диске не найден")
        kind, text, _ = extract_plaintext(path, row.original_filename, for_index=True)
        if kind == "image" or (kind == "binary" and not (text or "").strip()):
            pieces = []
        else:
            pieces = prepare_document_chunks(row.original_filename, kind, text or "", path=path)

        await db.execute(delete(WikiRagChunk).where(WikiRagChunk.document_id == doc_id))
        for i, piece in enumerate(pieces):
            db.add(_make_wiki_chunk(doc_id, piece, i, None, None))
        await db.flush()
        await _refresh_search_vectors_for_document(db, doc_id)
        row.chunk_count = len(pieces)
        _remember_outline(row, pieces)
        row.content_hash = source_digest(text or "")
        row.embed_fingerprint = embed_fingerprint("off")
        row.index_status = INDEX_READY
        row.index_error = (
            f"embed:off — быстрая индексация без векторов ({embed_model()}). "
            "Нажмите «Переиндексировать» при доступной модели эмбеддингов."
        )[:2000]
        row.indexed_at = datetime.now(timezone.utc)
        await db.commit()
        await db.refresh(row)
        try:
            from app.wikirag_board import ingest_document_id

            await ingest_document_id(db, doc_id)
        except Exception as board_err:
            log.warning("wikirag_board_ingest_failed", extra={"document_id": doc_id, "error": str(board_err)[:400]})
        return row
    except Exception as e:
        log.warning("wikirag_index_keyword_failed", extra={"document_id": doc_id, "error": str(e)})
        try:
            await db.rollback()
        except Exception:
            pass
        row = await db.get(WikiRagDocument, doc_id)
        if row is None:
            raise
        row.index_status = INDEX_ERROR
        row.index_error = str(e)[:2000]
        row.chunk_count = 0
        row.outline_json = None
        await db.commit()
        await db.refresh(row)
        return row


def _keyword_boost(text: str, filename: str, keywords: set[str]) -> float:
    if not keywords:
        return 0.0
    hay = f"{filename}\n{text}".lower()
    hits = sum(1 for w in keywords if w in hay)
    return hits / max(len(keywords), 1)


@dataclass
class RetrievedChunk:
    document_id: int
    filename: str
    content: str
    score: float
    chunk_index: int
    source_kind: str | None = None
    source_table: str | None = None
    hostname: str | None = None
    computer_id: int | None = None


def _hybrid_score(semantic: float, content: str, filename: str, keywords: set[str]) -> float:
    boost = _keyword_boost(content, filename, keywords)
    return 0.82 * semantic + 0.18 * boost


def _retrieved_from_row(row: dict[str, Any], keywords: set[str]) -> RetrievedChunk:
    filename = str(row.get("filename") or "")
    content = str(row.get("content") or "")
    semantic = float(row.get("score") or 0.0)
    return RetrievedChunk(
        document_id=int(row["document_id"]),
        filename=filename,
        content=content,
        score=_hybrid_score(semantic, content, filename, keywords),
        chunk_index=int(row.get("chunk_index") or 0),
        source_kind=row.get("source_kind"),
        source_table=row.get("source_table"),
        hostname=row.get("hostname"),
        computer_id=int(row["computer_id"]) if row.get("computer_id") is not None else None,
    )


def _retrieved_from_chunk(ch: WikiRagChunk, doc_by_id: dict[int, WikiRagDocument], score: float) -> RetrievedChunk:
    doc = doc_by_id.get(ch.document_id) or ch.document
    return RetrievedChunk(
        document_id=ch.document_id,
        filename=doc.original_filename if doc else "",
        content=ch.content or "",
        score=score,
        chunk_index=int(ch.chunk_index or 0),
        source_kind=ch.source_kind,
        source_table=ch.source_table,
        hostname=ch.hostname,
        computer_id=ch.computer_id,
    )


def _chunk_key(chunk: RetrievedChunk) -> tuple[int, int]:
    return chunk.document_id, chunk.chunk_index


async def _retrieve_keyword_chunks(
    db: AsyncSession,
    question: str,
    doc_ids: list[int],
    doc_by_id: dict[int, WikiRagDocument],
    *,
    top_k: int,
) -> list[RetrievedChunk]:
    """Russian FTS first, with a portable exact-token fallback for embed:off."""
    keywords = context_keywords(question)
    if not keywords:
        return []
    if db.get_bind().dialect.name == "postgresql":
        try:
            rows = (
                await db.execute(
                    text(
                        """
                        SELECT c.document_id, c.chunk_index, c.content, c.source_kind, c.source_table,
                               c.hostname, c.computer_id, d.original_filename AS filename,
                               ts_rank_cd(c.search_vector, plainto_tsquery('russian', :question)) AS score
                        FROM wiki_rag_chunks c
                        JOIN wiki_rag_documents d ON d.id = c.document_id
                        WHERE c.document_id IN :ids
                          AND c.search_vector @@ plainto_tsquery('russian', :question)
                        ORDER BY score DESC, c.document_id, c.chunk_index
                        LIMIT :limit
                        """
                    ).bindparams(bindparam("ids", expanding=True)),
                    {"question": question, "ids": doc_ids, "limit": top_k},
                )
            ).mappings().all()
            if rows:
                return [_retrieved_from_row(dict(row), keywords) for row in rows]
        except Exception as e:
            log.info("wikirag_fts_search_failed", extra={"error": str(e)[:300]})

    r = await db.execute(
        select(WikiRagChunk)
        .where(WikiRagChunk.document_id.in_(doc_ids))
        .options(selectinload(WikiRagChunk.document))
    )
    candidates: list[RetrievedChunk] = []
    for ch in r.scalars().all():
        item = _retrieved_from_chunk(ch, doc_by_id, 0.0)
        hits = _keyword_boost(item.content, item.filename, keywords)
        if hits > 0:
            item.score = hits
            candidates.append(item)
    candidates.sort(key=lambda item: (-item.score, item.document_id, item.chunk_index))
    return candidates[:top_k]


def _like_escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


async def _retrieve_exact_chunks(
    db: AsyncSession,
    question: str,
    doc_ids: list[int],
    doc_by_id: dict[int, WikiRagDocument],
    *,
    top_k: int,
) -> list[RetrievedChunk]:
    """Literal match for order numbers and error codes that FTS stems away."""
    codes = query_codes(question)
    if not codes or not doc_ids:
        return []
    clauses = []
    params: dict[str, Any] = {"ids": doc_ids, "limit": top_k}
    for index, code in enumerate(codes):
        key = f"p{index}"
        params[key] = f"%{_like_escape(code.lower())}%"
        clauses.append(f"lower(c.content) LIKE :{key} ESCAPE '\\'")
    try:
        rows = (
            await db.execute(
                text(
                    f"""
                    SELECT c.document_id, c.chunk_index, c.content, c.source_kind, c.source_table,
                           c.hostname, c.computer_id, d.original_filename AS filename,
                           1.0 AS score
                    FROM wiki_rag_chunks c
                    JOIN wiki_rag_documents d ON d.id = c.document_id
                    WHERE c.document_id IN :ids
                      AND ({' OR '.join(clauses)})
                    ORDER BY c.document_id, c.chunk_index
                    LIMIT :limit
                    """
                ).bindparams(bindparam("ids", expanding=True)),
                params,
            )
        ).mappings().all()
    except Exception as exc:
        log.info("wikirag_exact_search_failed", extra={"error": str(exc)[:300]})
        return []
    return [_retrieved_from_row(dict(row), set()) for row in rows]


def _rerank_deterministic(question: str, chunks: list[RetrievedChunk]) -> list[RetrievedChunk]:
    """Stable second pass: exact codes, then shared words, then fusion score."""
    keywords = context_keywords(question)
    codes = [code.lower() for code in query_codes(question)]

    def sort_key(chunk: RetrievedChunk) -> tuple:
        hay = f"{chunk.filename}\n{chunk.content}".lower()
        code_hits = sum(1 for code in codes if code in hay)
        overlap = sum(1 for word in keywords if word in hay)
        return (-code_hits, -overlap, -float(chunk.score), chunk.document_id, chunk.chunk_index)

    return sorted(chunks, key=sort_key)


async def _attach_neighbors(
    db: AsyncSession,
    ranked: list[RetrievedChunk],
    doc_by_id: dict[int, WikiRagDocument],
    *,
    limit: int,
) -> list[RetrievedChunk]:
    """Keep the sentence before and after a hit so the passage is not a mid-cut."""
    if not ranked:
        return []
    wanted: list[tuple[int, int]] = []
    have = {_chunk_key(chunk) for chunk in ranked}
    for chunk in ranked:
        for delta in (-1, 1):
            key = (chunk.document_id, chunk.chunk_index + delta)
            if key[1] < 0 or key in have:
                continue
            have.add(key)
            wanted.append(key)
    neighbors: dict[tuple[int, int], RetrievedChunk] = {}
    if wanted:
        try:
            rows = (
                await db.execute(
                    select(WikiRagChunk)
                    .where(
                        or_(
                            *[
                                and_(
                                    WikiRagChunk.document_id == doc_id,
                                    WikiRagChunk.chunk_index == chunk_index,
                                )
                                for doc_id, chunk_index in wanted[:48]
                            ]
                        )
                    )
                    .options(selectinload(WikiRagChunk.document))
                )
            ).scalars().all()
            for row in rows:
                item = _retrieved_from_chunk(row, doc_by_id, 0.0)
                neighbors[_chunk_key(item)] = item
        except Exception as exc:
            log.info("wikirag_neighbor_failed", extra={"error": str(exc)[:300]})
    out: list[RetrievedChunk] = []
    seen: set[tuple[int, int]] = set()
    for chunk in ranked:
        prev = neighbors.get((chunk.document_id, chunk.chunk_index - 1))
        nxt = neighbors.get((chunk.document_id, chunk.chunk_index + 1))
        for item in (prev, chunk, nxt):
            if item is None:
                continue
            key = _chunk_key(item)
            if key in seen:
                continue
            if item is not chunk:
                item.score = chunk.score
            seen.add(key)
            out.append(item)
            if len(out) >= limit:
                return out
    return out


def _rrf_fuse(
    semantic: list[RetrievedChunk],
    lexical: list[RetrievedChunk],
    *,
    top_k: int,
    extra: list[list[RetrievedChunk]] | None = None,
) -> list[RetrievedChunk]:
    """Fuse independent dense and lexical rankings without mixing score scales."""
    merged: dict[tuple[int, int], RetrievedChunk] = {}
    scores: dict[tuple[int, int], float] = {}
    rankings: list[list[RetrievedChunk]] = [semantic, lexical]
    if extra:
        rankings.extend(extra)
    for ranking in rankings:
        for rank, item in enumerate(ranking, start=1):
            key = _chunk_key(item)
            merged.setdefault(key, item)
            scores[key] = scores.get(key, 0.0) + 1.0 / (60 + rank)
    out = list(merged.values())
    for item in out:
        item.score = scores[_chunk_key(item)]
    out.sort(key=lambda item: (-item.score, item.document_id, item.chunk_index))
    return out[:top_k]


async def retrieve_relevant_chunks(
    db: AsyncSession,
    question: str,
    documents: list[WikiRagDocument],
    *,
    top_k: int | None = None,
) -> list[RetrievedChunk]:
    """Return RRF-fused dense + Russian lexical results; lexical works without embeddings."""
    if not documents:
        return []
    doc_ids = [d.id for d in documents]
    doc_by_id = {d.id: d for d in documents}
    k = top_k or retrieve_top_k()

    keywords = context_keywords(question)
    pool = max(k * 3, k)
    lexical = await _retrieve_keyword_chunks(
        db, question, doc_ids, doc_by_id, top_k=pool
    )
    exact = await _retrieve_exact_chunks(db, question, doc_ids, doc_by_id, top_k=pool)
    semantic: list[RetrievedChunk] = []
    try:
        q_vec = await embed_query(question)
        vec_hits = await search_by_vector(db, q_vec, doc_ids, top_k=pool)
        if vec_hits:
            semantic = [_retrieved_from_row(row, keywords) for row in vec_hits]
        else:
            r = await db.execute(
                select(WikiRagChunk)
                .where(WikiRagChunk.document_id.in_(doc_ids))
                .options(selectinload(WikiRagChunk.document))
            )
            for ch in r.scalars().all():
                emb = _decode_embedding(ch.embedding)
                if not emb:
                    continue
                item = _retrieved_from_chunk(ch, doc_by_id, cosine_similarity(q_vec, emb))
                if item.score >= 0.34:
                    semantic.append(item)
            semantic.sort(key=lambda item: (-item.score, item.document_id, item.chunk_index))
            semantic = semantic[:pool]
    except Exception as e:
        log.info("wikirag_embed_query_failed", extra={"error": str(e)[:300]})
    fused = _rrf_fuse(semantic, lexical, top_k=pool, extra=[exact] if exact else None)
    ranked = _rerank_deterministic(question, fused)[:k]
    return await _attach_neighbors(db, ranked, doc_by_id, limit=max(k * 3, k))


def build_context_from_chunks(
    chunks: list[RetrievedChunk],
    *,
    max_chars: int,
    doc_hint_fn: Any = None,
) -> tuple[str, list[dict[str, str | int]]]:
    blocks: list[str] = []
    meta: list[dict[str, str | int]] = []
    used = 0
    seen_meta: set[int] = set()
    card_n = 0
    for ch in chunks:
        hint = doc_hint_fn(ch.filename) if callable(doc_hint_fn) else ""
        card_n += 1
        block = render_knowledge_card(
            index=card_n,
            filename=ch.filename,
            content=ch.content,
            hint=str(hint or ""),
            source_table=ch.source_table,
            hostname=ch.hostname,
        )
        if used + len(block) > max_chars:
            if blocks:
                break
            cut = block.rfind("\n\n", 0, max_chars)
            if cut < 400:
                cut = block.rfind("\n", 0, max_chars)
            if cut < 400:
                break
            block = block[:cut].rstrip()
        blocks.append(block)
        used += len(block)
        if ch.document_id not in seen_meta:
            meta.append({"id": ch.document_id, "filename": ch.filename, "chars": len(ch.content)})
            seen_meta.add(ch.document_id)
        else:
            for m in meta:
                if m["id"] == ch.document_id:
                    m["chars"] = int(m["chars"]) + len(ch.content)
                    break
    return "\n\n".join(blocks), meta
