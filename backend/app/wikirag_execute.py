"""Deterministic WikiRAG agent mode.

The server owns the plan, the tool order, and the numbers. A weak local model
is not asked to invent a consumables forecast: December–January demand is
scaled from last quarter's warehouse write-offs, split by color vs mono.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import math
import re
from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import date, datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AgentRun, WikiRagDocument
from app.wikirag_goal import _obs_summary

ProgressCb = Callable[[dict[str, Any]], Awaitable[None] | None]

_COLOR_RE = re.compile(
    r"cyan|magenta|yellow|цветн|color|cmyk|голуб|пурпурн|жёлт|желт",
    re.IGNORECASE,
)
_MONO_RE = re.compile(
    r"ч\s*/?\s*б|черно|чёрно|монохром|mono(?:chrome)?|black(?:\s*[&/]\s*white)?",
    re.IGNORECASE,
)
_COLOR_SUM_RE = re.compile(r"Сводка цвета:\s*color=(\d+)\s+mono=(\d+)\s+unknown=(\d+)")
_WH_SUM_RE = re.compile(
    r"Сводка склада:\s*color_used=(\d+)\s+color_stock=(\d+)\s+"
    r"mono_used=(\d+)\s+mono_stock=(\d+)\s+other_used=(\d+)\s+other_stock=(\d+)"
)
_ITEM_RE = re.compile(
    r"^- chroma=(color|mono|other) \| name=(.*?) \| used=(\d+) \| stock=(\d+)\s*$",
    re.MULTILINE,
)
_PRINTER_RE = re.compile(
    r"^- chroma=(color|mono|unknown) \| name=(.*?) \| toner=([^|]+?) \| ip=",
    re.MULTILINE,
)
_QUARTER_LABELS = {
    1: ("I", "январь–март"),
    4: ("II", "апрель–июнь"),
    7: ("III", "июль–сентябрь"),
    10: ("IV", "октябрь–декабрь"),
}
_QUARTER_END_DAY = {3: 31, 6: 30, 9: 30, 12: 31}


def output_preference(question: str) -> str:
    """What to hand back. The request itself stays open."""
    low = (question or "").lower()
    wants_file = any(k in low for k in ("файл", "excel", "csv", "xlsx", "скач"))
    wants_summary = "сводк" in low
    if wants_file and not wants_summary:
        return "file"
    if wants_summary and not wants_file:
        return "summary"
    return "both"


def is_consumables_request(question: str) -> bool:
    """A stock order. A printer fault is not an order just because the word «заявка» is nearby."""
    low = (question or "").lower()
    stock = any(k in low for k in ("расходн", "картридж", "тонер", "чернил", "квартал", "цветн", "черно"))
    job = any(k in low for k in ("заявк", "заказ", "расчёт", "расчет", "расход"))
    return stock and job


def classify_chroma(text: str) -> str:
    blob = text or ""
    color = _COLOR_RE.search(blob) is not None
    mono = _MONO_RE.search(blob) is not None
    if color and not mono:
        return "color"
    if mono and not color:
        return "mono"
    if color and mono:
        return "other"
    return "unknown"


def printer_chroma(*, name: str, model: str, supplies: list[str]) -> str:
    """Color wins when a color channel is present, even next to a black cartridge."""
    supply_blob = " ".join(supplies or [])
    if _COLOR_RE.search(supply_blob):
        return "color"
    named = classify_chroma(f"{name} {model}")
    if named == "color":
        return "color"
    if named == "mono" or _MONO_RE.search(supply_blob):
        return "mono"
    if supplies and re.search(r"black|черн|чёрн", supply_blob, re.I):
        return "mono"
    return "unknown"


def previous_quarter(ref: date) -> tuple[date, date, str]:
    """Calendar quarter immediately before the quarter that contains ref."""
    q_index = (ref.month - 1) // 3
    if q_index == 0:
        year = ref.year - 1
        start_month = 10
    else:
        year = ref.year
        start_month = (q_index - 1) * 3 + 1
    end_month = start_month + 2
    start = date(year, start_month, 1)
    end = date(year, end_month, _QUARTER_END_DAY[end_month])
    roman, span = _QUARTER_LABELS[start_month]
    return start, end, f"{roman} квартал {year} ({span})"


def horizon_for(question: str, today: date) -> tuple[str, int, date]:
    """Return (label, months, anchor date used to pick the previous quarter)."""
    low = (question or "").lower()
    dec_jan = ("декабр" in low or "december" in low) and ("январ" in low or "january" in low)
    if dec_jan and today.month == 1:
        return f"декабрь {today.year - 1} — январь {today.year}", 2, date(today.year - 1, 12, 1)
    if dec_jan:
        return f"декабрь {today.year} — январь {today.year + 1}", 2, date(today.year, 12, 1)
    return "ближайшие 2 месяца", 2, today


def scale_need(used_quarter: int, horizon_months: int = 2) -> int:
    used = max(0, int(used_quarter))
    months = max(1, int(horizon_months))
    if used <= 0:
        return 0
    return int(math.ceil(used * months / 3))


def order_qty(used_quarter: int, stock: int, horizon_months: int = 2) -> int:
    return max(0, scale_need(used_quarter, horizon_months) - max(0, int(stock)))


def format_tool_catalog() -> str:
    from app.wikirag_agent import wikirag_tool_schemas

    lines = ["### tool:list_tools", "Инструменты агента (смотрю заново, перед чтением парка):"]
    seen: set[str] = set()
    for spec in wikirag_tool_schemas():
        fn = spec.get("function") or {}
        name = str(fn.get("name") or "").strip()
        if not name or name in seen:
            continue
        seen.add(name)
        desc = str(fn.get("description") or "").strip().split("\n")[0][:180]
        lines.append(f"- {name}: {desc}")
    return "\n".join(lines)


def _parse_int_map(match: re.Match[str] | None, keys: tuple[str, ...]) -> dict[str, int]:
    if not match:
        return {k: 0 for k in keys}
    return {k: int(match.group(i + 1)) for i, k in enumerate(keys)}


def consumable_figures(
    question: str,
    *,
    printers_text: str,
    warehouse_text: str,
    today: date | None = None,
) -> dict[str, Any]:
    """One calculation for the prose and the workbook."""
    if today is None:
        raise ValueError("today is required")
    label, months, anchor = horizon_for(question, today)
    _q_start, _q_end, quarter_label = previous_quarter(anchor)
    chroma = _parse_int_map(
        _COLOR_SUM_RE.search(printers_text or ""),
        ("color", "mono", "unknown"),
    )
    stock = _parse_int_map(
        _WH_SUM_RE.search(warehouse_text or ""),
        ("color_used", "color_stock", "mono_used", "mono_stock", "other_used", "other_stock"),
    )
    printers: dict[str, list[str]] = {"color": [], "mono": [], "unknown": []}
    for kind, name, toner in _PRINTER_RE.findall(printers_text or ""):
        printers.setdefault(kind, []).append(f"{name.strip()} ({toner.strip()})")
    items: list[tuple[str, str, int, int, int]] = []
    for kind, name, used_s, stock_s in _ITEM_RE.findall(warehouse_text or ""):
        if kind == "other":
            continue
        used_n = int(used_s)
        stock_n = int(stock_s)
        items.append((kind, name.strip(), used_n, stock_n, order_qty(used_n, stock_n, months)))
    buckets: list[dict[str, Any]] = []
    for title, used_key, stock_key in (
        ("Цветные картриджи", "color_used", "color_stock"),
        ("Чёрно-белые картриджи", "mono_used", "mono_stock"),
    ):
        used_n = stock.get(used_key, 0)
        stock_n = stock.get(stock_key, 0)
        buckets.append(
            {
                "title": title,
                "used": used_n,
                "stock": stock_n,
                "need": scale_need(used_n, months),
                "order": order_qty(used_n, stock_n, months),
            }
        )
    return {
        "label": label,
        "months": months,
        "quarter_label": quarter_label,
        "chroma": chroma,
        "printers": printers,
        "items": items,
        "buckets": buckets,
    }


def _xlsx_cell(ref: str, value: str | int) -> str:
    if isinstance(value, int):
        return f'<c r="{ref}" t="n"><v>{value}</v></c>'
    text = (
        str(value)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )
    return f'<c r="{ref}" t="inlineStr"><is><t>{text}</t></is></c>'


def _col_ref(index: int, row: int) -> str:
    return f"{chr(ord('A') + index)}{row}"


def order_xlsx(figures: dict[str, Any]) -> bytes:
    """Workbook of the same order quantities the answer prints."""
    import io
    import zipfile

    rows: list[list[str | int]] = [["Вид", "Название", "Списано", "Остаток", "К заказу"]]
    for bucket in figures["buckets"]:
        rows.append([bucket["title"], "", int(bucket["used"]), int(bucket["stock"]), int(bucket["order"])])
    for kind, name, used_n, stock_n, order in figures["items"]:
        if order <= 0:
            continue
        rows.append(["цвет" if kind == "color" else "ч/б", name, used_n, stock_n, order])
    sheet_rows: list[str] = []
    for row_index, row in enumerate(rows, start=1):
        cells = "".join(_xlsx_cell(_col_ref(col, row_index), value) for col, value in enumerate(row))
        sheet_rows.append(f'<row r="{row_index}">{cells}</row>')
    sheet = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f"<sheetData>{''.join(sheet_rows)}</sheetData></worksheet>"
    )
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/worksheets/sheet1.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        "</Types>"
    )
    rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        'Target="xl/workbook.xml"/>'
        "</Relationships>"
    )
    workbook = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        '<sheets><sheet name="Заказ" sheetId="1" r:id="rId1"/></sheets></workbook>'
    )
    workbook_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
        'Target="worksheets/sheet1.xml"/>'
        "</Relationships>"
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", content_types)
        archive.writestr("_rels/.rels", rels)
        archive.writestr("xl/workbook.xml", workbook)
        archive.writestr("xl/_rels/workbook.xml.rels", workbook_rels)
        archive.writestr("xl/worksheets/sheet1.xml", sheet)
    return buffer.getvalue()


def order_file_payload(figures: dict[str, Any]) -> dict[str, str]:
    import base64

    blob = order_xlsx(figures)
    return {
        "name": "corax-zayavka.xlsx",
        "mime": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "base64": base64.b64encode(blob).decode("ascii"),
    }


def order_figures(
    question: str,
    *,
    today: date,
    color_used: int,
    color_stock: int,
    mono_used: int,
    mono_stock: int,
    chroma: dict[str, int] | None = None,
    printers: dict[str, list[str]] | None = None,
    items: list[tuple[str, str, int, int, int]] | None = None,
) -> dict[str, Any]:
    """Order math from numbers. The wording of a tool line is not an input."""
    label, months, anchor = horizon_for(question, today)
    _q_start, _q_end, quarter_label = previous_quarter(anchor)
    buckets = []
    for title, used_n, stock_n in (
        ("Цветные картриджи", int(color_used), int(color_stock)),
        ("Чёрно-белые картриджи", int(mono_used), int(mono_stock)),
    ):
        buckets.append(
            {
                "title": title,
                "used": used_n,
                "stock": stock_n,
                "need": scale_need(used_n, months),
                "order": order_qty(used_n, stock_n, months),
            }
        )
    return {
        "label": label,
        "months": months,
        "quarter_label": quarter_label,
        "chroma": dict(chroma or {}),
        "printers": {key: list(value) for key, value in (printers or {}).items()},
        "items": list(items or []),
        "buckets": buckets,
    }


def render_consumables_request(
    question: str,
    *,
    printers_text: str,
    warehouse_text: str,
    park_text: str,
    today: date | None = None,
    with_file: bool = True,
    figures: dict[str, Any] | None = None,
) -> str:
    """Build the request from a figures dict. Text is only a fallback for a text-only stub."""
    if figures is None:
        figures = consumable_figures(
            question,
            printers_text=printers_text,
            warehouse_text=warehouse_text,
            today=today,
        )
    label = figures["label"]
    months = figures["months"]
    quarter_label = figures["quarter_label"]
    chroma = figures["chroma"]
    printers = figures["printers"]
    items = figures["items"]
    buckets = figures["buckets"]

    def bucket_line(bucket: dict[str, Any]) -> str:
        return (
            f"- {bucket['title']}: расход квартала {bucket['used']}, остаток {bucket['stock']}, "
            f"на {months} мес. нужно {bucket['need']}, к заказу {bucket['order']}."
        )

    def names(kind: str) -> str:
        rows = printers.get(kind) or []
        if not rows:
            return "нет в выборке"
        head = ", ".join(rows[:8])
        extra = len(rows) - 8
        return head if extra <= 0 else f"{head} и ещё {extra}"

    del park_text
    sections = [
        "## Решение",
        "",
        "Заявку не закрываю. Ниже заказ только на картриджи цветных и чёрно-белых принтеров.",
    ]
    if with_file:
        sections.append("Файл с теми же цифрами можно скачать под текстом.")
    sections.extend(
        [
        "",
        f"Период: {label}.",
        f"База: {quarter_label}. Квартал — 3 месяца, период заявки — {months}, коэффициент {months}/3, округление вверх, затем минус остаток.",
        "",
        "## Что сделать",
        "",
        "1. Закажите только картриджи из расчёта ниже. Раздел склада «прочее» не смотрите: там не картриджи.",
        "2. Сверьте список принтеров: цветные и чёрно-белые считаются отдельно.",
        "3. Когда поставка придёт, закройте заявку сами.",
        "",
        "## Парк принтеров",
        "",
        f"- Цветные: {chroma.get('color', 0)}. {names('color')}",
        f"- Чёрно-белые: {chroma.get('mono', 0)}. {names('mono')}",
        "",
        "## Склад и расчёт",
        "",
        bucket_line(buckets[0]),
        bucket_line(buckets[1]),
        ]
    )
    ordered = [row for row in items if row[4] > 0]
    if ordered:
        sections.append("")
        sections.append("## Позиции к заказу")
        sections.append("")
        for kind, name, used_n, stock_n, order in ordered[:12]:
            label_kind = "цвет" if kind == "color" else "ч/б"
            sections.append(
                f"- [{label_kind}] {name}: списано {used_n}, остаток {stock_n}, заказать {order}"
            )
    elif not items:
        sections.append("")
        sections.append("Картриджи со списаниями за квартал не найдены — к заказу 0, пока не появится журнал склада.")
    sections.extend(
        [
            "",
            "## Перепроверка",
            "",
            "Пересчитал заказ из списаний и остатков цветных и чёрно-белых картриджей. Раздел «прочее» в ответ не брал.",
            "Цифры посчитал агент по тулам, не языковая модель.",
            "Заявка остаётся открытой.",
        ]
    )
    return "\n".join(sections).strip()


class _Steps:
    def __init__(self) -> None:
        self.n = 0
        self.rows: list[dict[str, Any]] = []

    def add(
        self,
        kind: str,
        title: str,
        *,
        detail: str = "",
        status: str = "done",
        iteration: int = 0,
    ) -> dict[str, Any]:
        self.n += 1
        row = {
            "id": f"a{self.n}",
            "kind": kind,
            "title": title,
            "detail": detail,
            "status": status,
            "iteration": iteration,
        }
        self.rows.append(row)
        return row


async def _run_tool(
    name: str,
    args: dict[str, Any],
    *,
    db: AsyncSession,
    documents: list[WikiRagDocument],
    question: str,
    include_corax: bool,
    allow_writes: bool = False,
) -> tuple[str, list[Any]]:
    from app.wikirag_agent import execute_wikirag_tool

    from app.wikirag_tools import take_tool_data

    text, sources = await execute_wikirag_tool(
        name,
        args,
        db=db,
        documents=documents,
        question=question,
        include_corax=include_corax,
        allow_writes=allow_writes,
    )
    return text, sources, take_tool_data()


async def _beat() -> None:
    await asyncio.sleep(0.06)


def _snap(row: dict[str, Any]) -> dict[str, Any]:
    return dict(row)



class _ToolRun:
    def __init__(
        self,
        facts: str,
        events: list[tuple[str, dict[str, Any] | None]],
        sources: list[Any] | None = None,
        *,
        ok: bool = True,
    ) -> None:
        self.facts = facts
        self.events = events
        self.sources = list(sources or [])
        self.ok = ok
        self.error_type = ""
        self.data: dict[str, Any] = {}


async def _one_tool(
    steps: _Steps,
    *,
    name: str,
    title: str,
    detail: str,
    args: dict[str, Any],
    db: AsyncSession,
    documents: list[WikiRagDocument],
    question: str,
    include_corax: bool,
    iteration: int,
    with_plan: bool = True,
    allow_writes: bool = False,
) -> _ToolRun:
    events: list[tuple[str, dict[str, Any] | None]] = []
    if with_plan:
        plan = steps.add("plan", title, detail=detail, status="running", iteration=iteration)
        events.append(("step", _snap(plan)))
        plan["status"] = "done"
        events.append(("step", _snap(plan)))
    tool = steps.add("tool", title, detail=detail, status="running", iteration=iteration)
    events.append(("step", _snap(tool)))
    events.append(("progress", {"stage": "tool", "label": title, "tool": name}))
    sources: list[Any] = []
    data: dict[str, Any] = {}
    ok = True
    error_type = ""
    try:
        packed = await _run_tool(
            name,
            args,
            db=db,
            documents=documents,
            question=question,
            include_corax=include_corax,
            allow_writes=allow_writes,
        )
        if isinstance(packed, tuple) and len(packed) >= 3:
            facts, sources, data = packed[0], packed[1], packed[2] or {}
        else:
            facts, sources = packed
        tool["status"] = "done"
        tool["detail"] = f"{detail} · {len(facts)} симв."
    except Exception as exc:
        error_type = type(exc).__name__
        facts = f"### tool:{name}\nОшибка: {error_type}: {exc}"
        sources = []
        ok = False
        tool["status"] = "failed"
        tool["detail"] = f"{error_type}: {exc}"[:200]
    events.append(("step", _snap(tool)))
    summary, _useful = _obs_summary(name, facts)
    obs = steps.add(
        "observe",
        summary,
        detail=(facts[:360] + "…") if len(facts) > 360 else facts,
        iteration=iteration,
    )
    events.append(("step", _snap(obs)))
    run = _ToolRun(facts, events, sources, ok=ok)
    run.error_type = error_type
    run.data = dict(data or {})
    return run


def _public_sources(sources: list[Any]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for src in sources:
        if hasattr(src, "to_dict"):
            item = src.to_dict()
        elif isinstance(src, dict):
            item = dict(src)
        else:
            continue
        key = f"{item.get('kind')}:{item.get('label')}:{str(item.get('excerpt') or '')[:80]}"
        if key in seen:
            continue
        seen.add(key)
        out.append(item)
        if len(out) >= 24:
            break
    return out


def _done(
    content: str,
    model: str | None,
    tools: list[str],
    steps: _Steps,
    *,
    focus: str,
    goal: dict[str, Any] | None = None,
    acceptance: dict[str, Any] | None = None,
    sources: list[dict[str, Any]] | None = None,
    file: dict[str, str] | None = None,
    draft: dict[str, Any] | None = None,
) -> dict[str, Any]:
    goal_payload = goal or {"text": steps.rows[0]["title"] if steps.rows else "", "focus": focus}
    acceptance_payload = acceptance or {
        "predicate_id": f"execute.{focus}.ready",
        "passed": False,
        "evidence": {"missing": [], "prohibitions": ["change_status", "open_network"]},
    }
    return {
        "content": content,
        "model": model,
        "tools_used": tools,
        "sources": list(sources or []),
        "rounds": len(tools),
        "path": "execute",
        "focus": focus,
        "goal": goal_payload,
        "acceptance": acceptance_payload,
        "complete": bool(acceptance_payload.get("passed")),
        "trace": [dict(row) for row in steps.rows],
        "file": file,
        "draft": draft,
        "session": {
            "last_ticket_id": (goal or {}).get("ticket_id") or "",
            "last_hostname": (goal or {}).get("hostname") or "",
            "last_playbook": (goal or {}).get("playbook") or focus,
        },
    }


_DELEGATE_MARK = "[[corax-delegate]]"
_DELEGATE_FIELDS = (
    "Номер",
    "Заголовок",
    "Описание",
    "Инициатор",
    "Категория",
    "Статус",
    "Приоритет",
    "Ответственные",
    "Компьютер",
    "Место",
)
_DELEGATE_FIELD_RE = re.compile(
    r"^(Номер|Заголовок|Описание|Инициатор|Категория|Статус|Приоритет|Ответственные|Компьютер|Место):\s*(.*)$"
)
_EMPTY_FIELD = {"", "—", "-", "нет", "черновик, ещё не сохранена"}


def is_ticket_delegate(question: str) -> bool:
    return _DELEGATE_MARK in (question or "")


def parse_delegate(question: str) -> dict[str, str]:
    fields = {name: "" for name in _DELEGATE_FIELDS}
    for line in (question or "").splitlines():
        match = _DELEGATE_FIELD_RE.match(line.strip())
        if match:
            fields[match.group(1)] = match.group(2).strip()
    return fields


def delegate_hostname(fields: dict[str, str]) -> str:
    host = (fields.get("Компьютер") or "").strip()
    if host.lower() in _EMPTY_FIELD:
        return ""
    return host


_INTENT_ORDER = "order_consumables"
_INTENT_DRAFT = "draft_resolution"
_INTENT_PARK = "answer_park"
_PROHIBITIONS = ("change_status", "open_network")
_SUCCESS_MARKS = ("Решение собрано", "Решение предложено")
_CONTINUE_RE = re.compile(
    r"(этот|эту|этого|этой|такой же|тот же|по ней|по нему|посмотри|уточни|продолж)",
    re.IGNORECASE,
)


def ticket_id_of(fields: dict[str, str]) -> str:
    raw = (fields.get("Номер") or "").strip()
    if raw.lower() in _EMPTY_FIELD:
        return ""
    return raw[:80]


def acceptance_hides_success(content: str, acceptance: dict[str, Any]) -> bool:
    """A failed check may explain the gap. It must not wear a success title."""
    if acceptance.get("passed"):
        return True
    text = content or ""
    return not any(mark in text for mark in _SUCCESS_MARKS)


class ExecuteGoal:
    """Structured aim for one agent run. Prohibitions are fixed, not taken from the question."""

    def __init__(
        self,
        *,
        ticket_id: str,
        hostname: str,
        intent: str,
        playbook: str,
        question: str,
    ) -> None:
        self.ticket_id = ticket_id
        self.hostname = hostname
        self.intent = intent
        self.playbook = playbook
        self.question = question
        self.prohibitions = _PROHIBITIONS

    def trace_title(self) -> str:
        if self.playbook == "ticket" and self.ticket_id:
            if self.intent == _INTENT_ORDER:
                return f"Заявка {self.ticket_id}: расходники"
            return f"Заявка {self.ticket_id}"
        if self.intent == _INTENT_ORDER:
            return "Расчёт расходников"
        if self.playbook == "wiki":
            return "Ищу ответ в базе знаний"
        return "Разбираю вопрос по парку CORAX"

    def trace_detail(self) -> str:
        parts: list[str] = []
        if self.ticket_id:
            parts.append(f"заявка {self.ticket_id}")
        if self.hostname:
            parts.append(self.hostname)
        label = {
            _INTENT_ORDER: "расчёт расходников",
            _INTENT_DRAFT: "черновик, статус не меняю",
            _INTENT_PARK: "парк CORAX" if self.playbook == "park" else "база знаний",
        }.get(self.intent, self.intent)
        parts.append(label)
        parts.append("сеть не открываю")
        return " · ".join(parts)

    def to_dict(self, *, title: str = "") -> dict[str, Any]:
        return {
            "text": title or self.trace_title(),
            "focus": self.playbook,
            "ticket_id": self.ticket_id or None,
            "hostname": self.hostname or None,
            "intent": self.intent,
            "playbook": self.playbook,
            "prohibitions": list(self.prohibitions),
        }


def build_execute_goal(question: str) -> ExecuteGoal:
    q = (question or "").strip()
    if route_playbook(q) == "ticket":
        fields = parse_delegate(q)
        body = f"{fields.get('Заголовок', '')}\n{fields.get('Описание', '')}"
        intent = _INTENT_ORDER if is_consumables_request(body) else _INTENT_DRAFT
        return ExecuteGoal(
            ticket_id=ticket_id_of(fields),
            hostname=delegate_hostname(fields),
            intent=intent,
            playbook="ticket",
            question=q,
        )
    if is_consumables_request(q):
        return ExecuteGoal(
            ticket_id="",
            hostname="",
            intent=_INTENT_ORDER,
            playbook="consumables",
            question=q,
        )
    card = re.search(r"^Компьютер:\s*(\S+)", q, re.MULTILINE)
    playbook = "park" if park_question(q) else "wiki"
    return ExecuteGoal(
        ticket_id="",
        hostname=card.group(1) if card else "",
        intent=_INTENT_PARK,
        playbook=playbook,
        question=q,
    )


_CARD_RE = re.compile(r"карточк|его пк|этот пк|покажи его", re.IGNORECASE)


def resolve_execute_question(
    question: str,
    history: list[dict[str, str]] | None,
    agent_state: dict[str, Any] | None = None,
) -> str:
    """Stitch a short follow-up to the previous task. A new question stays on its own."""
    from app.wikirag_lm import retrieval_question

    q = (question or "").strip()
    stitched = (retrieval_question(q, history) or q).strip()
    if stitched != q:
        return stitched[:12000]
    prior = ""
    for item in reversed(history or []):
        if (item.get("role") or "") != "user":
            continue
        content = (item.get("content") or "").strip()
        if content and content != q:
            prior = content
            break
    if (
        prior
        and is_ticket_delegate(prior)
        and not is_ticket_delegate(q)
        and _CONTINUE_RE.search(q)
        and not re.search(r"#\s*\d+", q)
    ):
        return f"{prior}\n{q}"[:12000]
    host = str((agent_state or {}).get("last_hostname") or "").strip()
    if host and _CARD_RE.search(q) and "Компьютер:" not in q and not is_ticket_delegate(q):
        return f"Компьютер: {host}\n{q}"[:12000]
    return q


def _filter_label(args: dict[str, Any]) -> str:
    parts: list[str] = []
    for key in ("scope", "toner_lt", "query", "hostnames", "quarter_start", "quarter_end", "ticket_id"):
        value = args.get(key)
        if value in (None, "", []):
            continue
        if isinstance(value, list):
            shown = ", ".join(str(item) for item in value[:4])
        else:
            shown = str(value)[:80]
        parts.append(f"{key}={shown}")
    return ", ".join(parts) or "без фильтра"


def _facts_useful(tool: str, facts: str) -> bool:
    if "Чужие номера не показаны" in (facts or ""):
        return False
    _summary, useful = _obs_summary(tool, facts)
    return useful


def build_acceptance(goal: ExecuteGoal, runs: list[tuple[str, str, str, bool, str]]) -> dict[str, Any]:
    useful: list[str] = []
    missing: list[dict[str, str]] = []
    for _title, tool, facts, ok, filt in runs:
        if ok and _facts_useful(tool, facts):
            useful.append(tool)
        else:
            missing.append({"tool": tool, "filter": filt})
    if goal.playbook == "consumables":
        passed = any(name in useful for name in ("search_printers", "search_warehouse"))
        predicate = "execute.consumables.ready"
    elif goal.intent == _INTENT_ORDER:
        read = "get_ticket" in useful or "search_tickets" in useful
        passed = bool(goal.ticket_id) and read and any(name in useful for name in ("search_printers", "search_warehouse"))
        predicate = "execute.ticket.ready"
    elif goal.playbook == "ticket":
        passed = "get_ticket" in useful or "search_tickets" in useful
        predicate = "execute.ticket.ready"
    elif goal.playbook == "wiki":
        passed = bool(useful)
        predicate = "execute.wiki.ready"
    else:
        passed = bool(useful)
        predicate = "execute.park.ready"
    low = (goal.question or "").lower()
    wants_all = any(token in low for token in ("всех", "перечисли", "полный список", "весь список"))
    truncated = any(re.search(r"ещё\s+\d+", facts or "") for _t, _tool, facts, _ok, _f in runs)
    blocked_reason = ""
    if goal.playbook == "park" and wants_all and truncated:
        passed = False
        shown_n = 0
        extra_n = 0
        for _t, _tool, facts, _ok, _f in runs:
            shown_m = re.search(r"Показано:\s*(\d+)", facts or "")
            extra_m = re.search(r"ещё\s+(\d+)", facts or "")
            if shown_m:
                shown_n = int(shown_m.group(1))
            if extra_m:
                extra_n = int(extra_m.group(1))
        blocked_reason = (
            f"выборка обрезана: показано {shown_n} из {shown_n + extra_n}"
            if shown_n or extra_n
            else "выборка обрезана"
        )
    if goal.playbook == "park" and not useful:
        blocked_reason = blocked_reason or "в парке нет строк"
    if goal.playbook == "wiki" and not useful:
        blocked_reason = blocked_reason or "в базе знаний нет строк"
    return {
        "predicate_id": predicate,
        "passed": passed,
        "evidence": {
            "ticket_id": goal.ticket_id or None,
            "hostname": goal.hostname or None,
            "intent": goal.intent,
            "playbook": goal.playbook,
            "tools": [tool for _title, tool, _facts, _ok, _filt in runs],
            "useful_tools": useful,
            "missing": missing,
            "prohibitions": list(goal.prohibitions),
            "kind": "wiki_lookup" if goal.playbook == "wiki" else ("park_lookup" if goal.playbook == "park" else goal.playbook),
            "blocked_reason": blocked_reason,
            "exact": not any("не точное попадание" in (facts or "") or "Чужие номера не показаны" in (facts or "") for _t, _tool, facts, _ok, _f in runs),
        },
    }


def render_gap(question: str, acceptance: dict[str, Any]) -> str:
    evidence = acceptance.get("evidence") or {}
    missing = list(evidence.get("missing") or [])
    lines = ["## Чего не хватает", ""]
    ticket_id = str(evidence.get("ticket_id") or "").strip()
    if ticket_id:
        lines.append(f"Заявку {ticket_id} не закрываю. Статус не меняю. Заявка остаётся открытой.")
        lines.append("")
    where = "в базе знаний" if evidence.get("playbook") == "wiki" else "в парке"
    lines.append(
        f"По вопросу «{(question or '').strip()[:160]}» {where} нет строк, на которых можно закончить задачу."
    )
    lines.append("")
    reason = str(evidence.get("blocked_reason") or "").strip()
    if reason:
        lines.append(f"Не сошлось: {reason}.")
        lines.append("")
    if missing:
        for item in missing:
            lines.append(f"- {item.get('tool')}: пусто ({item.get('filter') or 'без фильтра'})")
    else:
        lines.append("- Инструменты не вернули строк.")
    lines.extend(
        [
            "",
            "Уточните hostname, номер заявки или порог и отправьте вопрос ещё раз.",
            "Сеть не открывал.",
        ]
    )
    return "\n".join(lines).strip()


def _open_plans(
    steps: _Steps,
    rows: list[tuple[int, str, str]],
) -> list[dict[str, Any]]:
    opened: list[dict[str, Any]] = []
    for iteration, title, detail in rows:
        opened.append(steps.add("plan", title, detail=detail, status="pending", iteration=iteration))
    return opened


STATUS_TRANSITIONS: tuple[dict[str, str], ...] = (
    {"from": "open", "to": "in_progress", "actor": "operator"},
    {"from": "in_progress", "to": "done", "actor": "operator"},
)


def _status_code(raw: str) -> str:
    low = (raw or "").strip().lower()
    if any(k in low for k in ("in_progress", "в работе", "принят")):
        return "in_progress"
    if any(k in low for k in ("done", "выполн", "закрыт", "решен", "решён")):
        return "done"
    if "отмен" in low or "cancel" in low:
        return "cancelled"
    return "open"


def _token(facts: str, key: str) -> str:
    match = re.search(rf"(?:^|[\s|]){re.escape(key)}=([^\s|]+)", facts or "")
    if not match:
        return ""
    value = match.group(1).strip()
    if value.lower() in _EMPTY_FIELD or value in {"н/д"}:
        return ""
    return value


def _work_step(text: str, *, check: dict[str, str] | None = None, manual: bool = False) -> dict[str, Any]:
    if check is None and not manual:
        manual = True
    return {"text": text, "check": check, "manual": manual if check is None else False}


def _computer_step(host: str, facts: str) -> dict[str, Any] | None:
    if not host:
        return None
    hostname = _token(facts, "hostname")
    if not hostname:
        return _work_step(
            "компьютер в снимке не найден",
            check={"tool": "get_computer", "expect": "карточка"},
        )
    bits = [f"Компьютер {hostname}"]
    os_name = _token(facts, "os")
    ram = _token(facts, "ram_gb") or _token(facts, "ram")
    user = _token(facts, "user")
    if os_name:
        bits.append(f"ОС {os_name}")
    if ram:
        bits.append(f"RAM {ram}")
    if user:
        bits.append(f"пользователь {user}")
    return _work_step(", ".join(bits) + ".", check={"tool": "get_computer", "expect": f"hostname={hostname}"})


def _printer_step(facts: str) -> dict[str, Any]:
    if not facts or "не найден" in facts or (facts or "").strip().endswith("(пусто)"):
        return _work_step("принтер в снимке не найден", check={"tool": "search_printers", "expect": "принтер"})
    toner = re.search(r"toner=(\d+)\s*%", facts)
    name = re.search(r"name=([^|\n]+)", facts)
    if not toner:
        return _work_step("принтер в снимке не найден", check={"tool": "search_printers", "expect": "toner"})
    label = name.group(1).strip() if name else "принтер"
    pct = toner.group(1)
    return _work_step(
        f"Тонер {label}: {pct}%.",
        check={"tool": "search_printers", "expect": f"toner={pct}%"},
    )


def _due_phrase(facts: str) -> str:
    match = re.search(r"due_at=(\S*)", facts or "")
    if match and match.group(1).strip():
        return f"Срок в снимке: {match.group(1).strip()}."
    return "срока в снимке нет"


def _assignee_phrase(facts: str) -> str:
    match = re.search(r"assignees=([^\n]*)", facts or "")
    names = match.group(1).strip() if match else ""
    if not names:
        return "Ответственного в снимке нет."
    return f"Ответственный: {names}."


def resolution_hash(payload: dict[str, Any]) -> str:
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def build_resolution_draft(
    fields: dict[str, str],
    *,
    ticket_text: str,
    computer_text: str,
    printer_text: str,
    print_ticket: bool,
) -> dict[str, Any]:
    """A proposal. operator_must_confirm stays true. Status is not part of the draft."""
    number = (fields.get("Номер") or "").strip() or "без номера"
    title = (fields.get("Заголовок") or "").strip() or "заявка"
    host = (fields.get("Компьютер") or "").strip()
    if host.lower() in _EMPTY_FIELD:
        host = ""
    steps: list[dict[str, Any]] = [
        _work_step(
            f"Держите заявку {number} «{title}» открытой, пока оператор не закончит работу.",
            manual=True,
        )
    ]
    category = (fields.get("Категория") or "").strip()
    if _category_disagrees(fields) and category.lower() not in _EMPTY_FIELD:
        steps.append(
            _work_step(
                f"По тексту заявки это «{title}». Категорию «{category}» к этой работе не подставляю.",
                manual=True,
            )
        )
    computer = _computer_step(host, computer_text)
    if computer is not None:
        steps.append(computer)
    if print_ticket:
        steps.append(_printer_step(printer_text))
    steps.append(
        _work_step("Закрытие заявки делает оператор. Агент заявку не закрывает и не создаёт.", manual=True)
    )
    code = _status_code(fields.get("Статус") or "")
    nxt = next((row["to"] for row in STATUS_TRANSITIONS if row["from"] == code), "")
    proposed = {"from": code, "to": nxt, "actor": "operator"} if nxt else None
    missing = ["подтверждение оператора"] if nxt else ["перехода из этого статуса нет"]
    evidence = [
        {"tool": "get_ticket", "quote": (ticket_text or "").strip()[:180], "id": number},
    ]
    if computer_text:
        evidence.append({"tool": "get_computer", "quote": computer_text.strip()[:180], "id": host or number})
    if print_ticket:
        evidence.append({"tool": "search_printers", "quote": (printer_text or "").strip()[:180], "id": number})
    form_fields = {
        name: (fields.get(name) or "").strip()
        for name in ("Номер", "Заголовок", "Статус", "Категория", "Компьютер", "Место")
    }
    digest_body = {
        "ticket_id": number,
        "fields": form_fields,
        "steps": steps,
        "evidence": evidence,
        "proposed_transition": proposed,
        "missing_confirmations": missing,
    }
    return {
        "summary": f"Заявку {number} не закрываю. Статус не меняю.",
        "steps": steps,
        "evidence": evidence,
        "operator_must_confirm": True,
        "proposed_transition": proposed,
        "missing_confirmations": missing,
        "ticket_id": number,
        "draft_hash": resolution_hash(digest_body),
        "due": _due_phrase(ticket_text),
        "assignees": _assignee_phrase(ticket_text),
        "fields": form_fields,
    }


def format_resolution_draft(draft: dict[str, Any]) -> str:
    number = draft.get("ticket_id") or "без номера"
    lines = [
        "## Решение",
        "",
        f"Заявку {number} не закрываю. Ниже порядок работ. Статус меняет оператор, когда работа сделана.",
        f"draft_hash: {draft.get('draft_hash')}",
        "",
        "## Что сделать",
        "",
    ]
    for index, step in enumerate(draft.get("steps") or [], start=1):
        if step.get("manual"):
            mark = "ручной"
        else:
            check = step.get("check") or {}
            mark = f"проверка {check.get('tool')}: {check.get('expect')}"
        lines.append(f"{index}. {step.get('text')} ({mark})")
    proposed = draft.get("proposed_transition") or None
    lines.extend(["", "## Снимок", "", str(draft.get("due") or "срока в снимке нет"), str(draft.get("assignees") or "")])
    if proposed:
        lines.append(
            f"Предлагаемый переход: {proposed.get('from')} → {proposed.get('to')}. Его делает оператор."
        )
    else:
        lines.append("Предлагаемого перехода нет. Статус не меняю.")
    missing = draft.get("missing_confirmations") or []
    if missing:
        lines.append("Не хватает подтверждений: " + ", ".join(str(item) for item in missing) + ".")
    lines.extend(
        [
            "",
            "## Перепроверка",
            "",
            "Сверил текст заявки с парком CORAX и оставил только то, что нужно для этой работы.",
            "Факты собраны по тулам, не языковая модель.",
            "Заявка остаётся открытой.",
        ]
    )
    return "\n".join(lines).strip()


def render_ticket_delegate(
    fields: dict[str, str],
    *,
    tickets_text: str,
    computer_text: str,
    wiki_text: str,
    include_corax: bool,
    printer_text: str = "",
    print_ticket: bool = False,
) -> str:
    """Proposal only. The operator closes the ticket."""
    del wiki_text
    if not include_corax:
        computer_text = ""
        printer_text = ""
    draft = build_resolution_draft(
        fields,
        ticket_text=tickets_text,
        computer_text=computer_text,
        printer_text=printer_text,
        print_ticket=print_ticket,
    )
    return format_resolution_draft(draft)



def park_steps(question: str) -> list[tuple[str, str, dict[str, Any]]]:
    """Tools for one question. Park only: no wiki and no public web."""
    from app.wikirag_lm import classify_wikirag_question

    q = (question or "").strip()
    low = q.lower()
    card = re.search(r"^Компьютер:\s*(\S+)", q, re.MULTILINE)
    if card and "карточ" in low:
        return [("Открываю карточку компьютера", "get_computer", {"hostnames": [card.group(1)]})]
    focus = classify_wikirag_question(q)
    if focus == "printers":
        if any(k in low for k in ("без тонер", "пуст", "закончил")):
            return [("Ищу принтеры с низким тонером", "search_printers", {"query": q, "toner_lt": 5, "limit": 30})]
        return [("Смотрю принтеры парка", "search_printers", {"query": q, "list_all": True, "limit": 40})]
    if focus == "software":
        return [
            ("Смотрю каталог ПО парка", "search_software_catalog", {"query": q, "limit": 25}),
            ("Ищу компьютеры с этим ПО", "search_computers", {"query": q, "limit": 20}),
        ]
    if focus == "risks":
        return [
            ("Снимаю риски парка", "get_risk_overview", {"query": q, "limit": 12}),
            ("Сверяю снимок парка", "query_corax", {"query": q, "scope": "park"}),
        ]
    if focus == "tickets":
        return [
            ("Ищу заявки в CORAX", "search_tickets", {"query": q}),
            ("Сверяю снимок парка", "query_corax", {"query": q, "scope": "park"}),
        ]
    if focus == "network":
        ips = re.findall(r"\b(?:\d{1,3}\.){3}\d{1,3}\b", q)
        steps = [("Смотрю сеть парка", "query_corax", {"query": q})]
        if ips:
            steps.append(("Открываю устройство по адресу", "get_network_device", {"needles": ips[:8]}))
        return steps
    if focus == "os_hardware" or any(word in low for word in ("компьютер", "парк", "пк", "windows", "ноут", "hostname")):
        return [("Выбираю компьютеры по вопросу", "search_computers", {"query": q, "limit": 20})]
    return [("Ищу в базе знаний", "search_wiki", {"query": q, "top_k": 6})]


def _evidence_lines(pairs: list[tuple[str, str]]) -> str:
    blocks: list[str] = []
    for title, facts in pairs:
        body, note = _facts_answer(facts)
        if not facts.strip() or not body or "записей нет" in body:
            continue
        blocks.extend([f"### {title}", "", body, ""])
        if note:
            blocks.extend([note, ""])
    return "\n".join(blocks).strip()


def _facts_answer(text: str, *, limit: int = 40) -> tuple[str, str | None]:
    """Full tool selection for the answer. The short clip stays in the trace."""
    extra = 0
    match = re.search(r"ещё\s+(\d+)", text or "")
    if match:
        extra = int(match.group(1))
    kept: list[str] = []
    for line in (text or "").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("### "):
            continue
        if "chroma=other" in stripped or re.search(r"ещё\s+\d+", stripped):
            continue
        bullet = stripped if stripped.startswith("- ") else f"- {stripped}"
        kept.append(bullet)
    shown_all = len(kept)
    clipped = kept[:limit]
    body = "\n".join(clipped).strip()
    total = shown_all + extra
    note = None
    if total > len(clipped):
        note = f"Показано {len(clipped)} из {total}."
    if not body:
        return "- По этому шагу в парке записей нет.", None
    return body, note


def _facts_markdown(text: str, limit: int = 420) -> str:
    skip = ("Сводка склада", "К заказу", "Позиций на складе", "Окно расхода", "Проверено по")
    kept: list[str] = []
    for line in (text or "").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("### "):
            continue
        if "chroma=other" in stripped or stripped.startswith(skip):
            continue
        bullet = stripped if stripped.startswith("- ") else f"- {stripped}"
        if any(bullet.startswith(f"- {prefix}") for prefix in skip):
            continue
        kept.append(bullet)
        if len(kept) >= 5:
            break
    body = "\n".join(kept).strip()
    if not body:
        return "- По этому шагу в парке записей нет."
    if len(body) <= limit:
        return body
    return body[:limit].rstrip() + "…"


def _wiki_answer(facts: str) -> str:
    lines = []
    for raw in (facts or "").splitlines():
        stripped = raw.strip()
        if not stripped or stripped.startswith("### "):
            continue
        lines.append(stripped)
    return "\n".join(lines).strip()


def render_lookup_answer(runs: list[tuple[str, str, str]], *, wiki: bool) -> str:
    """Answer the question from the tools that ran. The plan stays in the trace."""
    blocks: list[str] = []
    wiki_body = ""
    survey_body = ""
    board_body = ""
    for _title, tool, facts in runs:
        if tool == "search_wiki":
            wiki_body = _wiki_answer(facts)
            continue
        if tool == "survey_wiki":
            survey_body = _wiki_answer(facts)
            continue
        if tool == "query_board":
            board_body = _wiki_answer(facts)
            continue
    if wiki_body and "записей нет" not in wiki_body and wiki_body != "(пусто)":
        blocks.append(wiki_body)
    elif survey_body and survey_body != "(пусто)":
        blocks.append(survey_body)
    if board_body and "совпадений нет" not in board_body and board_body != "(пусто)":
        blocks.append(board_body)
    for _title, tool, facts in runs:
        if tool in {"search_wiki", "survey_wiki", "query_board"}:
            continue
        facts_md, note = _facts_answer(facts)
        if "записей нет" in facts_md:
            continue
        blocks.append(facts_md)
        if note:
            blocks.append(note)
    if blocks:
        return "\n\n".join(blocks).strip()
    if wiki:
        return "В базе знаний по этому вопросу записей нет."
    return "По этому вопросу в парке записей нет."



class Action:
    def __init__(
        self,
        title: str,
        detail: str,
        *,
        tool: str = "",
        args: dict[str, Any] | None = None,
        question: str = "",
        note: str = "",
        skip: str = "",
        hold: bool = False,
    ) -> None:
        self.title = title
        self.detail = detail
        self.tool = tool
        self.args = dict(args or {})
        self.question = question
        self.note = note
        self.skip = skip
        self.hold = hold


class Playbook:
    def __init__(
        self,
        playbook_id: str,
        *,
        forbidden: tuple[str, ...],
        predicate_id: str,
        success_title: str,
    ) -> None:
        self.id = playbook_id
        self.forbidden = forbidden
        self.predicate_id = predicate_id
        self.success_title = success_title


ROUTE_PRIORITY: tuple[dict[str, str], ...] = (
    {
        "id": "ticket",
        "when": "В тексте есть [[corax-delegate]]",
        "over": "ключевые слова про принтер, заявку и расходники",
    },
    {
        "id": "consumables",
        "when": "Маркера нет, и это заказ картриджей или тонера",
        "over": "обычный вопрос, на каких принтерах кончился тонер",
    },
    {
        "id": "park",
        "when": "Вопрос про парк: компьютеры, принтеры, сеть, ПО, заявки или риски",
        "over": "справка по парку, заявка не заводится",
    },
    {
        "id": "wiki",
        "when": "Любой другой вопрос",
        "over": "поиск по базе знаний",
    },
)


def route_playbook(question: str) -> str:
    """First matching row wins. The delegate marker beats keywords."""
    q = question or ""
    for row in ROUTE_PRIORITY:
        playbook_id = row["id"]
        if playbook_id == "ticket" and is_ticket_delegate(q):
            return "ticket"
        if playbook_id == "consumables" and is_consumables_request(q) and not is_ticket_delegate(q):
            return "consumables"
        if playbook_id == "park" and park_question(q):
            return "park"
        if playbook_id == "wiki":
            return "wiki"
    return "wiki"


def _ticket_subject(fields: dict[str, str], fallback: str) -> str:
    subject = " ".join(
        part
        for part in (fields.get("Заголовок"), fields.get("Описание"), fields.get("Номер"))
        if part and part.strip("— ")
    ).strip()
    return subject or fallback


def _wiki_query(fields: dict[str, str], fallback: str) -> str:
    keys = ("Заголовок",) if _category_disagrees(fields) else ("Категория", "Заголовок")
    parts: list[str] = []
    for key in keys:
        value = (fields.get(key) or "").strip()
        if value and value.lower() not in _EMPTY_FIELD:
            parts.append(value)
    return (" ".join(parts) or fallback)[:300]


_DEVICE_WORDS = ("монитор", "дисплей", "клавиатур", "мыш", "перифери", "наушник", "колонк", "веб-камер", "вебкамер")
_CARTRIDGE_WORDS = ("картридж", "тонер", "чернил")
_PRINT_WORDS = ("принтер", "печат", "тонер", "картридж", "чернил", "мфу", "сканер")


def _subject_text(fields: dict[str, str]) -> str:
    return " ".join((fields.get(key) or "") for key in ("Заголовок", "Описание")).lower()


def _category_disagrees(fields: dict[str, str]) -> bool:
    """The form category must not rename the device written in the title."""
    subject = _subject_text(fields)
    category = (fields.get("Категория") or "").lower()
    names_device = any(word in subject for word in _DEVICE_WORDS)
    category_is_cartridge = any(word in category for word in _CARTRIDGE_WORDS)
    subject_is_cartridge = any(word in subject for word in _CARTRIDGE_WORDS)
    return names_device and category_is_cartridge and not subject_is_cartridge


def _is_print_ticket(fields: dict[str, str], question: str) -> bool:
    subject = _subject_text(fields)
    if any(word in subject for word in _DEVICE_WORDS) and not any(word in subject for word in _CARTRIDGE_WORDS):
        return False
    blob = " ".join((fields.get(key) or "") for key in ("Категория", "Заголовок", "Описание", "Место"))
    low = f"{blob}\n{question}".lower()
    if _category_disagrees(fields):
        low = subject
    return any(key in low for key in _PRINT_WORDS)


def _place_name(fields: dict[str, str]) -> str:
    place = (fields.get("Место") or "").strip()
    if place.lower() in _EMPTY_FIELD:
        return ""
    return place


def _wiki_lookup(question: str) -> Action:
    query = (question or "").strip()[:500]
    return Action(
        "Сверяю базу знаний",
        "search_wiki",
        tool="search_wiki",
        args={"query": query, "top_k": 4},
        question=query,
    )


def park_question(question: str) -> bool:
    """Park tools only when the question is about inventory, a card, or a named host."""
    from app.wikirag_lm import classify_wikirag_question
    from app.wikirag_tools import library_question

    q = (question or "").strip()
    low = q.lower()
    if re.search(r"^Компьютер:\s*\S+", q, re.MULTILINE) or "карточ" in low:
        return True
    if library_question(q) and classify_wikirag_question(q) == "general":
        return False
    focus = classify_wikirag_question(q)
    if focus != "general":
        return True
    return any(
        word in low
        for word in ("компьютер", "парк", "пк", "ноут", "hostname", "хост", "сервер", "монитор")
    )


def wiki_steps(question: str) -> list[tuple[str, str, dict[str, Any]]]:
    q = (question or "").strip()
    return [
        ("Сверяю доску знаний", "query_board", {"query": q}),
        ("Смотрю состав библиотеки", "survey_wiki", {"query": q}),
        ("Ищу в базе знаний", "search_wiki", {"query": q, "top_k": 6}),
    ]


def plan_for(goal: ExecuteGoal, today: date, *, allow_writes: bool = False, wiki: bool = False) -> list[Action]:
    q = goal.question
    if goal.playbook == "consumables":
        label, months, anchor = horizon_for(q, today)
        q_start, q_end, quarter_label = previous_quarter(anchor)
        actions = [
            Action(
                "Делю принтеры на цветные и чёрно-белые",
                "search_printers",
                tool="search_printers",
                args={"query": "все принтеры парка", "list_all": True, "limit": 80},
                question="все принтеры парка",
            ),
            Action(
                f"Склад: списания за {quarter_label}",
                "search_warehouse",
                tool="search_warehouse",
                args={
                    "query": q,
                    "quarter_start": q_start.isoformat(),
                    "quarter_end": q_end.isoformat(),
                    "horizon_months": months,
                },
                question=q,
            ),
            Action(f"Считаю потребность на {label}", "расчёт"),
        ]
        if wiki:
            actions.insert(-1, _wiki_lookup(q))
        return actions
    if goal.playbook == "wiki":
        return [
            Action(title, name, tool=name, args=dict(args), question=q)
            for title, name, args in wiki_steps(q)
        ]
    if goal.playbook == "park":
        actions = [
            Action(title, name, tool=name, args=dict(args), question=q)
            for title, name, args in park_steps(q)
        ]
        if wiki:
            from app.wikirag_tools import library_question

            if library_question(q):
                actions.append(_wiki_lookup(q))
        return actions
    fields = parse_delegate(q)
    host = delegate_hostname(fields)
    subject = _ticket_subject(fields, q)
    brief = "; ".join(f"{name}: {fields[name]}" for name in ("Номер", "Заголовок", "Статус") if fields.get(name))
    number = re.sub(r"\D", "", goal.ticket_id or "")
    actions = [Action("Читаю текст заявки", "поля формы", note=brief[:360])]
    if number:
        actions.append(
            Action(
                "Читаю заявку по номеру",
                "get_ticket",
                tool="get_ticket",
                args={"ticket_id": number},
                question=number,
            )
        )
    else:
        actions.append(
            Action("Читаю заявку по номеру", "номера нет", skip="номера нет, заявку не создаю")
        )
    if host:
        actions.append(
            Action(
                "Смотрю компьютер из заявки",
                f"get_computer {host}",
                tool="get_computer",
                args={"hostnames": [host]},
                question=host,
            )
        )
    actions.append(
        Action(
            "Сверяю снимок парка",
            "query_corax",
            tool="query_corax",
            args={"query": subject, "scope": "park"},
            question=subject,
        )
    )
    if goal.intent == _INTENT_ORDER:
        _label, months, anchor = horizon_for(q, today)
        q_start, q_end, quarter_label = previous_quarter(anchor)
        actions.extend(
            [
                Action(
                    "Делю принтеры на цветные и чёрно-белые",
                    "search_printers",
                    tool="search_printers",
                    args={"query": "все принтеры парка", "list_all": True, "limit": 80},
                    question="все принтеры парка",
                ),
                Action(
                    f"Склад: списания за {quarter_label}",
                    "search_warehouse",
                    tool="search_warehouse",
                    args={
                        "query": q,
                        "quarter_start": q_start.isoformat(),
                        "quarter_end": q_end.isoformat(),
                        "horizon_months": months,
                    },
                    question=q,
                ),
            ]
        )
    elif _is_print_ticket(fields, q):
        actions.append(
            Action(
                "Смотрю принтер заявки",
                "search_printers",
                tool="search_printers",
                args={
                    "query": subject,
                    "name": _place_name(fields),
                    "require_match": True,
                    "limit": 8,
                },
                question=subject,
            )
        )
        actions.append(Action("Склад для этой заявки не читаю", "не заказ картриджей", skip="не заказ картриджей"))
    else:
        actions.append(Action("Принтеры этой заявки не читаю", "в заявке нет печати", skip="в заявке нет печати"))
        actions.append(Action("Склад этой заявки не читаю", "в заявке нет печати", skip="в заявке нет печати"))
    actions.append(
        Action(
            "Сверяю регламент в WikiRAG",
            "search_wiki",
            tool="search_wiki",
            args={"query": _wiki_query(fields, subject), "top_k": 4},
            question=_wiki_query(fields, subject),
        )
    )
    if allow_writes:
        actions.append(
            Action(
                "Записать заметку в заявку",
                "append_ticket_note",
                hold=True,
                args={"ticket_id": goal.ticket_id},
            )
        )
    else:
        actions.append(
            Action(
                "Записать заметку в заявку",
                "запись выключена",
                skip="запись выключена оператором, статус не меняю",
            )
        )
    actions.append(Action("Перепроверяю себя: только парк, заявку не закрываю", "перепроверка"))
    return actions


PLAYBOOKS: dict[str, Playbook] = {
    "ticket": Playbook(
        "ticket",
        forbidden=_PROHIBITIONS,
        predicate_id="execute.ticket.ready",
        success_title="Решение предложено, заявка открыта",
    ),
    "consumables": Playbook(
        "consumables",
        forbidden=_PROHIBITIONS,
        predicate_id="execute.consumables.ready",
        success_title="Решение предложено, заявка открыта",
    ),
    "park": Playbook(
        "park",
        forbidden=_PROHIBITIONS,
        predicate_id="execute.park.ready",
        success_title="Ответ по парку",
    ),
    "wiki": Playbook(
        "wiki",
        forbidden=_PROHIBITIONS,
        predicate_id="execute.wiki.ready",
        success_title="Ответ по базе знаний",
    ),
}


def _regulation_block(run: _ToolRun | None) -> str:
    if run is None or not run.ok:
        return "Регламента в WikiRAG нет."
    names: list[str] = []
    excerpts: list[str] = []
    for src in run.sources:
        if hasattr(src, "filename"):
            filename = getattr(src, "filename", None) or ""
            excerpt = getattr(src, "excerpt", None) or ""
        elif isinstance(src, dict):
            filename = str(src.get("filename") or "")
            excerpt = str(src.get("excerpt") or "")
        else:
            continue
        chunk = src.get("chunk_index") if isinstance(src, dict) else getattr(src, "chunk_index", None)
        if filename:
            names.append(f"{filename} · чанк {chunk}" if chunk is not None else filename)
        if excerpt.strip():
            excerpts.append(excerpt.strip())
    useful = _facts_useful("search_wiki", run.facts)
    if not names and not useful:
        return "Регламента в WikiRAG нет."
    lines = ["## Регламент", ""]
    if names:
        lines.append("Файл: " + ", ".join(dict.fromkeys(names)) + ".")
    body, note = _facts_answer(run.facts)
    if useful and body and "записей нет" not in body:
        lines.extend(["", body])
    elif excerpts:
        lines.extend(["", *[f"- {item}" for item in excerpts[:4]]])
    if note:
        lines.extend(["", note])
    return "\n".join(lines).strip()


def _ticket_resolution(goal: ExecuteGoal, ran: dict[str, _ToolRun]) -> dict[str, Any]:
    fields = parse_delegate(goal.question)
    ticket_text = ""
    if ran.get("get_ticket"):
        ticket_text = ran["get_ticket"].facts
    elif ran.get("search_tickets"):
        ticket_text = ran["search_tickets"].facts
    return build_resolution_draft(
        fields,
        ticket_text=ticket_text,
        computer_text=ran["get_computer"].facts if ran.get("get_computer") else "",
        printer_text=ran["search_printers"].facts if ran.get("search_printers") else "",
        print_ticket=goal.intent == _INTENT_ORDER or _is_print_ticket(fields, goal.question),
    )


def _structured_figures(question: str, ran: dict[str, _ToolRun], today: date) -> dict[str, Any] | None:
    warehouse = ran.get("search_warehouse")
    printers = ran.get("search_printers")
    data = warehouse.data if warehouse else {}
    if data.get("kind") != "warehouse":
        return None
    printer_data = printers.data if printers else {}
    return order_figures(
        question,
        today=today,
        color_used=int(data.get("color_used") or 0),
        color_stock=int(data.get("color_stock") or 0),
        mono_used=int(data.get("mono_used") or 0),
        mono_stock=int(data.get("mono_stock") or 0),
        chroma=printer_data.get("chroma") if printer_data.get("kind") == "printers" else None,
        printers=printer_data.get("printers") if printer_data.get("kind") == "printers" else None,
    )


def verify_draft_anchors(content: str, ran: dict[str, _ToolRun]) -> str:
    """Hostnames in the draft must come from the computer card. An extra name fails the check."""
    computer = ran.get("get_computer")
    facts = computer.facts if computer else ""
    for host in re.findall(r"Компьютер ([A-Za-z0-9._-]{2,})", content or ""):
        host = host.strip(".")
        if host and host not in (facts or ""):
            return f"hostname {host} нет в карточке"
    return ""


def _render_success(
    goal: ExecuteGoal,
    ran: dict[str, _ToolRun],
    *,
    today: date,
    with_file: bool,
) -> tuple[str, dict[str, Any] | None]:
    if goal.playbook in {"park", "wiki"}:
        runs = [(name, name, run.facts) for name, run in ran.items() if run is not None]
        return render_lookup_answer(runs, wiki=goal.playbook == "wiki"), None
    if goal.playbook == "consumables" or goal.intent == _INTENT_ORDER:
        body = render_consumables_request(
            goal.question,
            printers_text=ran["search_printers"].facts if ran.get("search_printers") else "",
            warehouse_text=ran["search_warehouse"].facts if ran.get("search_warehouse") else "",
            park_text=ran.get("query_corax").facts if ran.get("query_corax") else "",
            today=today,
            with_file=with_file,
            figures=_structured_figures(goal.question, ran, today),
        )
        resolution = None
        if goal.playbook == "ticket":
            number = goal.ticket_id or "без номера"
            fields = parse_delegate(goal.question)
            initiator = (fields.get("Инициатор") or "").strip()
            who = f" Инициатор: {initiator}." if initiator and initiator.lower() not in _EMPTY_FIELD else ""
            resolution = _ticket_resolution(goal, ran)
            body = (
                f"Номер заявки: {number}.{who}\n\n{body}\n\n"
                f"{format_resolution_draft(resolution)}\n\n{_regulation_block(ran.get('search_wiki'))}"
            )
        return body, resolution
    resolution = _ticket_resolution(goal, ran)
    draft = format_resolution_draft(resolution)
    seen = _evidence_lines(
        [
            ("Заявка в CORAX", ran["get_ticket"].facts if ran.get("get_ticket") else ""),
            ("Компьютер", ran["get_computer"].facts if ran.get("get_computer") else ""),
            ("Принтер", ran["search_printers"].facts if ran.get("search_printers") else ""),
        ]
    )
    if seen:
        draft = f"{draft}\n\n## Что видно в CORAX\n\n{seen}"
    return f"{draft}\n\n{_regulation_block(ran.get('search_wiki'))}", resolution


def render_tool_error(acceptance: dict[str, Any], *, step_title: str, tool: str, error_type: str) -> str:
    lines = ["## Чего не хватает", ""]
    ticket_id = str((acceptance.get("evidence") or {}).get("ticket_id") or "").strip()
    if ticket_id:
        lines.append(f"Заявку {ticket_id} не закрываю. Статус не меняю. Заявка остаётся открытой.")
        lines.append("")
    lines.extend(
        [
            f"Шаг «{step_title}» остановился: {tool} вернул {error_type}.",
            "Следующие шаги не запускал.",
            "Сеть не открывал.",
        ]
    )
    return "\n".join(lines).strip()


def _order_file(goal: ExecuteGoal, ran: dict[str, _ToolRun], today: date) -> dict[str, str] | None:
    if goal.playbook not in {"consumables", "ticket"} and goal.intent != _INTENT_ORDER:
        return None
    if goal.playbook == "park" or (goal.playbook == "ticket" and goal.intent != _INTENT_ORDER):
        return None
    if output_preference(goal.question) == "summary":
        return None
    printers = ran.get("search_printers")
    warehouse = ran.get("search_warehouse")
    if printers is None or warehouse is None or not printers.ok or not warehouse.ok:
        return None
    figures = consumable_figures(
        goal.question,
        printers_text=printers.facts,
        warehouse_text=warehouse.facts,
        today=today,
    )
    return order_file_payload(figures)


def _public_draft(resolution: dict[str, Any] | None, content: str) -> dict[str, Any]:
    if resolution:
        return {
            "ticket_id": resolution.get("ticket_id"),
            "summary": resolution.get("summary"),
            "draft_hash": resolution.get("draft_hash"),
            "steps": [
                {
                    "text": step.get("text"),
                    "manual": bool(step.get("manual")),
                    "check": step.get("check"),
                }
                for step in resolution.get("steps") or []
            ],
            "proposed_transition": resolution.get("proposed_transition"),
            "missing_confirmations": list(resolution.get("missing_confirmations") or []),
            "operator_must_confirm": True,
        }
    digest = hashlib.sha256((content or "").encode("utf-8")).hexdigest()[:16]
    return {"draft_hash": digest, "operator_must_confirm": True, "steps": [], "summary": ""}


async def _record_run(
    db: AsyncSession,
    *,
    actor: str,
    playbook: str,
    tools: list[str],
    passed: bool,
    draft_hash: str,
    as_of: str,
) -> None:
    row = AgentRun(
        actor=(actor or "operator")[:64],
        playbook=(playbook or "")[:32],
        tools=",".join(tools)[:500],
        acceptance_passed=bool(passed),
        draft_hash=(draft_hash or "")[:64],
        as_of=(as_of or "")[:64],
    )
    try:
        added = db.add(row)
        if hasattr(added, "__await__"):
            await added
        await db.commit()
    except Exception:
        try:
            await db.rollback()
        except Exception:
            pass


def _review_pack(ran: dict[str, _ToolRun]) -> str:
    blocks: list[str] = []
    for name, run in ran.items():
        if run is None or not run.ok:
            continue
        names: list[str] = []
        for src in run.sources or []:
            if isinstance(src, dict):
                filename = str(src.get("filename") or src.get("label") or "")
            else:
                filename = str(getattr(src, "filename", "") or getattr(src, "label", "") or "")
            if filename:
                names.append(filename)
        body, _note = _facts_answer(run.facts or "", limit=6)
        if not body or "записей нет" in body:
            continue
        head = f"[{name}]"
        if names:
            head += " файлы: " + ", ".join(list(dict.fromkeys(names))[:4])
        blocks.append(f"{head}\n{body[:800]}")
    return "\n\n".join(blocks)[:4500]


def _review_acceptable(original: str, rewritten: str, ran: dict[str, _ToolRun]) -> bool:
    from app.wikirag_goal import answer_is_fact_dump

    text = (rewritten or "").strip()
    if len(text) < 40 or len(text) > 3600:
        return False
    if text.startswith("{") or text.startswith("```") or text.startswith("##"):
        return False
    if "\n## " in text or answer_is_fact_dump(text):
        return False
    if "не языковая модель" in text:
        return False
    if verify_draft_anchors(text, ran):
        return False
    for fig in re.findall(r"к заказу\s+\d+", original or ""):
        if fig not in text:
            return False
    if "не закрываю" in (original or "") and "не закрыв" not in text:
        return False
    return True


async def _review_draft(
    *,
    question: str,
    draft: str,
    ran: dict[str, _ToolRun],
    base_url: str,
    model: str | None,
    steps: _Steps,
) -> AsyncIterator[tuple[str, dict[str, Any] | None]]:
    """Up to three local-model passes. A pass replaces the draft only when it stays on the facts."""
    from app.wikirag_lm import clip_reasoning, lm_studio_chat_raw

    pack = _review_pack(ran)
    if not pack.strip():
        return
    accepted = ""
    prior_reasoning = ""
    for n in range(1, 4):
        row = steps.add(
            "critique",
            f"Проверка {n}: сверяю ответ с фактами",
            status="running",
            iteration=100 + n,
        )
        yield ("step", _snap(row))
        seed = accepted or draft
        try:
            result = await lm_studio_chat_raw(
                [
                    {
                        "role": "system",
                        "content": (
                            "Ты проверяешь черновик ответа службы. "
                            "Пиши коротким обычным текстом без заголовков ## и без карточек ключ=значение. "
                            "Каждое утверждение бери только из блока Факты. Чего в фактах нет — не пиши. "
                            "Если в фактах есть имя файла, назови его. "
                            "Если черновик говорит, что заявку не закрывают, сохрани это. "
                            "Цифры «к заказу N» сохрани дословно. Не пиши, что ты не языковая модель."
                        ),
                    },
                    {
                        "role": "user",
                        "content": (
                            f"Вопрос:\n{question.strip()[:800]}\n\n"
                            f"Факты:\n{pack}\n\n"
                            f"Черновик:\n{seed[:3500]}\n\n"
                            + (
                                f"Рассуждение прошлого прохода:\n{prior_reasoning[:2000]}\n"
                                "Сверь это рассуждение с фактами. Если оно ошиблось, исправь ответ.\n\n"
                                if prior_reasoning
                                else ""
                            )
                            + "Перепиши ответ короче и оставь только то, что есть в фактах."
                        ),
                    },
                ],
                base_url=base_url,
                model=model,
                mode="rag",
                response_mode="fast",
                max_tokens_override=900,
            )
        except Exception:
            row["status"] = "failed"
            row["detail"] = "проверка не прошла, оставляю предыдущий текст"
            yield ("step", _snap(row))
            break
        prior_reasoning = (result.reasoning or "").strip()
        if prior_reasoning:
            thought = steps.add(
                "thought",
                f"Проверка {n}: рассуждение",
                detail=clip_reasoning(prior_reasoning),
                status="done",
                iteration=200 + n,
            )
            yield ("step", _snap(thought))
        text = re.sub(r"^(ответ|проверено)\s*:\s*", "", (result.content or "").strip(), flags=re.I).strip()
        if "не закрываю" in draft and "не закрыв" not in text:
            text = text.rstrip() + "\n\nЗаявку не закрываю. Статус не меняю."
        if _review_acceptable(draft, text, ran):
            accepted = text
            row["status"] = "done"
            row["detail"] = "этот проход держится фактов"
        else:
            row["status"] = "done"
            row["detail"] = "этот проход разошёлся с фактами, беру предыдущий"
        yield ("step", _snap(row))
        if accepted and n >= 2:
            break
        await _beat()
    if accepted and accepted.strip() != draft.strip():
        yield ("reviewed", {"text": accepted})


async def _run_playbook(
    book: Playbook,
    goal: ExecuteGoal,
    *,
    db: AsyncSession,
    documents: list[WikiRagDocument],
    include_corax: bool,
    model: str | None,
    today: date,
    allow_writes: bool = False,
    actor: str = "operator",
    base_url: str | None = None,
) -> AsyncIterator[tuple[str, dict[str, Any] | None]]:
    actions = plan_for(goal, today, allow_writes=allow_writes, wiki=bool(documents))
    steps = _Steps()
    if goal.playbook == "consumables":
        label, _months, _anchor = horizon_for(goal.question, today)
        title = f"Заявка на расходники: {label}"
    else:
        title = goal.trace_title()
    goal_row = steps.add("goal", title, detail=goal.trace_detail())
    yield ("step", _snap(goal_row))
    yield ("progress", {"stage": "goal", "label": title})
    await _beat()

    opened = _open_plans(steps, [(index, action.title, action.detail) for index, action in enumerate(actions, start=1)])
    for row in opened:
        yield ("step", _snap(row))
    await _beat()

    ran: dict[str, _ToolRun] = {}
    recorded: list[tuple[str, str, str, bool, str]] = []
    collected: list[Any] = []
    used: list[str] = []
    failed: tuple[str, str, str] | None = None
    held: list[tuple[int, Action]] = []
    seen_ahead: set[int] = set()
    for index, action in enumerate(actions):
        if index in seen_ahead:
            continue
        row = opened[index]
        if action.skip and failed is None:
            row["status"] = "skipped"
            row["detail"] = action.skip
            yield ("step", _snap(row))
            continue
        if action.hold and failed is None:
            row["status"] = "running"
            yield ("step", _snap(row))
            held.append((index, action))
            continue
        if failed is not None:
            row["status"] = "skipped"
            row["detail"] = "остановлено после ошибки предыдущего шага"
            yield ("step", _snap(row))
            continue
        blocked = bool(action.tool) and action.tool not in {"search_wiki", "survey_wiki", "query_board"} and not include_corax
        if blocked:
            row["status"] = "skipped"
            row["detail"] = "парк CORAX выключен"
            yield ("step", _snap(row))
            recorded.append((action.title, action.tool, "", False, "парк CORAX выключен"))
            continue
        if not action.tool:
            row["status"] = "running"
            yield ("step", _snap(row))
            if action.note:
                note = steps.add("observe", action.title, detail=action.note, iteration=index + 1)
                yield ("step", _snap(note))
            row["status"] = "done"
            yield ("step", _snap(row))
            continue
        ticket_run = ran.get("get_ticket")
        if (
            action.tool in {"search_printers", "search_warehouse"}
            and ticket_run is not None
            and not _facts_useful("get_ticket", ticket_run.facts)
        ):
            row["status"] = "skipped"
            row["detail"] = "заявка в снимке не найдена, склад и принтеры не читаю"
            yield ("step", _snap(row))
            continue
        nxt = actions[index + 1] if index + 1 < len(actions) else None
        paired = (
            nxt is not None
            and bool(nxt.tool)
            and not nxt.skip
            and {action.tool, nxt.tool} == {"search_printers", "search_warehouse"}
        )
        batch = [action, nxt] if paired else [action]
        calls = [
            _one_tool(
                steps,
                name=item.tool,
                title=item.title,
                detail=item.detail,
                args=item.args,
                db=db,
                documents=documents,
                question=item.question or goal.question,
                include_corax=include_corax or item.tool in {"search_wiki", "survey_wiki", "query_board"},
                iteration=index + offset + 1,
                with_plan=False,
            )
            for offset, item in enumerate(batch)
        ]
        if len(calls) == 2:
            finished = list(await asyncio.gather(*calls))
        else:
            finished = [await calls[0]]
        for offset, (item, done) in enumerate(zip(batch, finished)):
            plan_row = opened[index + offset]
            plan_row["status"] = "running"
            yield ("step", _snap(plan_row))
            for ev in done.events:
                yield ev
            used.append(item.tool)
            ran[item.tool] = done
            recorded.append((item.title, item.tool, done.facts, done.ok, _filter_label(item.args)))
            collected.extend(done.sources)
            plan_row["status"] = "done" if done.ok else "failed"
            yield ("step", _snap(plan_row))
            if not done.ok and failed is None:
                failed = (item.title, item.tool, done.error_type or "Exception")
        if paired:
            seen_ahead.add(index + 1)
        await _beat()

    blocked_reason = ""
    computer = ran.get("get_computer")
    if (
        failed is None
        and goal.hostname
        and computer is not None
        and not _facts_useful("get_computer", computer.facts)
        and "search_computers" not in used
    ):
        spare = await _one_tool(
            steps,
            name="search_computers",
            title="Ищу карточку компьютера ещё раз",
            detail=goal.hostname,
            args={"query": goal.hostname, "limit": 5},
            db=db,
            documents=documents,
            question=goal.hostname,
            include_corax=include_corax,
            iteration=len(actions) + 1,
            with_plan=True,
        )
        for ev in spare.events:
            yield ev
        used.append("search_computers")
        recorded.append(("Ищу карточку компьютера ещё раз", "search_computers", spare.facts, spare.ok, goal.hostname))
        collected.extend(spare.sources)
        if spare.ok and goal.hostname in (spare.facts or ""):
            ran["get_computer"] = spare
        else:
            blocked_reason = "карточка компьютера не найдена"

    acceptance = build_acceptance(goal, recorded)
    acceptance["predicate_id"] = book.predicate_id
    acceptance["evidence"]["prohibitions"] = list(book.forbidden)
    if failed is not None:
        acceptance["passed"] = False
        acceptance["evidence"]["error"] = {"step": failed[0], "tool": failed[1], "type": failed[2]}
    if blocked_reason:
        acceptance["passed"] = False
        acceptance["evidence"]["blocked_reason"] = blocked_reason
    elif acceptance["evidence"].get("blocked_reason"):
        blocked_reason = str(acceptance["evidence"]["blocked_reason"])
    with_file = output_preference(goal.question) != "summary" and failed is None and acceptance["passed"]
    resolution: dict[str, Any] | None = None
    if failed is not None:
        draft = render_tool_error(acceptance, step_title=failed[0], tool=failed[1], error_type=failed[2])
        answer_title = "Не хватает данных"
    elif acceptance["passed"]:
        draft, resolution = _render_success(goal, ran, today=today, with_file=with_file)
        anchor = verify_draft_anchors(draft, ran)
        if anchor:
            acceptance["passed"] = False
            acceptance["evidence"]["blocked_reason"] = anchor
            resolution = None
            with_file = False
            draft = render_gap(goal.question, acceptance)
            answer_title = "Не хватает данных"
        else:
            answer_title = book.success_title
    else:
        draft = render_gap(goal.question, acceptance)
        answer_title = "Не хватает данных"
    if held and failed is None and allow_writes and acceptance["passed"]:
        note_body = (resolution or {}).get("summary") or "Черновик. Статус не меняю."
        for index, action in held:
            row = opened[index]
            done = await _one_tool(
                steps,
                name="append_ticket_note",
                title=action.title,
                detail=action.detail,
                args={"ticket_id": goal.ticket_id, "body": note_body},
                db=db,
                documents=documents,
                question=goal.ticket_id,
                include_corax=include_corax,
                iteration=index + 1,
                with_plan=False,
                allow_writes=True,
            )
            for ev in done.events:
                yield ev
            used.append("append_ticket_note")
            row["status"] = "done" if done.ok else "failed"
            yield ("step", _snap(row))
            if not done.ok:
                failed = (action.title, "append_ticket_note", done.error_type or "Exception")
                acceptance["passed"] = False
                acceptance["evidence"]["error"] = {"step": failed[0], "tool": failed[1], "type": failed[2]}
                draft = render_tool_error(acceptance, step_title=failed[0], tool=failed[1], error_type=failed[2])
                resolution = None
                answer_title = "Не хватает данных"
    lm_base = (base_url or "").strip()
    if lm_base and failed is None and acceptance["passed"] and draft.strip():
        try:
            async for kind, payload in _review_draft(
                question=goal.question,
                draft=draft,
                ran=ran,
                base_url=lm_base,
                model=model,
                steps=steps,
            ):
                if kind == "reviewed" and isinstance(payload, dict):
                    replacement = str(payload.get("text") or "").strip()
                    if replacement:
                        draft = replacement
                else:
                    yield (kind, payload)
        except Exception:
            row = steps.add(
                "critique",
                "Проверка не прошла, оставляю ответ по фактам",
                status="failed",
                iteration=100,
            )
            yield ("step", _snap(row))
    if resolution is not None:
        acceptance["evidence"]["steps"] = resolution["steps"]
        acceptance["evidence"]["proposed_transition"] = resolution["proposed_transition"]
        acceptance["evidence"]["operator_must_confirm"] = True
    critique = steps.add(
        "critique",
        "Сверка сошлась" if acceptance["passed"] else "Сверки не хватило",
        detail=answer_title,
        iteration=len(actions),
    )
    yield ("step", _snap(critique))
    ans = steps.add("answer", answer_title, status="done", iteration=len(actions))
    yield ("step", _snap(ans))
    file_payload = _order_file(goal, ran, today) if with_file and failed is None else None
    public_draft = _public_draft(resolution, draft)
    await _record_run(
        db,
        actor=actor,
        playbook=book.id,
        tools=used,
        passed=bool(acceptance.get("passed")),
        draft_hash=str(public_draft.get("draft_hash") or ""),
        as_of=today.isoformat(),
    )
    chunk = max(32, len(draft) // 28) if draft else 32
    for i in range(0, len(draft), chunk):
        yield ("delta", {"text": draft[i : i + chunk], "model": model})
    yield (
        "done",
        _done(
            draft,
            model,
            used,
            steps,
            focus=book.id,
            goal=goal.to_dict(title=title),
            acceptance=acceptance,
            sources=_public_sources(collected),
            file=file_payload,
            draft=public_draft,
        ),
    )


async def iter_execute_agent(
    *,
    db: AsyncSession,
    question: str,
    documents: list[WikiRagDocument],
    history: list[dict[str, str]] | None = None,
    include_corax: bool = True,
    base_url: str | None = None,
    model: str | None = None,
    response_mode: str = "fast",
    system_prompt: str | None = None,
    today: date | None = None,
    allow_writes: bool = False,
    actor: str = "operator",
    agent_state: dict[str, Any] | None = None,
) -> AsyncIterator[tuple[str, dict[str, Any] | None]]:
    """Agent mode: the playbook reads the park and, when the library has files, the wiki. A local model rechecks the draft only if a base URL was passed."""
    del response_mode, system_prompt
    q = resolve_execute_question((question or "").strip(), history, agent_state)
    aim = build_execute_goal(q)
    book = PLAYBOOKS[aim.playbook]
    async for ev in _run_playbook(
        book,
        aim,
        db=db,
        documents=documents,
        include_corax=include_corax,
        model=model,
        today=today or datetime.now().date(),
        allow_writes=bool(allow_writes),
        actor=actor,
        base_url=base_url,
    ):
        yield ev


async def collect_execute_agent(
    *,
    db: AsyncSession,
    question: str,
    documents: list[WikiRagDocument],
    history: list[dict[str, str]] | None = None,
    include_corax: bool = True,
    base_url: str | None = None,
    model: str | None = None,
    response_mode: str = "fast",
    system_prompt: str | None = None,
    on_progress: ProgressCb | None = None,
    today: date | None = None,
    allow_writes: bool = False,
    actor: str = "operator",
    agent_state: dict[str, Any] | None = None,
) -> Any:
    from app.wikirag_agent import AgentResult

    content = ""
    done: dict[str, Any] = {}
    async for kind, payload in iter_execute_agent(
        db=db,
        question=question,
        documents=documents,
        history=history,
        include_corax=include_corax,
        base_url=base_url,
        model=model,
        response_mode=response_mode,
        system_prompt=system_prompt,
        today=today,
        allow_writes=allow_writes,
        actor=actor,
        agent_state=agent_state,
    ):
        if kind == "step" and on_progress and isinstance(payload, dict):
            maybe = on_progress(
                {
                    "stage": payload.get("kind") or "step",
                    "label": payload.get("title") or "",
                    "detail": payload.get("detail") or "",
                    "iteration": payload.get("iteration") or 0,
                }
            )
            if maybe is not None and hasattr(maybe, "__await__"):
                await maybe  # type: ignore[misc]
        if kind == "done" and isinstance(payload, dict):
            done = payload
            content = str(payload.get("content") or "")
    return AgentResult(
        content=content,
        model=done.get("model") or model,
        tools_used=list(done.get("tools_used") or []),
        sources=list(done.get("sources") or []),
        rounds=int(done.get("rounds") or 0),
        path=str(done.get("path") or "execute"),
        stats={
            "focus": done.get("focus"),
            "goal": done.get("goal"),
            "trace": done.get("trace") or [],
            "acceptance": done.get("acceptance"),
            "complete": done.get("complete"),
            "file": done.get("file"),
            "draft": done.get("draft"),
            "session": done.get("session"),
        },
    )
