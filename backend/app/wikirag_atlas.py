"""One knowledge atlas: graph for the map, markdown for export.

The board, documents, tickets, and park render into a single markdown file.
The same file becomes a Word document. The model does not edit it.
"""

from __future__ import annotations

import io
import zipfile
from typing import Any
from xml.sax.saxutils import escape

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import WikiRagDocument
from app.wikirag_board import SECTIONS, _canon, board_payload, rebuild_board, sync_park

SECTION_TITLES = {
    "summary": "Сводка",
    "departments": "Подразделения",
    "hosts": "Хосты",
    "tickets": "Заявки",
    "services": "Сервисы",
    "network": "Сеть",
    "storage": "Хранилища",
    "external": "Внешние контуры",
    "changelog": "Журнал изменений",
    "conflicts": "Конфликты",
    "retired": "Архив",
    "aliases": "Алиасы",
    "sources": "Источники",
    "documents": "Документы",
}


def render_markdown(payload: dict[str, Any]) -> str:
    counts = payload.get("counts") or {}
    lines = [
        "# Карта знаний CORAX",
        "",
        f"- Сборка: {payload.get('built_at') or '—'}",
        f"- Сущностей: {counts.get('entities', 0)}",
        f"- Активных: {counts.get('active', 0)}",
        f"- С историей: {counts.get('changed', 0)}",
        f"- Конфликтов: {counts.get('conflicts', 0)}",
        f"- Источников: {counts.get('sources', 0)}",
        f"- Документов: {counts.get('documents', 0)}",
        f"- Заявок: {counts.get('tickets', 0)}",
        "",
        "Легенда: active, changed, stale/retired, conflict. "
        "tier-1 парк, tier-2 отчёт, tier-3 заметка.",
        "",
    ]
    mermaid = str(payload.get("mermaid") or "").strip()
    if mermaid:
        lines.extend(["## Карта", "", "```mermaid", mermaid, "```", ""])
    columns = {row.get("id"): row.get("cards") or [] for row in payload.get("columns") or []}
    docs = payload.get("documents") or []
    if docs:
        lines.extend(["## Документы", ""])
        for doc in docs:
            name = doc.get("filename") or f"doc {doc.get('id')}"
            lines.append(
                f"- **{name}** — {doc.get('index_status') or '—'} · чанков {doc.get('chunk_count') or 0} · doc_id {doc.get('id')}"
            )
        lines.append("")
    for key in SECTIONS:
        cards = columns.get(key) or []
        lines.extend([f"## {SECTION_TITLES.get(key, key)}", ""])
        if not cards:
            lines.extend(["Пока пусто.", ""])
            continue
        for card in cards:
            title = card.get("title") or card.get("id")
            detail = card.get("detail") or ""
            status = card.get("status") or ""
            doc_id = card.get("doc_id")
            line = f"- **{title}**"
            if status:
                line += f" · {status}"
            if detail:
                line += f" — {detail}"
            if doc_id:
                line += f" · doc_id {doc_id}"
            if card.get("last_change"):
                line += f" · {card['last_change']}"
            lines.append(line)
        lines.append("")
    return "\n".join(lines).strip() + "\n"


def markdown_to_docx(markdown: str) -> bytes:
    paragraphs: list[str] = []
    for raw in (markdown or "").splitlines():
        line = raw.rstrip()
        if line.startswith("```"):
            continue
        bold = False
        text = line
        if line.startswith("# "):
            bold = True
            text = line[2:]
        elif line.startswith("## "):
            bold = True
            text = line[3:]
        elif line.startswith("- "):
            text = "• " + line[2:].replace("**", "")
        run = f"<w:r>{'<w:rPr><w:b/></w:rPr>' if bold else ''}<w:t xml:space=\"preserve\">{escape(text)}</w:t></w:r>"
        paragraphs.append(f"<w:p>{run}</w:p>")
    body = "".join(paragraphs) or "<w:p><w:r><w:t></w:t></w:r></w:p>"
    document = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"<w:body>{body}<w:sectPr/></w:body></w:document>"
    )
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        "</Types>"
    )
    rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        'Target="word/document.xml"/>'
        "</Relationships>"
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", content_types)
        archive.writestr("_rels/.rels", rels)
        archive.writestr("word/document.xml", document)
    return buffer.getvalue()


def _graph(payload: dict[str, Any], documents: list[dict[str, Any]], links: list[dict[str, str]]) -> dict[str, Any]:
    nodes: list[dict[str, Any]] = []
    edges: list[dict[str, str]] = []
    for doc in documents:
        nodes.append(
            {
                "id": f"d:{doc['id']}",
                "title": doc.get("filename") or f"doc {doc['id']}",
                "kind": "document",
                "section": "documents",
                "group": doc.get("group") or "",
                "status": doc.get("index_status") or "",
                "detail": f"чанков {doc.get('chunk_count') or 0}",
                "doc_id": doc["id"],
                "fields": {
                    "status": str(doc.get("index_status") or ""),
                    "chunks": str(doc.get("chunk_count") or 0),
                },
            }
        )
    columns = {row.get("id"): row.get("cards") or [] for row in payload.get("columns") or []}
    for key in SECTIONS:
        if key in {"summary", "sources"}:
            continue
        for card in (columns.get(key) or [])[:36]:
            nodes.append(
                {
                    "id": card.get("id"),
                    "title": card.get("title") or card.get("id"),
                    "kind": card.get("kind") or key,
                    "section": key,
                    "group": key,
                    "status": card.get("status") or "active",
                    "detail": card.get("detail") or "",
                    "doc_id": card.get("doc_id"),
                    "fields": card.get("fields") or {},
                    "last_change": card.get("last_change") or "",
                }
            )
            doc_id = card.get("doc_id")
            if isinstance(doc_id, int) and doc_id > 0:
                edges.append({"source": f"d:{doc_id}", "target": str(card.get("id")), "label": "факт"})
            host = (card.get("fields") or {}).get("host")
            if host:
                edges.append({"source": str(card.get("id")), "target": _canon("host", str(host)), "label": "хост"})
    for link in links:
        edges.append({"source": link.get("source") or "", "target": link.get("target") or "", "label": "ссылка"})
    return {"nodes": nodes, "edges": [edge for edge in edges if edge.get("source") and edge.get("target")]}


async def atlas_payload(db: AsyncSession) -> dict[str, Any]:
    payload = await board_payload(db)
    if not payload.get("counts", {}).get("entities"):
        await rebuild_board(db)
        payload = await board_payload(db)
    else:
        await sync_park(db)
        payload = await board_payload(db)
    docs = (await db.execute(select(WikiRagDocument).order_by(WikiRagDocument.original_filename))).scalars().all()
    documents = []
    for doc in docs:
        name = doc.original_filename or f"doc {doc.id}"
        group = ""
        if "/" in name.replace("\\", "/"):
            group = name.replace("\\", "/").rsplit("/", 1)[0]
        documents.append(
            {
                "id": doc.id,
                "filename": name,
                "index_status": doc.index_status,
                "chunk_count": doc.chunk_count,
                "group": group,
            }
        )
    tickets = 0
    for column in payload.get("columns") or []:
        if column.get("id") == "tickets":
            tickets = len(column.get("cards") or [])
    payload["documents"] = documents
    payload["counts"] = {
        **(payload.get("counts") or {}),
        "documents": len(documents),
        "tickets": tickets,
    }
    payload["markdown"] = render_markdown(payload)
    payload["graph"] = _graph(payload, documents, [])
    return payload
