"""Deterministic WikiRAG tools: search_wiki, query_corax, get_computer, search_*.

Local 3B models often lack reliable function-calling, so the server runs tools
and injects structured results + source citations into the prompt.

Park-wide questions (lists, filters, ticket analysis) must not rely on RAG
top-k alone — embeddings only surface a few similar PC chunks. Live search
tools return a focused selection with totals so the model can reason over
the right subset without dumping all 50+ hosts into the window.
"""

from __future__ import annotations

import contextvars
import json
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models import (
    Computer,
    InstalledSoftware,
    NetworkDevice,
    Printer,
    ServiceRequestNote,
    User,
    WikiRagDocument,
    service_request_assignees,
)
from app.wikirag_corax import (
    _is_weakest_pc_question,
    _load_snapshot,
    _parse_printer_supplies,
    _toner_min_percent,
    build_inventory_analysis_hint,
    build_weakest_pcs_table,
)
from app.network_classify import infer_network_role
from app.printer_cleanup import is_noise_printer_name
from app.wikirag_index import build_context_from_chunks, passage_excerpt, retrieve_relevant_chunks
from app.wikirag_lm import QuestionFocus, classify_wikirag_question

_LAST_TOOL_DATA: contextvars.ContextVar[dict[str, Any]] = contextvars.ContextVar(
    "corax_tool_data",
    default={},
)


def publish_tool_data(data: dict[str, Any]) -> None:
    _LAST_TOOL_DATA.set(dict(data))


def take_tool_data() -> dict[str, Any]:
    data = dict(_LAST_TOOL_DATA.get() or {})
    _LAST_TOOL_DATA.set({})
    return data


# Жёсткий потолок tool-контекста (legacy path). Classic RAG uses retrieve top-k instead.
_TOOL_CONTEXT_MAX_CHARS = 18000
_WIKI_CHUNK_MAX_CHARS = 6000
_WIKI_TOP_K = 8
_SEARCH_PC_LIMIT = 15
_SEARCH_PC_LIMIT_MAX = 40
_SEARCH_TICKET_LIMIT = 20
_SEARCH_PRINTER_LIMIT = 25
_SEARCH_PRINTER_LIMIT_MAX = 60
_TOOL_RESULT_MAX_CHARS = 6000

_PARK_WIDE_RE = re.compile(
    r"(список|все\s+пк|весь\s+парк|сколько|у\s+кого|каки[ех]\s+пк|по\s+парку|"
    r"сравн|анализ|разбит|распредел|топ\s|слаб|фильтр|найди|покажи\s+пк|"
    r"list\s+pc|how\s+many|which\s+pc|compare|analyze)",
    re.IGNORECASE,
)


_HOSTNAME_RE = re.compile(
    r"\b([A-Za-z0-9][A-Za-z0-9_-]{2,31})\b"
)
_IPV4_RE = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
_NOISE_HOST = {
    "win10",
    "win11",
    "windows",
    "linux",
    "кому",
    "лучше",
    "ставить",
    "обновить",
    "принтер",
    "corax",
    "wiki",
    "rag",
}


@dataclass
class RagSource:
    kind: str  # wiki_chunk | corax_live | corax_tool
    label: str
    document_id: int | None = None
    filename: str | None = None
    chunk_index: int | None = None
    hostname: str | None = None
    computer_id: int | None = None
    source_table: str | None = None
    score: float | None = None
    excerpt: str = ""

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        if self.score is not None:
            d["score"] = round(float(self.score), 4)
        return {k: v for k, v in d.items() if v is not None and v != ""}


@dataclass
class ToolPack:
    context: str
    sources: list[RagSource] = field(default_factory=list)
    tools_used: list[str] = field(default_factory=list)
    stats: dict[str, Any] = field(default_factory=dict)

    def sources_for_api(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for s in self.sources[:24]:
            item: dict[str, Any] = {
                "kind": s.kind,
                "label": s.label,
                "excerpt": passage_excerpt(s.excerpt or ""),
            }
            if s.document_id is not None:
                item["document_id"] = s.document_id
            if s.filename:
                item["filename"] = s.filename
            if s.chunk_index is not None:
                item["chunk_index"] = s.chunk_index
            if s.hostname:
                item["hostname"] = s.hostname
            if s.computer_id is not None:
                item["computer_id"] = s.computer_id
            if s.source_table:
                item["source_table"] = s.source_table
            if s.score is not None:
                item["score"] = round(float(s.score), 4)
            out.append(item)
        return out


def _guess_hostnames(question: str, known: set[str]) -> list[str]:
    q = question or ""
    hits: list[str] = []
    lower_known = {h.lower(): h for h in known if h}
    for m in _HOSTNAME_RE.finditer(q):
        token = m.group(1)
        low = token.lower()
        if low in _NOISE_HOST or len(low) < 3:
            continue
        if low in lower_known:
            hits.append(lower_known[low])
        elif "-" in token or token.upper() == token or re.search(r"\d", token):
            # Likely hostname-ish even if not in inventory yet
            if token not in hits:
                hits.append(token)
    # Also substring match for known hostnames
    q_low = q.lower()
    for h in known:
        if h and h.lower() in q_low and h not in hits:
            hits.append(h)
    return hits[:8]


def _clip_tool_text(text: str, *, max_chars: int = _TOOL_RESULT_MAX_CHARS) -> str:
    t = (text or "").strip()
    if len(t) <= max_chars:
        return t
    return t[: max_chars - 20].rstrip() + "\n… [обрезано]"


async def tool_search_wiki(
    db: AsyncSession,
    question: str,
    documents: list[WikiRagDocument],
    *,
    top_k: int = _WIKI_TOP_K,
    max_chars: int = _WIKI_CHUNK_MAX_CHARS,
) -> tuple[str, list[RagSource]]:
    if not documents:
        return "", []
    k = max(1, min(int(top_k or _WIKI_TOP_K), 15))
    cap = max(800, min(int(max_chars or _WIKI_CHUNK_MAX_CHARS), 12_000))
    ranked = await retrieve_relevant_chunks(db, question, documents, top_k=k)
    if not ranked:
        return "", []
    block, _meta = build_context_from_chunks(ranked, max_chars=cap)
    sources = [
        RagSource(
            kind="wiki_chunk",
            label=f"{ch.filename} · chunk {ch.chunk_index}",
            document_id=ch.document_id,
            filename=ch.filename,
            chunk_index=ch.chunk_index,
            hostname=getattr(ch, "hostname", None),
            computer_id=getattr(ch, "computer_id", None),
            source_table=getattr(ch, "source_table", None),
            score=ch.score,
            excerpt=passage_excerpt(ch.content or ""),
        )
        for ch in ranked
    ]
    return _clip_tool_text(f"### tool:search_wiki\n{block}"), sources


_LIBRARY_QUESTION_RE = re.compile(
    r"(баз\w*\s+знан\w*|документ\w*|регламент\w*|инструкц\w*|заметк\w*|вики|wiki|папк\w*|карт\w*\s+знан\w*)",
    re.IGNORECASE,
)


def library_question(question: str) -> bool:
    return bool(_LIBRARY_QUESTION_RE.search(question or ""))


def _index_state_label(status: str) -> str:
    if status == "ready":
        return "в индексе"
    if status == "error":
        return "ошибка индекса"
    return "ещё не в индексе"


async def library_catalog(db: AsyncSession) -> list[Any]:
    """Names, index state and section titles. No chunk text."""
    result = await db.execute(
        select(
            WikiRagDocument.original_filename,
            WikiRagDocument.index_status,
            WikiRagDocument.chunk_count,
            WikiRagDocument.outline_json,
        )
    )
    rows: list[Any] = []
    for filename, status, chunks, outline in result.all():
        rows.append(
            type(
                "CatalogDoc",
                (),
                {
                    "original_filename": filename,
                    "index_status": status,
                    "chunk_count": chunks,
                    "outline_json": outline,
                },
            )()
        )
    return rows


def tool_survey_wiki(documents: list[Any], *, query: str = "") -> tuple[str, list[RagSource]]:
    """Poster of the library: names, folders, index state, section titles. No chunk text."""
    from app.wikirag_index import outline_titles

    rows: list[tuple[str, str, int, list[str]]] = []
    ready = pending = failed = 0
    for doc in documents or []:
        path = str(getattr(doc, "original_filename", "") or "").replace("\\", "/").strip().strip("/")
        if not path or ".." in path.split("/"):
            continue
        status = (getattr(doc, "index_status", None) or "pending").strip().lower()
        if status == "ready":
            ready += 1
        elif status == "error":
            failed += 1
        else:
            pending += 1
        try:
            chunks = max(0, int(getattr(doc, "chunk_count", 0) or 0))
        except (TypeError, ValueError):
            chunks = 0
        sections = outline_titles(getattr(doc, "outline_json", None), limit=8)
        rows.append((path[:180], status, chunks, sections))
    if not rows:
        text = "### tool:survey_wiki\nБиблиотека пуста. Документов нет."
        return text, [RagSource(kind="wiki_catalog", label="Библиотека", excerpt="документов нет")]

    tokens = re.findall(r"[a-zа-яё0-9_-]{4,}", (query or "").lower())

    def rank(row: tuple[str, str, int, list[str]]) -> tuple[int, str]:
        hay = f"{row[0]} {' '.join(row[3])}".lower()
        hits = sum(1 for token in tokens if token in hay)
        return (-hits, row[0].lower())

    rows.sort(key=rank)
    lines = [
        "### tool:survey_wiki",
        (
            f"Библиотека: документов={len(rows)}, в индексе={ready}, "
            f"ждут={pending}, ошибка={failed}. Ниже имена и разделы, не текст файлов."
        ),
    ]
    shown = 0
    current_folder = None
    for path, status, chunks, sections in rows:
        if shown >= 30:
            break
        folder = path.rsplit("/", 1)[0] if "/" in path else ""
        if folder != current_folder:
            current_folder = folder
            lines.append(f"Папка: {folder or 'корень'}")
        extra = ""
        if sections:
            preview = ", ".join(sections[:4])
            more = len(sections) - 4
            if more > 0:
                preview = f"{preview} (+{more})"
            extra = f" · разделы: {preview}"
        lines.append(f"- {path} · {_index_state_label(status)} · чанков={chunks}{extra}")
        shown += 1
    hidden = len(rows) - shown
    if hidden > 0:
        lines.append(f"Ещё файлов: {hidden}. Уточни папку или имя.")
    excerpt = f"документов={len(rows)}, в индексе={ready}"
    return _clip_tool_text("\n".join(lines)), [
        RagSource(kind="wiki_catalog", label="Библиотека", excerpt=excerpt)
    ]


def _pc_card(pc: Computer, *, software_n: int = 12, compact: bool = False) -> str:
    if compact:
        return (
            f"- {pc.hostname} os={pc.os_name or '—'} "
            f"ver={pc.os_version or '—'} ram={pc.ram_gb if pc.ram_gb is not None else '—'} "
            f"cpu={pc.cpu or '—'} ip={pc.ip_address or '—'}"
        )
    tags = ", ".join(t.name for t in (pc.tags or [])[:10]) or "—"
    sw = ", ".join((s.name or "") for s in (pc.software or [])[:software_n] if s.name) or "—"
    return (
        f"- computer_id={pc.id} hostname={pc.hostname} os={pc.os_name or '—'} "
        f"ver={pc.os_version or '—'} ram_gb={pc.ram_gb if pc.ram_gb is not None else '—'} "
        f"cpu={pc.cpu or '—'} ip={pc.ip_address or '—'} location={pc.location or '—'} "
        f"user={_pc_user(pc)} tags=[{tags}] software=[{sw}]"
    )


def _pc_aggregates(pcs: list[Computer], *, term: str | None = None) -> list[str]:
    """Compact histograms so a 500-PC match set does not dump into the prompt."""
    if not pcs:
        return []
    os_hist: dict[str, int] = {}
    ram_buckets = {"≤4": 0, "5–8": 0, "9–16": 0, ">16": 0, "?": 0}
    for pc in pcs:
        key = (pc.os_name or "неизвестно").strip() or "неизвестно"
        if pc.os_version:
            key = f"{key} {pc.os_version}".strip()
        os_hist[key] = os_hist.get(key, 0) + 1
        ram = pc.ram_gb
        if ram is None:
            ram_buckets["?"] += 1
        elif float(ram) <= 4:
            ram_buckets["≤4"] += 1
        elif float(ram) <= 8:
            ram_buckets["5–8"] += 1
        elif float(ram) <= 16:
            ram_buckets["9–16"] += 1
        else:
            ram_buckets[">16"] += 1
    lines = [
        "Агрегаты по совпавшим:",
        "ОС: " + ", ".join(f"{k}={v}" for k, v in sorted(os_hist.items(), key=lambda x: -x[1])[:10]),
        "RAM: " + ", ".join(f"{k}={v}" for k, v in ram_buckets.items() if v),
    ]
    needle = (term or "").strip().lower()
    if needle:
        hits = 0
        for pc in pcs:
            sw = " ".join((s.name or "") for s in (pc.software or [])[:100]).lower()
            if needle in sw:
                hits += 1
        lines.append(f"ПО «{term}»: на {hits} из {len(pcs)}")
    return lines


def needs_live_inventory_tools(question: str, focus: QuestionFocus | str) -> bool:
    """Park-wide / filter / ticket / network / printers — RAG top-k alone is too narrow."""
    if focus in {"os_hardware", "software", "tickets", "network", "printers", "risks"}:
        return True
    low = (question or "").lower()
    if any(word in low for word in ("компьютер", "парк", " ноут", "hostname", "пк ", " пк", "пк?", "пк.")):
        return True
    if low.strip() in {"пк", "парк"} or low.startswith("пк ") or low.endswith(" пк"):
        return True
    return False


def _printer_toner_intent(question: str) -> dict[str, Any]:
    """Parse toner filters from NL: empty / low / threshold."""
    low = (question or "").lower()
    out: dict[str, Any] = {}
    # «без тонера», «закончился», «пустой» → почти 0 / пустые + низкие
    if any(
        k in low
        for k in (
            "без тонер",
            "без картридж",
            "закончил",
            "кончился",
            "пуст",
            "нет тонер",
            "out of toner",
            "empty",
        )
    ):
        out["toner_lt"] = 5
        out["include_unknown"] = False
    elif any(k in low for k in ("мало", "низк", "заканчива", "low toner", "≤15", "<=15")):
        out["toner_lt"] = 15
    else:
        m = re.search(r"(?:тонер|toner)\s*(?:<|>|≤|меньше|менее)\s*(\d+)", low)
        if m:
            out["toner_lt"] = int(m.group(1))
        elif "тонер" in low or "toner" in low or "картридж" in low:
            out["toner_lt"] = 15
    return out


def _printer_card(p: Printer, *, toner: int | None) -> str:
    toner_s = f"{toner}%" if toner is not None else "н/д"
    return (
        f"- printer_id={p.id} name={p.name or '—'} ip={p.ip_address or '—'} "
        f"model={p.snmp_model or p.glpi_model or p.driver_name or '—'} "
        f"kind={p.printer_kind or '—'} toner={toner_s} "
        f"snmp={p.snmp_status or '—'} location={p.location or '—'} "
        f"network={'yes' if p.is_network else 'no'}"
    )


def _pc_user(pc: Computer) -> str:
    assigned = getattr(pc, "assigned_user", None)
    if assigned is None:
        return "—"
    return str(getattr(assigned, "full_name", None) or getattr(assigned, "username", None) or "—")


def pick_ticket(requests: list[Any], ticket_id: str) -> Any | None:
    """One ticket by number. A miss is none, never the rest of the snapshot."""
    number = re.sub(r"\D", "", ticket_id or "")
    if not number:
        return None
    hits = [
        req
        for req in requests
        if number in {str(getattr(req, "ticket_no", None) or ""), str(getattr(req, "id", None) or "")}
    ]
    if len(hits) != 1:
        return None
    return hits[0]


async def tool_search_printers(
    db: AsyncSession,
    question: str,
    *,
    toner_lt: int | None = None,
    limit: int | None = None,
    list_all: bool = False,
    name: str | None = None,
    require_match: bool = False,
) -> tuple[str, list[RagSource]]:
    """Live printer selection with toner filters — not wiki top-k chunks."""
    data = await _load_snapshot(db)
    printers: list[Printer] = list(data.get("printers") or [])
    real = [p for p in printers if not is_noise_printer_name(p.name or "")]
    if require_match:
        needle = (name or "").strip().lower()
        if not needle:
            return "### tool:search_printers\nпринтер в снимке не найден", []
        real = [p for p in real if needle in f"{p.name or ''} {p.location or ''}".lower()]
        if not real:
            return "### tool:search_printers\nпринтер в снимке не найден", []
        list_all = False
        toner_lt = None
    if list_all:
        threshold = None
        show_n = max(1, min(int(limit or 80), 120))
    else:
        intent = _printer_toner_intent(question)
        threshold = toner_lt if toner_lt is not None else intent.get("toner_lt")
        show_n = max(1, min(int(limit or _SEARCH_PRINTER_LIMIT), _SEARCH_PRINTER_LIMIT_MAX))

    scored: list[tuple[int, Printer, int | None]] = []
    for p in real:
        supplies = _parse_printer_supplies(getattr(p, "supplies_json", None))
        toner = _toner_min_percent(supplies)
        if threshold is not None:
            if toner is None:
                continue
            if int(toner) > int(threshold):
                continue
        scored.append((int(toner) if toner is not None else 999, p, toner))

    scored.sort(key=lambda x: (x[0], (x[1].name or "").lower()))
    matched = scored
    # If strict filter wiped everything, show lowest known toners as sample.
    used_fallback = False
    if require_match:
        used_fallback = False
    elif not matched and threshold is not None:
        used_fallback = True
        all_scored: list[tuple[int, Printer, int | None]] = []
        for p in real:
            supplies = _parse_printer_supplies(getattr(p, "supplies_json", None))
            toner = _toner_min_percent(supplies)
            all_scored.append((int(toner) if toner is not None else 999, p, toner))
        all_scored.sort(key=lambda x: (x[0], (x[1].name or "").lower()))
        matched = all_scored

    show = matched[:show_n]
    lines = [
        "### tool:search_printers",
        f"Всего принтеров (без шума): {len(real)}. Под фильтр: {len(matched)}"
        + (" (фильтр смягчён — показаны с самым низким тонером)" if used_fallback else "")
        + f". Показано: {len(show)}.",
    ]
    if threshold is not None:
        lines.append(f"Фильтр: toner≤{threshold}%")
    sources: list[RagSource] = [
        RagSource(
            kind="corax_tool",
            label=f"Принтеры {len(show)}/{len(matched)}",
            source_table="printers",
            excerpt=f"total={len(real)}; matched={len(matched)}; toner_lt={threshold}",
        )
    ]
    if not show:
        if list_all:
            lines.append("Сводка цвета: color=0 mono=0 unknown=0")
        lines.append("Совпадений нет — в снимке нет принтеров с данными тонера под фильтр.")
        return _clip_tool_text("\n".join(lines)), sources

    if list_all:
        from app.wikirag_execute import printer_chroma

        counts = {"color": 0, "mono": 0, "unknown": 0}
        grouped: dict[str, list[str]] = {"color": [], "mono": [], "unknown": []}
        cards: list[str] = []
        for _rank, p, toner in matched:
            supplies = _parse_printer_supplies(getattr(p, "supplies_json", None))
            supply_names = [str(s.get("name") or "") for s in supplies]
            chroma = printer_chroma(
                name=p.name or "",
                model=p.snmp_model or p.glpi_model or p.driver_name or "",
                supplies=supply_names,
            )
            counts[chroma] = counts.get(chroma, 0) + 1
            grouped.setdefault(chroma, []).append(p.name or "")
            toner_s = f"{toner}%" if toner is not None else "н/д"
            safe = (p.name or "—").replace("|", "/")
            cards.append(f"- chroma={chroma} | name={safe} | toner={toner_s} | ip={p.ip_address or '—'}")
        lines.append(
            f"Сводка цвета: color={counts.get('color', 0)} mono={counts.get('mono', 0)} unknown={counts.get('unknown', 0)}"
        )
        for card in cards[:show_n]:
            lines.append(card)
            sources.append(
                RagSource(
                    kind="corax_tool",
                    label=card.split("| name=", 1)[-1].split(" |", 1)[0][:80],
                    source_table="printers",
                    excerpt=passage_excerpt(card),
                )
            )
        if len(cards) > show_n:
            lines.append(f"- … ещё {len(cards) - show_n}")
        publish_tool_data({"kind": "printers", "chroma": counts, "printers": grouped})
        return _clip_tool_text("\n".join(lines)), sources

    for _rank, p, toner in show:
        card = _printer_card(p, toner=toner)
        lines.append(card)
        sources.append(
            RagSource(
                kind="corax_tool",
                label=f"Принтер {p.name}",
                hostname=p.name,
                source_table="printers",
                excerpt=passage_excerpt(card),
            )
        )
    if len(matched) > len(show):
        lines.append(f"- … ещё {len(matched) - len(show)} (уточните имя / toner_lt)")
    return _clip_tool_text("\n".join(lines)), sources


def merge_pc_filters(question: str, explicit: dict[str, Any] | None = None) -> dict[str, Any]:
    """Merge NL-extracted filters with explicit tool args (explicit wins)."""
    filters = _extract_pc_filters(question)
    if not explicit:
        return filters
    out = dict(filters)
    for key in ("os", "ram_lt", "ram_gt", "ram_eq"):
        if explicit.get(key) is not None and explicit.get(key) != "":
            out[key] = explicit[key]
    terms: list[str] = list(out.get("terms") or [])
    for extra in (
        explicit.get("terms"),
        [explicit["software"]] if explicit.get("software") else None,
    ):
        if not extra:
            continue
        if isinstance(extra, str):
            extra = [extra]
        for tok in extra:
            t = str(tok).strip().lower()
            if t and t not in terms:
                terms.append(t)
    out["terms"] = terms[:8]
    return out


def _extract_pc_filters(question: str) -> dict[str, Any]:
    low = (question or "").lower()
    filters: dict[str, Any] = {"terms": []}
    if any(k in low for k in ("win11", "win 11", "windows 11", "виндовс 11")):
        filters["os"] = "11"
    elif any(k in low for k in ("win10", "win 10", "windows 10", "виндовс 10")):
        filters["os"] = "10"
    elif "windows" in low or "виндов" in low:
        filters["os"] = "windows"
    elif "linux" in low or "линукс" in low:
        filters["os"] = "linux"
    ram_m = re.search(r"(?:меньше|менее|<|≤)\s*(\d+)\s*(?:гб|gb|ram|озу)?", low)
    if ram_m:
        filters["ram_lt"] = float(ram_m.group(1))
    else:
        ram_m = re.search(r"(?:больше|более|>|≥)\s*(\d+)\s*(?:гб|gb|ram|озу)?", low)
        if ram_m:
            filters["ram_gt"] = float(ram_m.group(1))
        else:
            ram_eq = re.search(r"(\d+)\s*(?:гб|gb)\s*(?:ram|озу|памят)?", low)
            if ram_eq and int(ram_eq.group(1)) in {2, 4, 8, 16, 32, 64}:
                filters["ram_eq"] = float(ram_eq.group(1))
    stop = {
        "какие",
        "какой",
        "какая",
        "покажи",
        "список",
        "компьютер",
        "компьютеры",
        "парк",
        "сколько",
        "есть",
        "у",
        "кого",
        "на",
        "пк",
        "pc",
        "windows",
        "linux",
        "виндовс",
        "заявк",
        "тикет",
        "установлен",
        "установлено",
        "установлена",
        "анализ",
        "сравни",
        "лучше",
        "нужно",
        "можно",
        "меньше",
        "больше",
        "менее",
        "более",
        "памяти",
        "память",
        "озу",
        "гб",
        "gb",
        "ram",
    }
    for tok in re.findall(r"[a-zA-Zа-яА-Я0-9][a-zA-Zа-яА-Я0-9._+-]{2,}", low):
        if tok in stop or tok.isdigit():
            continue
        if tok in {"win10", "win11", "chrome", "firefox", "office", "1с", "1c", "dr.web", "kaspersky"}:
            filters["terms"].append(tok)
        elif len(tok) >= 4 and tok not in filters["terms"]:
            filters["terms"].append(tok)
    filters["terms"] = filters["terms"][:8]
    return filters


def _pc_matches_filters(pc: Computer, filters: dict[str, Any]) -> bool:
    os_blob = f"{pc.os_name or ''} {pc.os_version or ''}".lower()
    want_os = filters.get("os")
    if want_os == "11" and "11" not in os_blob:
        return False
    if want_os == "10" and ("10" not in os_blob or "11" in os_blob):
        return False
    if want_os == "windows" and "win" not in os_blob and "винд" not in os_blob:
        return False
    if want_os == "linux" and "linux" not in os_blob and "ubuntu" not in os_blob and "debian" not in os_blob:
        return False
    ram = pc.ram_gb
    if filters.get("ram_lt") is not None and (ram is None or float(ram) >= float(filters["ram_lt"])):
        return False
    if filters.get("ram_gt") is not None and (ram is None or float(ram) <= float(filters["ram_gt"])):
        return False
    if filters.get("ram_eq") is not None and (ram is None or abs(float(ram) - float(filters["ram_eq"])) > 0.6):
        return False
    terms: list[str] = list(filters.get("terms") or [])
    if not terms:
        return True
    sw = " ".join((s.name or "") for s in (pc.software or [])[:100]).lower()
    tags = " ".join(t.name for t in (pc.tags or [])).lower()
    blob = f"{pc.hostname or ''} {os_blob} {pc.cpu or ''} {pc.location or ''} {sw} {tags}".lower()
    return any(term in blob for term in terms)


async def tool_get_computer(db: AsyncSession, hostnames: list[str]) -> tuple[str, list[RagSource]]:
    if not hostnames:
        return "", []
    clauses = [Computer.hostname.ilike(h) for h in hostnames]
    # also exact id if numeric
    for h in hostnames:
        if h.isdigit():
            clauses.append(Computer.id == int(h))
    r = await db.execute(
        select(Computer)
        .where(or_(*clauses))
        .options(
            selectinload(Computer.tags),
            selectinload(Computer.software),
            selectinload(Computer.assigned_user),
        )
        .limit(12)
    )
    pcs = list(r.scalars().unique().all())
    if not pcs:
        return "", []
    lines: list[str] = ["### tool:get_computer"]
    sources: list[RagSource] = []
    for pc in pcs:
        card = _pc_card(pc)
        lines.append(card)
        sources.append(
            RagSource(
                kind="corax_tool",
                label=f"ПК {pc.hostname}",
                hostname=pc.hostname,
                computer_id=pc.id,
                source_table="computers",
                excerpt=passage_excerpt(card),
            )
        )
    return "\n".join(lines), sources


async def tool_search_computers(
    db: AsyncSession,
    question: str,
    *,
    filters: dict[str, Any] | None = None,
    limit: int | None = None,
) -> tuple[str, list[RagSource]]:
    """Filtered park selection with totals — not RAG's first 2 similar chunks."""
    data = await _load_snapshot(db)
    computers: list[Computer] = list(data.get("computers") or [])
    filters = merge_pc_filters(question, filters)
    matched = [pc for pc in computers if _pc_matches_filters(pc, filters)]
    # If filters were too aggressive and wiped everything, fall back to full park sample.
    used_fallback = False
    if not matched and (
        filters.get("os")
        or filters.get("terms")
        or filters.get("ram_lt")
        or filters.get("ram_gt")
        or filters.get("ram_eq")
    ):
        matched = computers
        used_fallback = True
    elif not matched:
        matched = computers

    if _is_weakest_pc_question(question):
        table = build_weakest_pcs_table(data, limit=12)
        sources = [
            RagSource(
                kind="corax_tool",
                label=f"Слабые ПК ({min(12, len(computers))} из {len(computers)})",
                source_table="computers",
                excerpt=passage_excerpt(table),
            )
        ]
        return _clip_tool_text(f"### tool:search_computers\n{table}"), sources

    show_n = max(1, min(int(limit or _SEARCH_PC_LIMIT), _SEARCH_PC_LIMIT_MAX))
    # Large match sets: prefer aggregates + compact rows over fat software dumps.
    large = len(matched) > show_n
    show = matched[:show_n]
    lines = [
        "### tool:search_computers",
        f"Всего в парке: {len(computers)}. Под фильтр попало: {len(matched)}"
        + (" (фильтр смягчён — показана выборка парка)" if used_fallback else "")
        + f". Показано: {len(show)}.",
    ]
    filt_bits = []
    if filters.get("os"):
        filt_bits.append(f"os={filters['os']}")
    if filters.get("ram_lt") is not None:
        filt_bits.append(f"ram<{filters['ram_lt']}")
    if filters.get("ram_gt") is not None:
        filt_bits.append(f"ram>{filters['ram_gt']}")
    if filters.get("ram_eq") is not None:
        filt_bits.append(f"ram≈{filters['ram_eq']}")
    if filters.get("terms"):
        filt_bits.append("terms=" + ",".join(filters["terms"]))
    if filt_bits:
        lines.append("Фильтр: " + "; ".join(filt_bits))
    if large:
        term0 = (filters.get("terms") or [None])[0]
        lines.extend(_pc_aggregates(matched, term=term0 if isinstance(term0, str) else None))
    sources: list[RagSource] = [
        RagSource(
            kind="corax_tool",
            label=f"Выборка ПК {len(show)}/{len(matched)}",
            source_table="computers",
            excerpt=f"park={len(computers)}; matched={len(matched)}",
        )
    ]
    for pc in show:
        card = _pc_card(pc, software_n=3 if large else 8, compact=large)
        lines.append(card)
        sources.append(
            RagSource(
                kind="corax_tool",
                label=f"ПК {pc.hostname}",
                hostname=pc.hostname,
                computer_id=pc.id,
                source_table="computers",
                excerpt=passage_excerpt(card),
            )
        )
    if len(matched) > len(show):
        lines.append(
            f"- … ещё {len(matched) - len(show)} "
            "(уточните фильтр: os / ram_lt / software — не просите весь парк)"
        )
    return _clip_tool_text("\n".join(lines)), sources


async def tool_search_tickets(db: AsyncSession, question: str) -> tuple[str, list[RagSource]]:
    """Focused ticket selection with status/text filters and totals."""
    data = await _load_snapshot(db)
    reqs: list[Any] = list(data.get("requests") or [])
    pc_by_id = data.get("pc_by_id") or {}
    low = (question or "").lower()

    status_want: set[str] = set()
    if any(k in low for k in ("открыт", "open", "активн", "в работе", "in_progress", "принят")):
        status_want.update({"open", "in_progress"})
    if any(k in low for k in ("закрыт", "выполнен", "done", "closed", "решён", "решен")):
        status_want.update({"done", "cancelled"})
    if "отмен" in low:
        status_want.add("cancelled")

    terms = [
        tok
        for tok in re.findall(r"[a-zA-Zа-яА-Я0-9][a-zA-Zа-яА-Я0-9._+-]{2,}", low)
        if tok
        not in {
            "заявк",
            "заявка",
            "заявки",
            "тикет",
            "список",
            "покажи",
            "анализ",
            "какие",
            "открытые",
            "закрытые",
            "все",
        }
        and len(tok) >= 3
    ][:8]

    matched: list[Any] = []
    for req in reqs:
        status = str(getattr(req, "status", None) or "").lower()
        if status_want and status not in status_want:
            continue
        title = str(getattr(req, "title", None) or "")
        desc = str(getattr(req, "description", None) or "")
        cid = getattr(req, "computer_id", None)
        host = ""
        if cid is not None and cid in pc_by_id:
            host = str(getattr(pc_by_id[cid], "hostname", None) or "")
        blob = f"{title} {desc} {host} {getattr(req, 'requester_name', '') or ''}".lower()
        if terms and not any(t in blob for t in terms):
            continue
        matched.append(req)

    filter_miss = False
    if not matched and (status_want or terms):
        filter_miss = True

    # Prefer active tickets first for analysis.
    def _rank(req: Any) -> tuple[int, int]:
        st = str(getattr(req, "status", None) or "")
        prio = {"high": 0, "normal": 1, "low": 2}.get(str(getattr(req, "priority", None) or "normal"), 1)
        order = 0 if st in {"open", "in_progress"} else 1
        return (order, prio)

    matched.sort(key=_rank)
    show = matched[:_SEARCH_TICKET_LIMIT]
    if filter_miss:
        lines = [
            "### tool:search_tickets",
            f"Всего заявок в снимке: {len(reqs)}. Под фильтр: 0. Фильтр пуст. Чужие номера не показаны.",
        ]
        return _clip_tool_text("\n".join(lines)), [
            RagSource(
                kind="corax_tool",
                label="Заявки 0",
                source_table="tickets",
                excerpt="фильтр пуст",
            )
        ]
    else:
        lines = [
            "### tool:search_tickets",
            f"Всего заявок в снимке: {len(reqs)}. Под фильтр: {len(matched)}. Показано: {len(show)}.",
        ]
    if status_want:
        lines.append("Статусы: " + ", ".join(sorted(status_want)))
    if terms:
        lines.append("Термины: " + ", ".join(terms))
    sources: list[RagSource] = [
        RagSource(
            kind="corax_tool",
            label=f"Заявки {len(show)}/{len(matched)}",
            source_table="tickets",
            excerpt=f"total={len(reqs)}; matched={len(matched)}",
        )
    ]
    for req in show:
        title = getattr(req, "title", None) or ""
        status = getattr(req, "status", None) or ""
        prio = getattr(req, "priority", None) or ""
        cid = getattr(req, "computer_id", None)
        host = ""
        if cid is not None and cid in pc_by_id:
            host = getattr(pc_by_id[cid], "hostname", None) or ""
        tid = getattr(req, "ticket_no", None) or getattr(req, "id", None) or "?"
        line = f"- #{tid} [{status}/{prio}] {title}" + (f" · {host}" if host else "")
        lines.append(line)
        sources.append(
            RagSource(
                kind="corax_tool",
                label=f"Заявка #{tid}",
                hostname=host or None,
                computer_id=int(cid) if cid is not None else None,
                source_table="tickets",
                excerpt=passage_excerpt(line),
            )
        )
    if len(matched) > len(show):
        lines.append(f"- … ещё {len(matched) - len(show)}")
    return _clip_tool_text("\n".join(lines)), sources


def _due_text(value: Any) -> str:
    if value is None:
        return ""
    if hasattr(value, "date"):
        try:
            return value.date().isoformat()
        except Exception:
            return ""
    text = str(value).strip()
    return text[:10]


async def _assignee_names(db: AsyncSession, request_id: int) -> list[str]:
    try:
        result = await db.execute(
            select(User.full_name, User.username)
            .join(service_request_assignees, User.id == service_request_assignees.c.user_id)
            .where(service_request_assignees.c.request_id == request_id)
        )
    except Exception:
        return []
    names: list[str] = []
    for full_name, username in result.all():
        label = str(full_name or username or "").strip()
        if label:
            names.append(label)
    return names


async def tool_get_ticket(db: AsyncSession, ticket_id: str) -> tuple[str, list[RagSource]]:
    """Zero or one ticket. A miss does not fall back to the rest of the snapshot."""
    data = await _load_snapshot(db)
    req = pick_ticket(list(data.get("requests") or []), ticket_id)
    if req is None:
        return "### tool:get_ticket\n(пусто)", []
    number = getattr(req, "ticket_no", None) or getattr(req, "id", None) or ""
    names = await _assignee_names(db, int(getattr(req, "id", 0) or 0))
    due = _due_text(getattr(req, "planned_close_at", None))
    title = str(getattr(req, "title", None) or "")
    status = str(getattr(req, "status", None) or "")
    priority = str(getattr(req, "priority", None) or "")
    line = f"- #{number} status={status} priority={priority} title={title}"
    lines = [
        "### tool:get_ticket",
        line,
        f"- assignees={', '.join(names)}",
        f"- due_at={due}",
    ]
    source = RagSource(
        kind="corax_tool",
        label=f"Заявка #{number}",
        source_table="tickets",
        excerpt=passage_excerpt(line),
    )
    return "\n".join(lines), [source]


def stage_ticket_note(request: Any, body: str) -> ServiceRequestNote:
    """A note on an existing ticket. Does not create a ticket and does not touch status."""
    return ServiceRequestNote(request_id=int(request.id), body=(body or "").strip()[:4000])


async def tool_append_ticket_note(
    db: AsyncSession,
    ticket_id: str,
    body: str,
    *,
    allow_writes: bool,
) -> tuple[str, list[RagSource]]:
    if not allow_writes:
        return "### tool:append_ticket_note\nЗапись выключена. Статус не менялся. Заявка не создавалась.", []
    data = await _load_snapshot(db)
    req = pick_ticket(list(data.get("requests") or []), ticket_id)
    if req is None or getattr(req, "id", None) is None:
        return "### tool:append_ticket_note\nЗаявки в снимке нет. Новую не создаю. Статус не меняю.", []
    note = stage_ticket_note(req, body)
    if not note.body:
        return "### tool:append_ticket_note\nПустую заметку не пишу. Статус не меняю.", []
    db.add(note)
    return "### tool:append_ticket_note\nЗаметка добавлена. Статус прежний. Заявка не закрыта.", []


def _guess_ips(question: str) -> list[str]:
    return list(dict.fromkeys(_IPV4_RE.findall(question or "")))


def _net_card(dev: NetworkDevice) -> str:
    role = infer_network_role(
        hostname=dev.hostname,
        sys_name=dev.sys_name,
        device_type=dev.device_type,
        source=dev.source,
        extras_json=getattr(dev, "extras_json", None),
    )
    return (
        f"- network_id={dev.id} hostname={dev.hostname or '—'} sysName={dev.sys_name or '—'} "
        f"ip={dev.ip_address or '—'} type={dev.device_type or '—'} role={role} "
        f"vendor={dev.vendor or '—'} snmp={dev.snmp_status or '—'} location={dev.location or '—'}"
    )


async def tool_get_network_device(db: AsyncSession, needles: list[str]) -> tuple[str, list[RagSource]]:
    tokens = [n.strip() for n in needles if n and n.strip()]
    if not tokens:
        return "", []
    clauses = []
    for tok in tokens[:12]:
        clauses.append(NetworkDevice.ip_address == tok)
        clauses.append(NetworkDevice.hostname.ilike(tok))
        clauses.append(NetworkDevice.sys_name.ilike(tok))
        if tok.isdigit():
            clauses.append(NetworkDevice.id == int(tok))
        elif "%" not in tok:
            clauses.append(NetworkDevice.hostname.ilike(f"%{tok}%"))
            clauses.append(NetworkDevice.sys_name.ilike(f"%{tok}%"))
    r = await db.execute(select(NetworkDevice).where(or_(*clauses)).limit(16))
    rows = list(r.scalars().all())
    if not rows:
        return "", []
    lines: list[str] = ["### tool:get_network_device"]
    sources: list[RagSource] = []
    for dev in rows:
        card = _net_card(dev)
        lines.append(card)
        sources.append(
            RagSource(
                kind="corax_tool",
                label=f"Сеть {dev.hostname or dev.ip_address or dev.id}",
                hostname=dev.hostname,
                source_table="network",
                excerpt=passage_excerpt(card),
            )
        )
    return "\n".join(lines), sources


def _software_query_terms(question: str) -> list[str]:
    stop = {
        "какие",
        "какой",
        "какая",
        "установлен",
        "установлено",
        "установлена",
        "программа",
        "программы",
        "софт",
        "по",
        "на",
        "пк",
        "компьютер",
        "компьютерах",
        "где",
        "кто",
        "сколько",
        "список",
        "найди",
        "покажи",
        "версия",
        "версии",
        "каталог",
        "парк",
        "corax",
        "the",
        "and",
        "with",
        "from",
        "software",
        "installed",
    }
    terms: list[str] = []
    for tok in re.findall(r"[A-Za-zА-Яа-яЁё0-9][A-Za-zА-Яа-яЁё0-9._+-]{1,40}", question or ""):
        low = tok.lower()
        if low in stop or len(low) < 2:
            continue
        if low.isdigit() and len(low) < 3:
            continue
        terms.append(tok)
    # Prefer longer / more specific tokens first.
    terms.sort(key=lambda t: (-len(t), t.lower()))
    return terms[:6]


async def tool_search_software_catalog(
    db: AsyncSession,
    question: str,
    *,
    name: str | None = None,
    limit: int | None = None,
) -> tuple[str, list[RagSource]]:
    """Aggregate installed software across the fleet (name → PC count)."""
    from sqlalchemy import func

    show_n = max(1, min(int(limit or 25), 60))
    needle = (name or "").strip()
    if not needle:
        terms = _software_query_terms(question)
        needle = terms[0] if terms else ""

    cnt = func.count(func.distinct(InstalledSoftware.computer_id)).label("pc_cnt")
    stmt = (
        select(InstalledSoftware.name, cnt)
        .join(Computer, Computer.id == InstalledSoftware.computer_id)
        .group_by(InstalledSoftware.name)
        .order_by(cnt.desc(), InstalledSoftware.name.asc())
        .limit(show_n)
    )
    if needle:
        stmt = stmt.where(InstalledSoftware.name.ilike(f"%{needle}%"))
    rows = (await db.execute(stmt)).all()
    lines = [
        "### tool:search_software_catalog",
        f"Запрос ПО: {needle or '(топ по парку)'}. Показано: {len(rows)}.",
    ]
    sources: list[RagSource] = [
        RagSource(
            kind="corax_tool",
            label=f"Каталог ПО ({len(rows)})",
            source_table="installed_software",
            excerpt=f"q={needle or '*'}; n={len(rows)}",
        )
    ]
    if not rows:
        lines.append("Совпадений нет.")
        return _clip_tool_text("\n".join(lines)), sources
    for soft_name, pc_cnt in rows:
        lines.append(f"- {soft_name}: {int(pc_cnt)} ПК")
    # If a specific title dominates, also list a few hostnames.
    top_name = str(rows[0][0] or "").strip()
    if top_name and needle and needle.lower() in top_name.lower():
        hosts = (
            await db.execute(
                select(Computer.hostname)
                .join(InstalledSoftware, InstalledSoftware.computer_id == Computer.id)
                .where(InstalledSoftware.name == top_name)
                .order_by(Computer.hostname.asc())
                .limit(12)
            )
        ).scalars().all()
        if hosts:
            lines.append(f"Hostname с «{top_name}»: " + ", ".join(h for h in hosts if h))
    return _clip_tool_text("\n".join(lines)), sources


async def tool_get_risk_overview(
    db: AsyncSession,
    question: str,
    *,
    limit: int | None = None,
) -> tuple[str, list[RagSource]]:
    """Live Risk Center overview — health score, categories, top findings."""
    from app.wikirag_corax import _load_risk_overview

    overview = await _load_risk_overview(db)
    show_n = max(3, min(int(limit or 12), 25))
    sources = [
        RagSource(
            kind="corax_tool",
            label="Центр рисков",
            source_table="risks",
            excerpt=(question or "")[:160],
        )
    ]
    if overview is None:
        return "### tool:get_risk_overview\nСнимок рисков недоступен.", sources

    lines = [
        "### tool:get_risk_overview",
        (
            f"Fleet health={overview.fleet_health_score}/100; "
            f"avg risk={overview.average_risk_score:.1f}; "
            f"ПК={overview.computers_total} "
            f"(critical={overview.computers_critical}, high={overview.computers_high}, "
            f"medium={overview.computers_medium}, healthy={overview.computers_healthy})"
        ),
        (
            f"Антивирус: protected={overview.antivirus_protected}, "
            f"attention={overview.antivirus_attention}, unknown={overview.antivirus_unknown}"
        ),
        (
            f"Findings open={overview.findings_open}, "
            f"acked={overview.findings_acknowledged}, ignored={overview.findings_ignored}"
        ),
    ]
    if overview.categories:
        lines.append("Категории:")
        for cat in overview.categories[:8]:
            lines.append(
                f"- {cat.label}: findings={cat.finding_count}, "
                f"ПК={cat.affected_computers}, points={cat.risk_points}"
            )
    top_pcs = sorted(overview.computers or [], key=lambda c: (-int(c.risk_score), c.hostname or ""))[:show_n]
    if top_pcs:
        lines.append(f"Топ ПК по риску (до {show_n}):")
        for pc in top_pcs:
            title = ""
            if pc.top_findings:
                title = f" · {pc.top_findings[0].title}"
            lines.append(
                f"- {pc.hostname}: score={pc.risk_score} ({pc.level}), "
                f"findings={pc.finding_count}, AV={pc.antivirus_status}{title}"
            )
    open_findings = [f for f in (overview.findings or []) if f.status == "open"][:show_n]
    if open_findings:
        lines.append("Открытые findings:")
        for f in open_findings:
            lines.append(f"- [{f.severity}] {f.hostname}: {f.title} (score={f.score})")
    return _clip_tool_text("\n".join(lines)), sources


def _park_overview_text(data: dict[str, Any]) -> tuple[str, list[RagSource]]:
    computers = list(data.get("computers") or [])
    printers = [p for p in list(data.get("printers") or []) if not is_noise_printer_name(getattr(p, "name", "") or "")]
    devices = list(data.get("network_devices") or [])
    requests = list(data.get("requests") or [])
    tags = list(data.get("tags") or [])
    monitors = list(data.get("monitors") or [])
    notes = list(data.get("notes") or [])
    lines = [
        "### tool:query_corax focus=park",
        "Снимок всего парка CORAX (считаю заново, без узкого фильтра):",
        f"- ПК: {len(computers)}",
        f"- Принтеры: {len(printers)}",
        f"- Сетевые устройства: {len(devices)}",
        f"- Мониторы: {len(monitors)}",
        f"- Открытые заявки в снимке: {len(requests)}",
        f"- Теги: {len(tags)}",
        f"- Заметки: {len(notes)}",
    ]
    sources = [
        RagSource(
            kind="corax_live",
            label=f"Парк CORAX ({len(computers)} ПК, {len(printers)} принтеров)",
            source_table="snapshot",
            excerpt=f"pcs={len(computers)}; printers={len(printers)}; tickets={len(requests)}",
        )
    ]
    return _clip_tool_text("\n".join(lines)), sources


async def tool_query_corax(
    db: AsyncSession,
    question: str,
    *,
    scope: str | None = None,
) -> tuple[str, list[RagSource]]:
    data = await _load_snapshot(db)
    if (scope or "").strip() == "park":
        return _park_overview_text(data)
    focus = classify_wikirag_question(question)
    computers: list[Computer] = data["computers"]
    sources: list[RagSource] = [
        RagSource(
            kind="corax_live",
            label=f"Живой снимок CORAX ({len(computers)} ПК)",
            source_table="snapshot",
            excerpt=f"focus={focus}; pcs={len(computers)}",
        )
    ]
    parts: list[str] = [f"### tool:query_corax focus={focus}"]

    if focus == "software":
        # Факты для модели, не готовый ответ пользователю.
        terms_blob = question.lower()
        hits: list[str] = []
        for pc in computers:
            names = " ".join((s.name or "") for s in (pc.software or [])[:80])
            if any(tok in names.lower() for tok in terms_blob.split() if len(tok) >= 3):
                hits.append(f"{pc.hostname}: {names[:180]}")
            if len(hits) >= 25:
                break
        if hits:
            parts.append("Совпадения ПО (фрагменты):\n" + "\n".join(f"- {h}" for h in hits))
        else:
            parts.append(
                f"В снимке {len(computers)} ПК с ПО. Ниже — первые hostname для ориентира: "
                + ", ".join(pc.hostname for pc in computers[:20] if pc.hostname)
            )
        return "\n".join(parts), sources

    if focus == "os_hardware":
        if _is_weakest_pc_question(question):
            parts.append(build_weakest_pcs_table(data, limit=12))
            return "\n".join(parts), sources
        hint = build_inventory_analysis_hint(data, question)
        if hint:
            parts.append(hint)
        hist: dict[str, int] = {}
        for pc in computers:
            key = (pc.os_name or "неизвестно").strip() or "неизвестно"
            hist[key] = hist.get(key, 0) + 1
        top = sorted(hist.items(), key=lambda x: -x[1])[:8]
        parts.append("ОС в парке: " + ", ".join(f"{k}={v}" for k, v in top))
        parts.append(f"Всего ПК: {len(computers)} — детальная выборка в tool:search_computers.")
        return "\n".join(parts), sources

    if focus == "tickets":
        reqs = data.get("requests") or []
        by_status: dict[str, int] = {}
        for req in reqs:
            st = str(getattr(req, "status", None) or "unknown")
            by_status[st] = by_status.get(st, 0) + 1
        parts.append(f"Заявок в снимке: {len(reqs)}")
        if by_status:
            parts.append("По статусам: " + ", ".join(f"{k}={v}" for k, v in sorted(by_status.items())))
        parts.append("Детальная выборка — в tool:search_tickets.")
        return "\n".join(parts), sources

    if focus == "network":
        devices: list[NetworkDevice] = data.get("network_devices") or []
        sources[0].excerpt = f"focus=network; devices={len(devices)}"
        sources[0].label = f"Живой снимок сети ({len(devices)} устройств)"
        sources[0].source_table = "network"
        parts.append(f"Сетевых устройств в снимке: {len(devices)}")
        ips = set(_guess_ips(question))
        qlow = question.lower()
        pinned: list[NetworkDevice] = []
        rest: list[NetworkDevice] = []
        for dev in devices:
            ip = str(dev.ip_address or "")
            blob = f"{dev.hostname or ''} {dev.sys_name or ''} {ip} {dev.device_type or ''}".lower()
            if ip in ips or (qlow and any(tok in blob for tok in qlow.split() if len(tok) >= 3)):
                pinned.append(dev)
            else:
                rest.append(dev)
        show = (pinned + rest)[:80]
        parts.append("Каталог IP · имя · тип · SNMP:")
        for dev in show:
            parts.append(_net_card(dev))
        if len(devices) > 80:
            parts.append(f"- … ещё {len(devices) - 80}")
        return "\n".join(parts), sources

    if focus == "printers":
        printers: list[Printer] = list(data.get("printers") or [])
        real = [p for p in printers if not is_noise_printer_name(p.name or "")]
        sources[0].excerpt = f"focus=printers; printers={len(real)}"
        sources[0].label = f"Живой снимок принтеров ({len(real)})"
        sources[0].source_table = "printers"
        low = 0
        unknown = 0
        for p in real:
            toner = _toner_min_percent(_parse_printer_supplies(getattr(p, "supplies_json", None)))
            if toner is None:
                unknown += 1
            elif toner <= 15:
                low += 1
        parts.append(f"Принтеров в снимке: {len(real)} (тонер≤15%: {low}, без данных SNMP: {unknown})")
        parts.append("Детальная выборка — в tool:search_printers.")
        return "\n".join(parts), sources

    if focus == "risks":
        parts.append(
            f"Парк: {len(computers)} ПК. Детальный обзор рисков — в tool:get_risk_overview "
            "(health, категории, findings)."
        )
        return "\n".join(parts), sources

    # general: short park stats
    parts.append(
        f"Парк: {len(computers)} ПК, тегов={len(data.get('tags') or [])}, "
        f"заявок={len(data.get('requests') or [])}, принтеров={len(data.get('printers') or [])}."
    )
    return "\n".join(parts), sources


async def run_wikirag_tools(
    db: AsyncSession,
    question: str,
    *,
    wiki_documents: list[WikiRagDocument],
    include_corax: bool = True,
) -> ToolPack:
    pack = ToolPack(context="")
    blocks: list[str] = []
    q = (question or "").strip()
    if not q:
        return pack

    focus = classify_wikirag_question(q)
    # Для «топ слабых / железо» сначала живой рейтинг CORAX — wiki CSV только как дополнение.
    if include_corax and focus in {"os_hardware", "network", "tickets", "software", "printers", "risks"}:
        corax_block, corax_sources = await tool_query_corax(db, q)
        if corax_block:
            pack.tools_used.append("query_corax")
            blocks.append(corax_block)
            pack.sources.extend(corax_sources)

    if include_corax and focus == "software":
        soft_block, soft_sources = await tool_search_software_catalog(db, q)
        if soft_block:
            pack.tools_used.append("search_software_catalog")
            blocks.append(soft_block)
            pack.sources.extend(soft_sources)

    if include_corax and focus == "risks":
        risk_block, risk_sources = await tool_get_risk_overview(db, q)
        if risk_block:
            pack.tools_used.append("get_risk_overview")
            blocks.append(risk_block)
            pack.sources.extend(risk_sources)

    # Focused live selections: keep the model's attention on a filtered subset.
    if include_corax and focus in {"os_hardware", "software", "general"} and needs_live_inventory_tools(q, focus):
        search_block, search_sources = await tool_search_computers(db, q)
        if search_block:
            pack.tools_used.append("search_computers")
            blocks.append(search_block)
            pack.sources.extend(search_sources)

    if include_corax and focus == "tickets":
        ticket_block, ticket_sources = await tool_search_tickets(db, q)
        if ticket_block:
            pack.tools_used.append("search_tickets")
            blocks.append(ticket_block)
            pack.sources.extend(ticket_sources)

    if include_corax and focus == "printers":
        printer_block, printer_sources = await tool_search_printers(db, q)
        if printer_block:
            pack.tools_used.append("search_printers")
            blocks.append(printer_block)
            pack.sources.extend(printer_sources)

    # Wiki chunks по индексу (эмбеддинги / hybrid) — не целые файлы.
    about_library = library_question(q)
    skip_wiki = (
        not about_library
        and include_corax
        and focus in {"os_hardware", "tickets", "printers"}
        and (_is_weakest_pc_question(q) or needs_live_inventory_tools(q, focus))
    )
    if about_library:
        catalog = await library_catalog(db)
        survey_block, survey_sources = tool_survey_wiki(catalog or wiki_documents, query=q)
        if survey_block:
            pack.tools_used.append("survey_wiki")
            blocks.append(survey_block)
            pack.sources.extend(survey_sources)
    if not skip_wiki:
        wiki_block, wiki_sources = await tool_search_wiki(db, q, wiki_documents)
        if wiki_block:
            pack.tools_used.append("search_wiki")
            blocks.append(wiki_block)
            pack.sources.extend(wiki_sources)

    if include_corax:
        data = await _load_snapshot(db)
        computers: list[Computer] = data["computers"]
        devices: list[NetworkDevice] = data.get("network_devices") or []
        known = {str(pc.hostname) for pc in computers if pc.hostname}
        known.update(str(d.hostname) for d in devices if d.hostname)
        known.update(str(d.sys_name) for d in devices if d.sys_name)
        hosts = _guess_hostnames(q, known)
        ips = _guess_ips(q)

        if hosts:
            card_block, card_sources = await tool_get_computer(db, hosts)
            if card_block:
                pack.tools_used.append("get_computer")
                blocks.append(card_block)
                pack.sources.extend(card_sources)

        net_needles = list(dict.fromkeys([*ips, *hosts]))
        if net_needles:
            net_block, net_sources = await tool_get_network_device(db, net_needles)
            if net_block:
                pack.tools_used.append("get_network_device")
                blocks.append(net_block)
                pack.sources.extend(net_sources)

        if "query_corax" not in pack.tools_used:
            corax_block, corax_sources = await tool_query_corax(db, q)
            if corax_block:
                pack.tools_used.append("query_corax")
                blocks.append(corax_block)
                pack.sources.extend(corax_sources)

        pack.stats["computers"] = len(computers)
        pack.stats["network_devices"] = len(devices)
        pack.stats["snapshot_at"] = datetime.now(timezone.utc).isoformat()

    pack.stats["tools"] = list(pack.tools_used)
    pack.stats["sources"] = len(pack.sources)
    kept: list[str] = []
    used = 0
    for block in blocks:
        candidate = len(block) + (2 if kept else 0)
        if used + candidate <= _TOOL_CONTEXT_MAX_CHARS:
            kept.append(block)
            used += candidate
            continue
        # Keep a bounded final fragment instead of slicing through an earlier
        # CSV/wiki chunk that may contain the answer.
        remaining = _TOOL_CONTEXT_MAX_CHARS - used - (2 if kept else 0)
        if remaining >= 240:
            kept.append(block[: remaining - 20].rstrip() + "\n… [обрезано]")
        break
    ctx = "\n\n".join(kept).strip()
    pack.context = ctx
    pack.stats["context_chars"] = len(ctx)
    return pack


async def tool_search_warehouse(
    db: AsyncSession,
    question: str,
    *,
    quarter_start: str = "",
    quarter_end: str = "",
    horizon_months: int = 2,
) -> tuple[str, list[RagSource]]:
    """Stock on hand and write-offs inside a calendar window. db is the main session (unused)."""
    del db, question
    from datetime import date as date_cls
    from datetime import datetime, time, timezone

    from sqlalchemy import select

    from app.database import WarehouseSessionLocal
    from app.warehouse_models import StockItem, StockMovement
    from app.wikirag_execute import classify_chroma, order_qty

    def _parse_day(raw: str) -> date_cls | None:
        try:
            return date_cls.fromisoformat((raw or "")[:10])
        except ValueError:
            return None

    start = _parse_day(quarter_start)
    end = _parse_day(quarter_end)
    months = max(1, int(horizon_months or 2))
    sources = [
        RagSource(
            kind="corax_tool",
            label="Склад",
            source_table="stock_items",
            excerpt=f"{quarter_start}…{quarter_end}",
        )
    ]
    lines = [
        "### tool:search_warehouse",
        f"Окно расхода: {quarter_start or '—'} … {quarter_end or '—'} · горизонт {months} мес.",
    ]
    try:
        async with WarehouseSessionLocal() as wdb:
            items = list((await wdb.execute(select(StockItem).order_by(StockItem.name))).scalars().all())
            moves = list((await wdb.execute(select(StockMovement))).scalars().all())
    except Exception as exc:
        lines.append(f"Склад недоступен: {exc}")
        lines.append("Сводка склада: color_used=0 color_stock=0 mono_used=0 mono_stock=0 other_used=0 other_stock=0")
        return _clip_tool_text("\n".join(lines)), sources

    start_dt = datetime.combine(start, time.min, tzinfo=timezone.utc) if start else None
    end_dt = datetime.combine(end, time.max, tzinfo=timezone.utc) if end else None
    used_by_item: dict[int, int] = {}
    for move in moves:
        if (move.movement_kind or "") != "write_off":
            continue
        created = getattr(move, "created_at", None)
        if start_dt and created is not None:
            stamp = created
            if getattr(stamp, "tzinfo", None) is None:
                stamp = stamp.replace(tzinfo=timezone.utc)
            if stamp < start_dt or (end_dt and stamp > end_dt):
                continue
        elif start_dt and created is None:
            continue
        used_by_item[int(move.item_id)] = used_by_item.get(int(move.item_id), 0) + max(0, int(move.quantity or 0))

    buckets = {
        "color": {"used": 0, "stock": 0},
        "mono": {"used": 0, "stock": 0},
        "other": {"used": 0, "stock": 0},
    }
    rows: list[str] = []
    for item in items:
        chroma = classify_chroma(
            " ".join(
                [
                    item.name or "",
                    item.preset_key or "",
                    item.notes or "",
                    item.manufacturer or "",
                ]
            )
        )
        bucket = chroma if chroma in buckets else "other"
        used = used_by_item.get(int(item.id), 0)
        stock = max(0, int(item.quantity_available or 0))
        buckets[bucket]["used"] += used
        buckets[bucket]["stock"] += stock
        if bucket == "other" or not (used or stock):
            continue
        safe = (item.name or "—").replace("|", "/")
        rows.append(f"- chroma={bucket} | name={safe} | used={used} | stock={stock}")

    c = buckets["color"]
    m = buckets["mono"]
    o = buckets["other"]
    lines.append(f"Позиций на складе: {len(items)}. Строк со списанием или остатком: {len(rows)}.")
    lines.append(
        "Сводка склада: "
        f"color_used={c['used']} color_stock={c['stock']} "
        f"mono_used={m['used']} mono_stock={m['stock']} "
        f"other_used={o['used']} other_stock={o['stock']}"
    )
    lines.append(
        "К заказу (правило агента, не модель): "
        f"color={order_qty(c['used'], c['stock'], months)} "
        f"mono={order_qty(m['used'], m['stock'], months)}"
    )
    publish_tool_data(
        {
            "kind": "warehouse",
            "color_used": c["used"],
            "color_stock": c["stock"],
            "mono_used": m["used"],
            "mono_stock": m["stock"],
        }
    )
    lines.extend(rows[:40])
    if len(rows) > 40:
        lines.append(f"- … ещё {len(rows) - 40}")
    return _clip_tool_text("\n".join(lines)), sources
