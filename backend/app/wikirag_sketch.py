"""Block diagram the assistant keeps on the knowledge map.

Park and wiki tools fill the blocks first. The model may add a short note and arrows
when it actually returns text. An empty completion leaves the factual picture in place.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import WikiRagDocument, WikiRagSketch

LANES = ("servers", "network", "printers", "computers", "services")
KINDS = {
    "server": "servers",
    "network": "network",
    "printer": "printers",
    "computer": "computers",
    "service": "services",
}
_MAX_BLOCKS = 24
_MAX_LINKS = 32


def _loads(raw: str | None) -> list[dict[str, Any]]:
    try:
        data = json.loads(raw or "[]")
    except json.JSONDecodeError:
        return []
    if not isinstance(data, list):
        return []
    return [item for item in data if isinstance(item, dict)]


def _slug(raw: str) -> str:
    text = re.sub(r"[^0-9a-zA-Zа-яА-ЯёЁ]+", "-", (raw or "").strip().lower()).strip("-")
    return (text or "block")[:48]


def _clip(value: Any, limit: int) -> str:
    return str(value or "").strip()[:limit]


def board_from_row(row: WikiRagSketch, warning: str = "") -> dict[str, Any]:
    return {
        "title": row.title or "Инфраструктура",
        "note": row.note or "",
        "blocks": _loads(row.blocks_json),
        "links": _loads(row.links_json),
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
        "checked_at": row.checked_at.isoformat() if row.checked_at else None,
        "warning": warning,
    }


async def load_sketch(db: AsyncSession) -> WikiRagSketch:
    row = (await db.execute(select(WikiRagSketch).order_by(WikiRagSketch.id).limit(1))).scalar_one_or_none()
    if row is not None:
        return row
    row = WikiRagSketch(title="Инфраструктура", note="", blocks_json="[]", links_json="[]")
    db.add(row)
    await db.commit()
    await db.refresh(row)
    return row


def _working(row: WikiRagSketch) -> dict[str, Any]:
    return {"title": row.title or "Инфраструктура", "note": row.note or "", "blocks": _loads(row.blocks_json), "links": _loads(row.links_json)}


def _store(row: WikiRagSketch, board: dict[str, Any], *, checked: bool) -> None:
    row.title = _clip(board.get("title") or "Инфраструктура", 160) or "Инфраструктура"
    row.note = _clip(board.get("note"), 800)
    row.blocks_json = json.dumps(board.get("blocks") or [], ensure_ascii=False)
    row.links_json = json.dumps(board.get("links") or [], ensure_ascii=False)
    now = datetime.now(timezone.utc)
    row.updated_at = now
    if checked:
        row.checked_at = now


def put_block(board: dict[str, Any], args: dict[str, Any]) -> str:
    title = _clip(args.get("title"), 80)
    if not title:
        return "Нужно короткое имя блока."
    kind = str(args.get("kind") or "service").strip().lower()
    if kind not in KINDS:
        kind = "service"
    lane = str(args.get("lane") or KINDS[kind]).strip().lower()
    if lane not in LANES:
        lane = KINDS[kind]
    block_id = _slug(str(args.get("id") or title))
    detail = _clip(args.get("detail"), 240)
    blocks: list[dict[str, Any]] = board["blocks"]
    for item in blocks:
        if item.get("id") == block_id:
            item.update({"title": title, "kind": kind, "lane": lane, "detail": detail})
            return f"Обновила блок {block_id}."
    if len(blocks) >= _MAX_BLOCKS:
        return "На схеме уже 24 блока. Сначала убери лишний."
    blocks.append({"id": block_id, "title": title, "kind": kind, "lane": lane, "detail": detail})
    return f"Поставила блок {block_id}."


def put_link(board: dict[str, Any], args: dict[str, Any]) -> str:
    source = _slug(str(args.get("source") or ""))
    target = _slug(str(args.get("target") or ""))
    ids = {item.get("id") for item in board["blocks"]}
    if source not in ids or target not in ids or source == target:
        return "Связь только между блоками, которые уже стоят на схеме."
    label = _clip(args.get("label"), 80)
    links: list[dict[str, Any]] = board["links"]
    for item in links:
        if item.get("source") == source and item.get("target") == target:
            item["label"] = label
            return "Обновила связь."
    if len(links) >= _MAX_LINKS:
        return "Связей уже 32."
    links.append({"source": source, "target": target, "label": label})
    return "Провела связь."


def drop_block(board: dict[str, Any], args: dict[str, Any]) -> str:
    block_id = _slug(str(args.get("id") or ""))
    before = len(board["blocks"])
    board["blocks"] = [item for item in board["blocks"] if item.get("id") != block_id]
    board["links"] = [
        item for item in board["links"] if item.get("source") != block_id and item.get("target") != block_id
    ]
    if len(board["blocks"]) == before:
        return "Такого блока нет."
    return f"Убрала блок {block_id}."


def set_note(board: dict[str, Any], args: dict[str, Any]) -> str:
    board["note"] = _clip(args.get("text"), 800)
    title = _clip(args.get("title"), 160)
    if title:
        board["title"] = title
    return "Записала описание схемы."


_READ_TOOLS = {"search_printers", "search_computers", "query_corax", "search_wiki", "get_network_device"}


def _tool_schema() -> list[dict[str, Any]]:
    def tool(name: str, description: str, properties: dict[str, Any], required: list[str]) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": name,
                "description": description,
                "parameters": {"type": "object", "properties": properties, "required": required},
            },
        }

    text = {"type": "string"}
    return [
        tool(
            "search_printers",
            "Принтеры парка: имя, адрес, тонер.",
            {"query": text, "limit": {"type": "integer"}},
            ["query"],
        ),
        tool(
            "search_computers",
            "Компьютеры и серверы парка.",
            {"query": text, "limit": {"type": "integer"}},
            ["query"],
        ),
        tool(
            "query_corax",
            "Короткая сводка парка.",
            {"query": text, "scope": text},
            ["query"],
        ),
        tool(
            "search_wiki",
            "Фрагменты из векторной базы знаний.",
            {"query": text, "top_k": {"type": "integer"}},
            ["query"],
        ),
        tool(
            "get_network_device",
            "Сетевое устройство по IP или имени.",
            {"needles": {"type": "array", "items": text}},
            [],
        ),
        tool(
            "sketch_put_block",
            "Поставить или обновить блок. kind: server, network, printer, computer, service.",
            {"id": text, "title": text, "kind": text, "lane": text, "detail": text},
            ["title", "kind"],
        ),
        tool(
            "sketch_put_link",
            "Стрелка от блока к блоку. Оба id уже должны быть на схеме.",
            {"source": text, "target": text, "label": text},
            ["source", "target"],
        ),
        tool("sketch_drop", "Убрать блок, которого нет в фактах.", {"id": text}, ["id"]),
        tool(
            "sketch_note",
            "Короткое описание схемы для человека, только по фактам.",
            {"title": text, "text": text},
            ["text"],
        ),
    ]


async def _run_tool(
    name: str,
    args: dict[str, Any],
    *,
    db: AsyncSession,
    documents: list[WikiRagDocument],
    board: dict[str, Any],
) -> str:
    if name == "sketch_put_block":
        return put_block(board, args)
    if name == "sketch_put_link":
        return put_link(board, args)
    if name == "sketch_drop":
        return drop_block(board, args)
    if name == "sketch_note":
        return set_note(board, args)
    if name not in _READ_TOOLS:
        return "Этого инструмента нет."
    from app.wikirag_agent import execute_wikirag_tool

    question = str(args.get("query") or "инфраструктура")
    text, _sources = await execute_wikirag_tool(
        name,
        args,
        db=db,
        documents=documents,
        question=question,
        include_corax=True,
    )
    return (text or "").strip()[:1500] or "Пусто."


_SERVER_RE = re.compile(r"сервер|server|proliant|poweredge|hyper-?v|esxi|\bdl\d{2,4}\b", re.IGNORECASE)


def _field(line: str, name: str) -> str:
    match = re.search(rf"(?:^|[|\s]){re.escape(name)}=", line)
    if not match:
        return ""
    rest = line[match.end() :]
    cut = re.split(r"\s+\|\s+|\s+[A-Za-z_][A-Za-z0-9_]*=", rest, maxsplit=1)[0]
    return cut.strip().strip("-").strip()


def _blocks_from_facts(facts: str) -> list[dict[str, Any]]:
    """Cards the tools already returned. The picture does not wait on the model."""
    blocks: list[dict[str, Any]] = []
    seen: set[str] = set()
    counts = {"server": 0, "computer": 0, "printer": 0, "network": 0}
    limits = {"server": 8, "computer": 8, "printer": 10, "network": 8}

    def add(kind: str, title: str, detail: str) -> None:
        title = title.strip()
        if not title or title in {"—", "-"}:
            return
        if counts.get(kind, 0) >= limits.get(kind, 8):
            return
        block_id = _slug(title)
        if block_id in seen:
            return
        seen.add(block_id)
        counts[kind] = counts.get(kind, 0) + 1
        blocks.append(
            {
                "id": block_id,
                "title": title[:80],
                "kind": kind,
                "lane": KINDS[kind],
                "detail": detail[:240],
            }
        )

    for raw in (facts or "").splitlines():
        line = raw.strip()
        if not line.startswith("-"):
            continue
        if "printer_id=" in line or ("name=" in line and ("toner=" in line or "chroma=" in line)):
            name = _field(line, "name")
            ip = _field(line, "ip")
            toner = _field(line, "toner")
            detail = " · ".join(part for part in (f"IP {ip}" if ip and ip != "—" else "", f"тонер {toner}" if toner else "") if part)
            add("printer", name, detail)
            continue
        if "network_id=" in line:
            host = _field(line, "hostname") or _field(line, "sysName") or _field(line, "ip")
            ip = _field(line, "ip")
            role = _field(line, "role") or _field(line, "type")
            detail = " · ".join(part for part in (role if role and role != "—" else "", f"IP {ip}" if ip and ip != "—" else "") if part)
            add("network", host, detail)
            continue
        host = _field(line, "hostname")
        if not host and re.match(r"^-\s+\S+", line) and " os=" in line:
            host = line.split()[1]
        if not host or host in {"—", "-"}:
            continue
        ip = _field(line, "ip")
        os_name = _field(line, "os")
        detail = " · ".join(part for part in (os_name if os_name and os_name != "—" else "", f"IP {ip}" if ip and ip != "—" else "") if part)
        kind = "server" if _SERVER_RE.search(line) or _SERVER_RE.search(host) else "computer"
        add(kind, host, detail)
    return blocks


def _apply_model_json(board: dict[str, Any], text: str, facts: str) -> None:
    match = re.search(r"\{[\s\S]*\}", text or "")
    if not match:
        return
    try:
        data = json.loads(match.group(0))
    except json.JSONDecodeError:
        return
    if not isinstance(data, dict):
        return
    note = _clip(data.get("note"), 800)
    if note:
        tokens = re.findall(r"[A-Za-z][A-Za-z0-9._-]{2,}", note)
        if all(token.lower() in facts.lower() for token in tokens):
            board["note"] = note
    ids = {item.get("id") for item in board["blocks"]}
    links: list[dict[str, Any]] = []
    for item in data.get("links") or []:
        if not isinstance(item, dict) or len(links) >= _MAX_LINKS:
            continue
        source = _slug(str(item.get("source") or ""))
        target = _slug(str(item.get("target") or ""))
        if source in ids and target in ids and source != target:
            links.append({"source": source, "target": target, "label": _clip(item.get("label"), 80)})
    if links:
        board["links"] = links


async def _read_facts(db: AsyncSession, documents: list[WikiRagDocument]) -> str:
    from app.wikirag_agent import execute_wikirag_tool

    calls = [
        ("search_printers", {"query": "все принтеры парка", "list_all": True, "limit": 12}),
        ("search_computers", {"query": "компьютеры парка", "limit": 16}),
        ("query_corax", {"query": "сетевые устройства коммутаторы"}),
        ("query_corax", {"query": "серверы принтеры сеть", "scope": "park"}),
    ]
    if documents:
        calls.append(("search_wiki", {"query": "серверы принтеры сеть", "top_k": 4}))
    parts: list[str] = []
    for name, args in calls:
        try:
            text, _sources = await execute_wikirag_tool(
                name,
                args,
                db=db,
                documents=documents,
                question=str(args.get("query") or "инфраструктура"),
                include_corax=True,
            )
        except Exception:
            continue
        chunk = (text or "").strip()
        if chunk:
            parts.append(chunk)
    return "\n\n".join(parts)


async def _model_note(
    board: dict[str, Any],
    facts: str,
    *,
    base_url: str,
    model: str | None,
) -> None:
    from app.wikirag_lm import lm_studio_chat_raw

    ids = ", ".join(str(item.get("id")) for item in board["blocks"][:24])
    messages = [
        {
            "role": "system",
            "content": (
                "Ответь одним JSON без пояснений: "
                '{"note":"два предложения по фактам","links":[{"source":"id","target":"id","label":"кратко"}]}. '
                "Связи только между перечисленными id и только если факт это прямо говорит. Иначе links оставь пустым."
            ),
        },
        {
            "role": "user",
            "content": f"Блоки: {ids}\n\nФакты:\n{facts[:3500]}",
        },
    ]
    try:
        result = await lm_studio_chat_raw(
            messages,
            base_url=base_url,
            model=model,
            mode="rag",
            max_tokens_override=500,
        )
    except Exception:
        return
    _apply_model_json(board, result.content or "", facts)


async def assemble_sketch(
    db: AsyncSession,
    *,
    base_url: str | None,
    model: str | None,
    documents: list[WikiRagDocument],
) -> dict[str, Any]:
    row = await load_sketch(db)
    board = _working(row)
    facts = await _read_facts(db, documents)
    seeded = _blocks_from_facts(facts)
    if seeded:
        board["blocks"] = seeded
        board["links"] = []
        counts: dict[str, int] = {}
        for item in seeded:
            counts[item["lane"]] = counts.get(item["lane"], 0) + 1
        lane_ru = {
            "servers": "серверы",
            "network": "сеть",
            "printers": "принтеры",
            "computers": "компьютеры",
            "services": "сервисы",
        }
        bits = [f"{lane_ru.get(lane, lane)} {count}" for lane, count in counts.items()]
        board["note"] = "Схема по снимку парка: " + ", ".join(bits) + "."
        board["title"] = "Инфраструктура"
    lm = (base_url or "").strip()
    if lm and board["blocks"]:
        await _model_note(board, facts, base_url=lm, model=model)
    warning = "" if board["blocks"] else "В снимке парка не нашлось принтеров и компьютеров для схемы."
    _store(row, board, checked=bool(board["blocks"]))
    await db.commit()
    await db.refresh(row)
    return board_from_row(row, warning)
