"""Block diagram the assistant keeps on the knowledge map.

The model reads the park and the vector library, draws blocks and arrows, saves them,
then immediately checks the picture against the same facts and redraws what does not hold.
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


async def _rounds(
    messages: list[dict[str, Any]],
    board: dict[str, Any],
    *,
    rounds: int,
    base_url: str,
    model: str | None,
    db: AsyncSession,
    documents: list[WikiRagDocument],
) -> None:
    from app.wikirag_lm import lm_studio_chat_raw

    tools = _tool_schema()
    for _ in range(rounds):
        result = await lm_studio_chat_raw(
            messages,
            base_url=base_url,
            model=model,
            mode="rag",
            tools=tools,
            max_tokens_override=900,
        )
        if not result.tool_calls:
            note = (result.content or "").strip()
            if note:
                board["note"] = note[:800]
            return
        messages.append(result.raw_message or {"role": "assistant", "content": result.content or ""})
        for call in result.tool_calls[:4]:
            call_args = call.get("arguments") if isinstance(call.get("arguments"), dict) else {}
            text = await _run_tool(
                str(call.get("name") or ""),
                call_args,
                db=db,
                documents=documents,
                board=board,
            )
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": call.get("id") or "call",
                    "name": call.get("name") or "",
                    "content": text,
                }
            )


async def assemble_sketch(
    db: AsyncSession,
    *,
    base_url: str | None,
    model: str | None,
    documents: list[WikiRagDocument],
) -> dict[str, Any]:
    row = await load_sketch(db)
    board = _working(row)
    lm = (base_url or "").strip()
    if not lm:
        return board_from_row(row, "Модель не подключена, схема не менялась.")
    picture = json.dumps({"blocks": board["blocks"], "links": board["links"], "note": board["note"]}, ensure_ascii=False)[:4000]
    system = (
        "Ты ведёшь одну блок-схему инфраструктуры на карте знаний. "
        "Сначала прочитай парк и базу инструментов. "
        "Потом поставь блоки: серверы, сеть, принтеры, компьютеры, сервисы. "
        "Стрелку рисуй только если связь есть в фактах. "
        "Имя, адрес и модель бери дословно из инструментов. Чего нет в фактах — не рисуй. "
        "В конце вызови sketch_note: два-четыре предложения, понятных человеку."
    )
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": system},
        {
            "role": "user",
            "content": (
                "Собери схему. Сейчас на доске:\n"
                f"{picture}\n\n"
                "Посмотри принтеры, компьютеры и сводку парка. Если в библиотеке есть документы, загляни и туда."
            ),
        },
    ]
    warning = ""
    try:
        await _rounds(messages, board, rounds=6, base_url=lm, model=model, db=db, documents=documents)
        messages.append(
            {
                "role": "user",
                "content": (
                    "Сразу перепроверь схему по уже полученным фактам. "
                    "Убери блоки и стрелки, которых в фактах нет. Подписи поправь. "
                    "Потом снова вызови sketch_note."
                ),
            }
        )
        await _rounds(messages, board, rounds=4, base_url=lm, model=model, db=db, documents=documents)
    except Exception as exc:
        warning = str(exc).splitlines()[0][:240]
    _store(row, board, checked=not warning)
    await db.commit()
    await db.refresh(row)
    return board_from_row(row, warning)
