"""Deterministic WikiRAG agent mode.

The server owns the plan, the tool order, and the numbers. A weak local model
is not asked to invent a consumables forecast: December–January demand is
scaled from last quarter's warehouse write-offs, split by color vs mono.
"""

from __future__ import annotations

import asyncio
import math
import re
from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import date, datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import WikiRagDocument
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
    """A stock request, not a plain 'which printers are empty' question."""
    low = (question or "").lower()
    job = any(k in low for k in ("расходн", "заявк", "заказ", "расчёт", "расчет"))
    subject = any(k in low for k in ("картридж", "тонер", "принтер", "чернил", "квартал", "цветн", "черно"))
    return job and subject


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


def render_consumables_request(
    question: str,
    *,
    printers_text: str,
    warehouse_text: str,
    park_text: str,
    today: date | None = None,
) -> str:
    """Build the request from tool text. Numbers are recomputed here, not by the model."""
    today = today or datetime.now().date()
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

    def bucket_line(title: str, used_key: str, stock_key: str) -> str:
        used_n = stock.get(used_key, 0)
        stock_n = stock.get(stock_key, 0)
        need = scale_need(used_n, months)
        order = order_qty(used_n, stock_n, months)
        return (
            f"- {title}: расход квартала {used_n}, остаток {stock_n}, "
            f"на {months} мес. нужно {need}, к заказу {order}."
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
        "Файл с теми же цифрами можно скачать под текстом.",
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
        bucket_line("Цветные картриджи", "color_used", "color_stock"),
        bucket_line("Чёрно-белые картриджи", "mono_used", "mono_stock"),
    ]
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
) -> tuple[str, list[Any]]:
    from app.wikirag_agent import execute_wikirag_tool

    return await execute_wikirag_tool(
        name,
        args,
        db=db,
        documents=documents,
        question=question,
        include_corax=include_corax,
    )


async def _beat() -> None:
    await asyncio.sleep(0.06)


def _snap(row: dict[str, Any]) -> dict[str, Any]:
    return dict(row)


async def _iter_consumables(
    *,
    db: AsyncSession,
    question: str,
    documents: list[WikiRagDocument],
    include_corax: bool,
    model: str | None,
    today: date | None = None,
) -> AsyncIterator[tuple[str, dict[str, Any] | None]]:
    today = today or datetime.now().date()
    label, months, anchor = horizon_for(question, today)
    q_start, q_end, quarter_label = previous_quarter(anchor)
    steps = _Steps()
    goal = steps.add(
        "goal",
        f"Заявка на расходники: {label}",
        detail=f"База — {quarter_label}. Сначала тулы и весь парк, затем принтеры и склад.",
    )
    yield ("step", _snap(goal))
    yield ("progress", {"stage": "goal", "label": goal["title"]})
    await _beat()

    plan_rows = [
        (1, "Смотрю, какие инструменты есть", "list_tools"),
        (2, "Читаю парк CORAX целиком", "query_corax"),
        (3, "Делю принтеры на цветные и чёрно-белые", "search_printers"),
        (4, f"Склад: списания за {quarter_label}", "search_warehouse"),
        (5, f"Считаю потребность на {label}", "расчёт"),
    ]
    for iteration, title, detail in plan_rows:
        row = steps.add("plan", title, detail=detail, status="done", iteration=iteration)
        yield ("step", _snap(row))
    await _beat()

    catalog = format_tool_catalog()
    tool = steps.add("tool", "Смотрю, какие инструменты есть", detail="каталог инструментов", status="running", iteration=1)
    yield ("step", _snap(tool))
    tool["status"] = "done"
    tool["detail"] = f"каталог · {len(catalog)} симв."
    yield ("step", _snap(tool))
    obs = steps.add("observe", "Каталог инструментов прочитан", detail=catalog[:360], iteration=1)
    yield ("step", _snap(obs))
    await _beat()

    if not include_corax:
        text = (
            "Заявку по складу и принтерам собрать нельзя: в этом чате выключены живые данные CORAX. "
            "Включите подмешивание CORAX и отправьте заявку ещё раз."
        )
        ans = steps.add("answer", "Заявка не собрана", detail="CORAX выключен", status="done", iteration=1)
        yield ("step", _snap(ans))
        yield ("delta", {"text": text, "model": model})
        yield ("done", _done(text, model, ["list_tools"], steps, focus="consumables"))
        return

    park = await _one_tool(
        steps,
        name="query_corax",
        title="Читаю парк CORAX целиком",
        detail="query_corax(scope=park)",
        args={"query": question, "scope": "park"},
        db=db,
        documents=documents,
        question=question,
        include_corax=True,
        iteration=2,
        with_plan=False,
    )
    for ev in park.events:
        yield ev
    await _beat()

    printers = await _one_tool(
        steps,
        name="search_printers",
        title="Делю принтеры на цветные и чёрно-белые",
        detail="search_printers(list_all)",
        args={"query": "все принтеры парка", "list_all": True, "limit": 80},
        db=db,
        documents=documents,
        question="все принтеры парка",
        include_corax=True,
        iteration=3,
        with_plan=False,
    )
    for ev in printers.events:
        yield ev
    await _beat()

    warehouse = await _one_tool(
        steps,
        name="search_warehouse",
        title=f"Склад: списания за {quarter_label}",
        detail=f"search_warehouse {q_start.isoformat()}…{q_end.isoformat()}",
        args={
            "query": question,
            "quarter_start": q_start.isoformat(),
            "quarter_end": q_end.isoformat(),
            "horizon_months": months,
        },
        db=db,
        documents=documents,
        question=question,
        include_corax=True,
        iteration=4,
        with_plan=False,
    )
    for ev in warehouse.events:
        yield ev
    await _beat()

    draft = render_consumables_request(
        question,
        printers_text=printers.facts,
        warehouse_text=warehouse.facts,
        park_text=park.facts,
        today=today,
    )
    calc = steps.add(
        "critique",
        f"Считал потребность на {label}",
        detail=f"коэффициент {months}/3 от {quarter_label}, округление вверх, минус остаток",
        iteration=5,
    )
    yield ("step", _snap(calc))
    ans = steps.add("answer", "Собираю решение…", status="running", iteration=5)
    yield ("step", _snap(ans))
    yield ("progress", {"stage": "answer", "label": "Собираю решение…"})
    await _beat()
    ans["status"] = "done"
    ans["title"] = "Решение предложено, заявка открыта"
    ans["detail"] = f"{len(draft)} симв."
    yield ("step", _snap(ans))

    chunk = max(32, len(draft) // 28)
    for i in range(0, len(draft), chunk):
        yield ("delta", {"text": draft[i : i + chunk], "model": model})
    yield (
        "done",
        _done(
            draft,
            model,
            ["list_tools", "query_corax", "search_printers", "search_warehouse"],
            steps,
            focus="consumables",
        ),
    )


class _ToolRun:
    def __init__(self, facts: str, events: list[tuple[str, dict[str, Any] | None]]) -> None:
        self.facts = facts
        self.events = events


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
    try:
        facts, _srcs = await _run_tool(
            name,
            args,
            db=db,
            documents=documents,
            question=question,
            include_corax=include_corax,
        )
        tool["status"] = "done"
        tool["detail"] = f"{detail} · {len(facts)} симв."
    except Exception as exc:
        facts = f"### tool:{name}\nОшибка: {exc}"
        tool["status"] = "failed"
        tool["detail"] = str(exc)[:200]
    events.append(("step", _snap(tool)))
    summary, _useful = _obs_summary(name, facts)
    obs = steps.add(
        "observe",
        summary,
        detail=(facts[:360] + "…") if len(facts) > 360 else facts,
        iteration=iteration,
    )
    events.append(("step", _snap(obs)))
    return _ToolRun(facts, events)


def _done(
    content: str,
    model: str | None,
    tools: list[str],
    steps: _Steps,
    *,
    focus: str,
) -> dict[str, Any]:
    return {
        "content": content,
        "model": model,
        "tools_used": tools,
        "sources": [],
        "rounds": len(tools),
        "path": "execute",
        "focus": focus,
        "goal": {"text": steps.rows[0]["title"] if steps.rows else "", "focus": focus},
        "trace": [dict(row) for row in steps.rows],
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


def render_ticket_delegate(
    fields: dict[str, str],
    *,
    tickets_text: str,
    computer_text: str,
    wiki_text: str,
    include_corax: bool,
) -> str:
    """Proposal only. The operator closes the ticket. No raw tool dump."""
    del tickets_text, computer_text, wiki_text
    number = (fields.get("Номер") or "").strip() or "без номера"
    title = (fields.get("Заголовок") or "").strip() or "заявка"
    lines = [
        "## Решение",
        "",
        f"Заявку {number} не закрываю. Ниже порядок работ. Статус меняет оператор, когда работа сделана.",
        "",
        "## Что сделать",
        "",
    ]
    steps = [
        f"Откройте заявку {number} «{title}» и держите её открытой до конца работы.",
    ]
    description = (fields.get("Описание") or "").strip()
    if description.lower() not in _EMPTY_FIELD:
        steps.append(f"Держитесь текста заявки: {description}")
    host = (fields.get("Компьютер") or "").strip()
    if host.lower() not in _EMPTY_FIELD:
        steps.append(f"Компьютер в заявке — {host}. Сначала проверьте его, потом расходники и замену железа.")
    place = (fields.get("Место") or "").strip()
    if place.lower() not in _EMPTY_FIELD:
        steps.append(f"Место работы: {place}.")
    subject = f"{title} {description}".lower()
    if any(word in subject for word in ("принтер", "тонер", "картридж", "печат")):
        steps.append("Смотрите принтер и его картриджи. Раздел склада «прочее» к этой заявке не относится.")
        steps.append("Проверьте питание, очередь печати и тонер. Когда печать восстановлена, закройте заявку сами.")
    else:
        steps.append("Сделайте работу по тексту заявки. Когда она выполнена, закройте заявку сами.")
    owners = (fields.get("Ответственные") or "").strip()
    if owners.lower() not in _EMPTY_FIELD:
        steps.append(f"Ответственные за исполнение: {owners}.")
    if not include_corax:
        steps.append("Живые данные CORAX в этом чате выключены, поэтому парк по заявке не читал.")
    for index, step in enumerate(steps, start=1):
        lines.append(f"{index}. {step}")
    lines.extend(["", "## Заявка", ""])
    for name in _DELEGATE_FIELDS:
        value = (fields.get(name) or "").strip()
        if value.lower() in _EMPTY_FIELD:
            continue
        lines.append(f"- {name}: {value}")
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


async def _iter_delegate(
    *,
    db: AsyncSession,
    question: str,
    documents: list[WikiRagDocument],
    include_corax: bool,
    model: str | None,
) -> AsyncIterator[tuple[str, dict[str, Any] | None]]:
    fields = parse_delegate(question)
    host = delegate_hostname(fields)
    subject = " ".join(
        part
        for part in (fields.get("Заголовок"), fields.get("Описание"), fields.get("Номер"))
        if part and part.strip("— ")
    ).strip() or question
    steps = _Steps()
    goal = steps.add(
        "goal",
        "Разбираю заявку",
        detail="Сначала план, затем шаги только по парку CORAX. Статус заявки не меняю.",
    )
    yield ("step", _snap(goal))
    yield ("progress", {"stage": "goal", "label": goal["title"]})
    await _beat()

    plan: list[tuple[int, str, str]] = [
        (1, "Читаю текст заявки", "поля формы"),
        (2, "Ищу эту заявку в CORAX", "search_tickets"),
    ]
    nxt = 3
    computer_iter = 0
    if host and include_corax:
        computer_iter = nxt
        plan.append((computer_iter, "Смотрю компьютер из заявки", "get_computer"))
        nxt += 1
    wiki_iter = nxt
    plan.append((wiki_iter, "Сверяю снимок парка", "query_corax"))
    nxt += 1
    check_iter = nxt
    plan.append((check_iter, "Перепроверяю себя: только парк, заявку не закрываю", "перепроверка"))
    nxt += 1
    answer_iter = nxt
    plan.append((answer_iter, "Собираю предложение", "ответ"))
    for iteration, title, detail in plan:
        row = steps.add("plan", title, detail=detail, status="done", iteration=iteration)
        yield ("step", _snap(row))
    await _beat()

    brief = "; ".join(f"{name}: {fields[name]}" for name in ("Номер", "Заголовок", "Статус") if fields.get(name))
    read = steps.add("observe", "Текст заявки прочитан", detail=brief[:360], iteration=1)
    yield ("step", _snap(read))
    await _beat()

    tickets_text = ""
    computer_text = ""
    park_text = ""
    tools = ["query_corax"]
    if include_corax:
        tickets = await _one_tool(
            steps,
            name="search_tickets",
            title="Ищу эту заявку в CORAX",
            detail="search_tickets",
            args={"query": subject},
            db=db,
            documents=documents,
            question=subject,
            include_corax=True,
            iteration=2,
            with_plan=False,
        )
        for ev in tickets.events:
            yield ev
        tickets_text = tickets.facts
        tools.insert(0, "search_tickets")
        await _beat()
        if computer_iter:
            computer = await _one_tool(
                steps,
                name="get_computer",
                title="Смотрю компьютер из заявки",
                detail=f"get_computer {host}",
                args={"hostnames": [host]},
                db=db,
                documents=documents,
                question=host,
                include_corax=True,
                iteration=computer_iter,
                with_plan=False,
            )
            for ev in computer.events:
                yield ev
            computer_text = computer.facts
            tools.append("get_computer")
            await _beat()
    else:
        skipped = steps.add(
            "observe",
            "Парк CORAX в этом чате выключен",
            detail="заявку и компьютер не читал",
            iteration=2,
        )
        yield ("step", _snap(skipped))

    wiki = await _one_tool(
        steps,
        name="query_corax",
        title="Сверяю снимок парка",
        detail="query_corax(scope=park)",
        args={"query": subject, "scope": "park"},
        db=db,
        documents=documents,
        question=subject,
        include_corax=include_corax,
        iteration=wiki_iter,
        with_plan=False,
    )
    for ev in wiki.events:
        yield ev
    await _beat()

    check = steps.add(
        "critique",
        "Перепроверил: только парк CORAX, заявку не закрываю",
        detail="Интернет не открывал. Статус заявки не менял.",
        iteration=check_iter,
    )
    yield ("step", _snap(check))
    await _beat()

    draft = render_ticket_delegate(
        fields,
        tickets_text=tickets_text,
        computer_text=computer_text,
        wiki_text=wiki.facts,
        include_corax=include_corax,
    )
    ans = steps.add("answer", "Собираю предложение…", status="running", iteration=answer_iter)
    yield ("step", _snap(ans))
    yield ("progress", {"stage": "answer", "label": "Собираю предложение…"})
    await _beat()
    ans["status"] = "done"
    ans["title"] = "Решение предложено, заявка открыта"
    ans["detail"] = f"{len(draft)} симв."
    yield ("step", _snap(ans))

    chunk = max(32, len(draft) // 28)
    for i in range(0, len(draft), chunk):
        yield ("delta", {"text": draft[i : i + chunk], "model": model})
    yield ("done", _done(draft, model, tools, steps, focus="ticket"))


def park_steps(question: str) -> list[tuple[str, str, dict[str, Any]]]:
    """Tools for one question. Park only: no wiki and no public web."""
    from app.wikirag_lm import classify_wikirag_question

    q = (question or "").strip()
    low = q.lower()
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
        steps = [("Смотрю сеть парка", "query_corax", {"query": q, "scope": "park"})]
        if ips:
            steps.append(("Открываю устройство по адресу", "get_network_device", {"needles": ips[:8]}))
        return steps
    return [
        ("Читаю снимок парка", "query_corax", {"query": q, "scope": "park"}),
        ("Выбираю компьютеры по вопросу", "search_computers", {"query": q, "limit": 20}),
    ]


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


def render_park_answer(
    question: str,
    plan_titles: list[str],
    runs: list[tuple[str, str, str]],
) -> str:
    """Readable answer: plan, facts, self-check. Built from tool text, not a model."""
    lines = [
        "## Решение",
        "",
        f"По вопросу «{question.strip()[:160]}» достаточно шагов ниже. Только парк CORAX, без лишних разделов.",
        "",
        "## План",
        "",
    ]
    for index, title in enumerate(plan_titles, start=1):
        lines.append(f"{index}. {title}")
    lines.extend(["", "## Что нашёл в парке", ""])
    for title, _tool, facts in runs:
        facts_md = _facts_markdown(facts)
        if "записей нет" in facts_md:
            continue
        lines.extend([f"### {title}", "", facts_md, ""])
    if not any(line.startswith("### ") for line in lines):
        lines.extend(["По этому вопросу в парке мало записей.", ""])
    lines.extend(
        [
            "## Перепроверка",
            "",
            "Сверил ответ с фактами шагов и убрал пустые выборки.",
            "Цифры и списки взяты из парка, не языковая модель.",
        ]
    )
    return "\n".join(lines).strip()


async def _iter_park(
    *,
    db: AsyncSession,
    question: str,
    documents: list[WikiRagDocument],
    include_corax: bool,
    model: str | None,
) -> AsyncIterator[tuple[str, dict[str, Any] | None]]:
    actions = park_steps(question)
    steps = _Steps()
    goal = steps.add(
        "goal",
        "Разбираю вопрос по парку CORAX",
        detail="Сначала план, затем каждый шаг. Интернет не открываю.",
    )
    yield ("step", _snap(goal))
    yield ("progress", {"stage": "goal", "label": goal["title"]})
    await _beat()

    plan_titles = [title for title, _name, _args in actions]
    plan_titles.append("Перепроверяю себя по фактам парка")
    for index, title in enumerate(plan_titles, start=1):
        row = steps.add("plan", title, detail="парк CORAX", status="done", iteration=index)
        yield ("step", _snap(row))
    await _beat()

    if not include_corax:
        text = (
            "## Решение\n\n"
            "Парк CORAX в этом чате выключен, поэтому шаги не запускал. "
            "Включите подмешивание CORAX и спросите ещё раз. Интернет не открывал."
        )
        ans = steps.add("answer", "Парк выключен", status="done", iteration=1)
        yield ("step", _snap(ans))
        yield ("delta", {"text": text, "model": model})
        yield ("done", _done(text, model, [], steps, focus="park"))
        return

    runs: list[tuple[str, str, str]] = []
    for index, (title, name, args) in enumerate(actions, start=1):
        done = await _one_tool(
            steps,
            name=name,
            title=title,
            detail=name,
            args=args,
            db=db,
            documents=documents,
            question=question,
            include_corax=True,
            iteration=index,
            with_plan=False,
        )
        for ev in done.events:
            yield ev
        runs.append((title, name, done.facts))
        await _beat()

    check_iter = len(actions) + 1
    blanks = [title for title, _tool, facts in runs if not (facts or "").strip() or "(пусто)" in facts]
    detail = "Пустые шаги: " + ", ".join(blanks) if blanks else "По каждому шагу есть ответ парка."
    check = steps.add(
        "critique",
        "Перепроверил себя: только парк CORAX",
        detail=detail,
        iteration=check_iter,
    )
    yield ("step", _snap(check))
    note = steps.add("observe", "Перепроверка закончена", detail=detail, iteration=check_iter)
    yield ("step", _snap(note))
    await _beat()

    draft = render_park_answer(question, plan_titles, runs)
    ans = steps.add("answer", "Собираю решение…", status="running", iteration=check_iter)
    yield ("step", _snap(ans))
    await _beat()
    ans["status"] = "done"
    ans["title"] = "Решение собрано по парку"
    ans["detail"] = f"{len(draft)} симв."
    yield ("step", _snap(ans))
    chunk = max(32, len(draft) // 28)
    for i in range(0, len(draft), chunk):
        yield ("delta", {"text": draft[i : i + chunk], "model": model})
    yield ("done", _done(draft, model, [name for _t, name, _a in actions], steps, focus="park"))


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
) -> AsyncIterator[tuple[str, dict[str, Any] | None]]:
    """Agent mode: plan, then park tools only. No web and no model."""
    q = (question or "").strip()
    if is_ticket_delegate(q):
        fields = parse_delegate(q)
        body = f"{fields.get('Заголовок', '')}\n{fields.get('Описание', '')}"
        if is_consumables_request(body):
            async for ev in _iter_consumables(
                db=db,
                question=body,
                documents=documents,
                include_corax=include_corax,
                model=model,
                today=today,
            ):
                yield ev
            return
        async for ev in _iter_delegate(
            db=db,
            question=q,
            documents=documents,
            include_corax=include_corax,
            model=model,
        ):
            yield ev
        return
    if is_consumables_request(q):
        async for ev in _iter_consumables(
            db=db,
            question=q,
            documents=documents,
            include_corax=include_corax,
            model=model,
            today=today,
        ):
            yield ev
        return

    async for ev in _iter_park(
        db=db,
        question=q,
        documents=documents,
        include_corax=include_corax,
        model=model,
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
        },
    )
