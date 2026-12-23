"""Knowledge board: hard state, then a deterministic view.

Documents and the park write facts. A repeated sha256 changes nothing.
A weaker source does not silently overwrite a stronger one. Equal tiers that
disagree stay in conflicts. Missing park rows become stale, they are not deleted.
The model may extract claims as JSON. It does not edit the board.
"""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    Computer,
    NetworkDevice,
    Printer,
    ServiceRequest,
    WikiRagBoardChange,
    WikiRagBoardConflict,
    WikiRagBoardEntity,
    WikiRagBoardSource,
    WikiRagChunk,
    WikiRagDocument,
)
from app.wikirag_tools import RagSource

log = logging.getLogger(__name__)

SECTIONS = (
    "summary",
    "departments",
    "hosts",
    "tickets",
    "services",
    "network",
    "storage",
    "external",
    "changelog",
    "conflicts",
    "retired",
    "aliases",
    "sources",
)

KIND_SECTION = {
    "host": "hosts",
    "printer": "hosts",
    "department": "departments",
    "service": "services",
    "network": "network",
    "storage": "storage",
    "external": "external",
    "alias": "aliases",
    "ticket": "tickets",
}

_HOST_RE = re.compile(r"\b([a-z][a-z0-9-]{1,30}\d[a-z0-9-]{0,20})\b", re.I)
_IP_RE = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
_OS_RE = re.compile(
    r"\b(Windows(?:\s+\d+)?(?:\s+\w+)?|Debian\s+\d+|Ubuntu\s+\d+(?:\.\d+)?|Astra\s+Linux|RED OS)\b",
    re.I,
)
_DEPT_RE = re.compile(r"\b(отдел[аеу]?\s+[A-Za-zА-Яа-яЁё0-9-]{2,40}|department\s+[A-Za-z0-9-]{2,40})", re.I)
_OWNER_RE = re.compile(r"\b(?:владелец|ответственный|owner)\s*[:\-]\s*([^\n,;]{2,80})", re.I)
_SERVICE_RE = re.compile(
    r"\b(1[CС]|Active Directory|DNS|DHCP|PostgreSQL|MySQL|nginx|IIS|Exchange|Kaspersky|Zabbix)\b",
    re.I,
)
_STORAGE_RE = re.compile(r"\b(NAS|SAN|бэкап|backup|хранилище|MinIO|файловый сервер|S3)\b", re.I)
_EXTERNAL_RE = re.compile(r"\b(SaaS|подрядчик|провайдер|контрагент|API[- ]шлюз)\b", re.I)
_ALIAS_RE = re.compile(
    r"([A-Za-zА-Яа-я0-9._-]{2,40})\s*(?:он же|aka|alias|=)\s*([A-Za-zА-Яа-я0-9._-]{2,40})",
    re.I,
)
_JSON_RE = re.compile(r"\{.*\}", re.S)

_CLAIM_SYSTEM = (
    "Ты экстрактор фактов. Верни только JSON без пояснений. "
    'Схема: {"claims":[{"entity":"host:name","kind":"host|department|service|network|storage|external|alias",'
    '"field":"os|ip|owner|name|role|alias","value":"...","event":"upsert|change|deprecate|link"}]}. '
    "Не выдумывай. Если фактов нет, верни {\"claims\":[]}."
)


def _loads(raw: str | None, fallback: Any) -> Any:
    try:
        data = json.loads(raw or "")
    except json.JSONDecodeError:
        return fallback
    return data if isinstance(data, type(fallback)) else fallback


def _dump(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


def _clip(value: Any, limit: int) -> str:
    return str(value or "").strip()[:limit]


def _canon(kind: str, name: str) -> str:
    slug = re.sub(r"[^0-9a-zA-Zа-яА-ЯёЁ]+", "-", (name or "").strip().lower()).strip("-")
    return f"{kind}:{slug or 'item'}"[:160]


def _mermaid_id(canon_id: str) -> str:
    return re.sub(r"[^0-9A-Za-z_]", "_", canon_id)[:48] or "n"


def source_tier_for(filename: str) -> int:
    low = (filename or "").lower()
    if low.startswith("corax_"):
        return 1
    if any(token in low for token in (".pdf", ".docx", "регламент", "отчет", "отчёт", "report")):
        return 2
    return 3


def _claim(
    *,
    kind: str,
    title: str,
    fields: dict[str, str],
    doc_id: int | None,
    tier: int,
    event: str = "upsert",
) -> dict[str, Any]:
    section = KIND_SECTION.get(kind, "hosts")
    return {
        "canon_id": _canon(kind if kind != "printer" else "printer", title),
        "kind": kind,
        "section": section,
        "title": title,
        "fields": fields,
        "doc_id": doc_id,
        "tier": tier,
        "event": event,
    }


def extract_claims(text: str, *, doc_id: int, tier: int) -> list[dict[str, Any]]:
    """Pull a short list of claims. This is a reader, not a file editor."""
    body = text or ""
    claims: list[dict[str, Any]] = []
    hosts = list(dict.fromkeys(_HOST_RE.findall(body)))[:24]
    ips = list(dict.fromkeys(_IP_RE.findall(body)))[:24]
    os_hits = list(dict.fromkeys(m.group(1).strip() for m in _OS_RE.finditer(body)))[:8]
    for host in hosts:
        fields = {"name": host}
        near = body
        idx = body.lower().find(host.lower())
        if idx >= 0:
            near = body[max(0, idx - 180) : idx + 220]
        ip = _IP_RE.search(near)
        os_name = _OS_RE.search(near)
        owner = _OWNER_RE.search(near)
        if ip:
            fields["ip"] = ip.group(0)
        if os_name:
            fields["os"] = os_name.group(1).strip()
        if owner:
            fields["owner"] = owner.group(1).strip()
        claims.append(_claim(kind="host", title=host, fields=fields, doc_id=doc_id, tier=tier))
        short = host.split(".")[0]
        if short and short.lower() != host.lower():
            claims.append(
                _claim(
                    kind="alias",
                    title=short,
                    fields={"alias": short, "canon": _canon("host", host)},
                    doc_id=doc_id,
                    tier=tier,
                )
            )
    if not hosts and ips:
        for ip in ips[:8]:
            claims.append(_claim(kind="host", title=ip, fields={"ip": ip}, doc_id=doc_id, tier=tier))
    if os_hits and not hosts:
        claims.append(
            _claim(kind="service", title=os_hits[0], fields={"os": os_hits[0]}, doc_id=doc_id, tier=tier)
        )
    for match in _DEPT_RE.finditer(body):
        title = match.group(1).strip()
        claims.append(_claim(kind="department", title=title, fields={"name": title}, doc_id=doc_id, tier=tier))
        if len(claims) > 48:
            break
    for match in _SERVICE_RE.finditer(body):
        title = match.group(1).strip()
        claims.append(_claim(kind="service", title=title, fields={"name": title}, doc_id=doc_id, tier=tier))
    for match in _STORAGE_RE.finditer(body):
        title = match.group(1).strip()
        claims.append(_claim(kind="storage", title=title, fields={"name": title}, doc_id=doc_id, tier=tier))
    for match in _EXTERNAL_RE.finditer(body):
        title = match.group(1).strip()
        claims.append(_claim(kind="external", title=title, fields={"name": title}, doc_id=doc_id, tier=tier))
    for match in _ALIAS_RE.finditer(body):
        left, right = match.group(1).strip(), match.group(2).strip()
        claims.append(
            _claim(
                kind="alias",
                title=left,
                fields={"alias": left, "canon": right},
                doc_id=doc_id,
                tier=tier,
            )
        )
    seen: set[str] = set()
    unique: list[dict[str, Any]] = []
    for claim in claims:
        key = f"{claim['canon_id']}|{json.dumps(claim['fields'], ensure_ascii=False, sort_keys=True)}"
        if key in seen:
            continue
        seen.add(key)
        unique.append(claim)
        if len(unique) >= 48:
            break
    return unique


def claims_from_model_json(raw: str, *, doc_id: int, tier: int) -> list[dict[str, Any]]:
    blob = (raw or "").strip()
    match = _JSON_RE.search(blob)
    if not match:
        return []
    try:
        data = json.loads(match.group(0))
    except json.JSONDecodeError:
        return []
    rows = data.get("claims") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        return []
    out: list[dict[str, Any]] = []
    for item in rows[:40]:
        if not isinstance(item, dict):
            continue
        entity = _clip(item.get("entity") or item.get("title"), 160)
        if not entity:
            continue
        kind = _clip(item.get("kind") or (entity.split(":", 1)[0] if ":" in entity else "host"), 32).lower()
        if kind not in KIND_SECTION:
            kind = "host"
        title = entity.split(":", 1)[-1] if ":" in entity else entity
        field = _clip(item.get("field") or "name", 64)
        value = _clip(item.get("value") or title, 240)
        event = _clip(item.get("event") or "upsert", 16).lower()
        fields = {field: value, "name": title}
        if kind == "alias":
            fields = {"alias": title, "canon": value}
        claim = _claim(kind=kind, title=title, fields=fields, doc_id=doc_id, tier=tier, event=event)
        if ":" in entity:
            claim["canon_id"] = _clip(entity.lower(), 160)
        out.append(claim)
    return out


async def extract_claims_llm(
    text: str,
    *,
    doc_id: int,
    tier: int,
    base_url: str | None,
    model: str | None,
) -> list[dict[str, Any]]:
    from app.wikirag_lm import lm_studio_chat_raw

    body = (text or "").strip()[:6000]
    if not body:
        return []
    try:
        result = await lm_studio_chat_raw(
            [
                {"role": "system", "content": _CLAIM_SYSTEM},
                {"role": "user", "content": body},
            ],
            base_url=base_url,
            model=model,
            mode="rag",
            response_mode="fast",
            max_tokens_override=900,
        )
    except Exception as exc:
        log.warning("wikirag_board_llm_extract_failed", extra={"document_id": doc_id, "error": str(exc)[:300]})
        return []
    return claims_from_model_json(result.content or "", doc_id=doc_id, tier=tier)


async def _entity(db: AsyncSession, canon_id: str) -> WikiRagBoardEntity | None:
    return (
        await db.execute(select(WikiRagBoardEntity).where(WikiRagBoardEntity.canon_id == canon_id))
    ).scalar_one_or_none()


async def _open_conflict(db: AsyncSession, canon_id: str, field: str) -> WikiRagBoardConflict | None:
    return (
        await db.execute(
            select(WikiRagBoardConflict).where(
                WikiRagBoardConflict.canon_id == canon_id,
                WikiRagBoardConflict.field == field,
                WikiRagBoardConflict.status == "open",
            )
        )
    ).scalars().first()


async def apply_claim(db: AsyncSession, claim: dict[str, Any]) -> bool:
    canon_id = _clip(claim.get("canon_id"), 160)
    if not canon_id:
        return False
    fields = claim.get("fields") if isinstance(claim.get("fields"), dict) else {}
    tier = int(claim.get("tier") or 3)
    doc_id = claim.get("doc_id")
    event = str(claim.get("event") or "upsert")
    row = await _entity(db, canon_id)
    if event == "deprecate" and row is not None:
        row.status = "retired"
        return True
    if row is None:
        db.add(
            WikiRagBoardEntity(
                canon_id=canon_id,
                kind=_clip(claim.get("kind") or "host", 32),
                section=_clip(claim.get("section") or "hosts", 32),
                title=_clip(claim.get("title") or canon_id, 255),
                status="active",
                source_tier=tier,
                fields_json=_dump(fields),
                history_json="[]",
                doc_id=int(doc_id) if isinstance(doc_id, int) else None,
            )
        )
        return True

    current = _loads(row.fields_json, {})
    history = _loads(row.history_json, [])
    changed = False
    for key, value in fields.items():
        nxt = _clip(value, 240)
        if not nxt:
            continue
        prev = _clip(current.get(key), 240)
        if prev == nxt:
            continue
        if not prev:
            current[key] = nxt
            changed = True
            continue
        if tier < row.source_tier:
            current[key] = nxt
            row.source_tier = tier
            changed = True
        elif tier > row.source_tier:
            continue
        else:
            existing = await _open_conflict(db, canon_id, _clip(key, 64))
            if existing is None:
                db.add(
                    WikiRagBoardConflict(
                        canon_id=canon_id,
                        field=_clip(key, 64),
                        variants_json=_dump(
                            [
                                {"value": prev, "doc_id": row.doc_id, "tier": row.source_tier},
                                {"value": nxt, "doc_id": doc_id, "tier": tier},
                            ]
                        ),
                        status="open",
                    )
                )
            row.status = "conflict"
            changed = True
            continue
        history.append(
            {
                "field": key,
                "from": prev,
                "to": nxt,
                "doc_id": doc_id,
                "at": datetime.now(timezone.utc).isoformat(),
            }
        )
        db.add(
            WikiRagBoardChange(
                canon_id=canon_id,
                field=_clip(key, 64),
                before=prev,
                after=nxt,
                doc_id=int(doc_id) if isinstance(doc_id, int) else None,
            )
        )
        row.status = "changed"
    if changed:
        row.fields_json = _dump(current)
        row.history_json = _dump(history[-20:])
        if isinstance(doc_id, int):
            row.doc_id = doc_id
        row.title = _clip(claim.get("title") or row.title, 255)
    return changed


async def ingest_document(
    db: AsyncSession,
    doc: WikiRagDocument,
    text: str,
    *,
    force: bool = False,
    use_llm: bool = False,
    lm_base: str | None = None,
    lm_model: str | None = None,
) -> int:
    digest = (doc.content_hash or "").strip()
    existing = (
        await db.execute(select(WikiRagBoardSource).where(WikiRagBoardSource.doc_id == doc.id))
    ).scalar_one_or_none()
    if existing and digest and existing.sha256 == digest and not force:
        return 0
    tier = source_tier_for(doc.original_filename or "")
    claims = extract_claims(text, doc_id=doc.id, tier=tier)
    if use_llm:
        claims.extend(
            await extract_claims_llm(text, doc_id=doc.id, tier=tier, base_url=lm_base, model=lm_model)
        )
    accepted = 0
    for claim in claims:
        if await apply_claim(db, claim):
            accepted += 1
    if existing is None:
        db.add(
            WikiRagBoardSource(
                doc_id=doc.id,
                filename=doc.original_filename or "",
                sha256=digest,
                source_tier=tier,
                facts_accepted=accepted,
                uploaded_at=doc.created_at,
            )
        )
    else:
        existing.filename = doc.original_filename or ""
        existing.sha256 = digest
        existing.source_tier = tier
        existing.facts_accepted = accepted
    await db.commit()
    return accepted


async def ingest_document_id(
    db: AsyncSession,
    doc_id: int,
    *,
    force: bool = False,
    use_llm: bool = False,
    lm_base: str | None = None,
    lm_model: str | None = None,
) -> int:
    doc = await db.get(WikiRagDocument, doc_id)
    if doc is None:
        return 0
    chunks = (
        await db.execute(
            select(WikiRagChunk.content)
            .where(WikiRagChunk.document_id == doc_id)
            .order_by(WikiRagChunk.chunk_index)
            .limit(80)
        )
    ).scalars().all()
    return await ingest_document(
        db,
        doc,
        "\n".join(str(item or "") for item in chunks),
        force=force,
        use_llm=use_llm,
        lm_base=lm_base,
        lm_model=lm_model,
    )


async def sync_park(db: AsyncSession) -> None:
    seen: set[str] = set()
    locations: dict[str, list[str]] = {}
    computers = (await db.execute(select(Computer).order_by(Computer.hostname).limit(400))).scalars().all()
    for pc in computers:
        canon = _canon("host", pc.hostname)
        seen.add(canon)
        loc = (pc.location or "").strip()
        if loc:
            locations.setdefault(loc, []).append(pc.hostname)
        await apply_claim(
            db,
            {
                "canon_id": canon,
                "kind": "host",
                "section": "hosts",
                "title": pc.hostname,
                "tier": 1,
                "doc_id": None,
                "fields": {
                    "os": pc.os_name or "",
                    "ip": pc.ip_address or "",
                    "cpu": pc.cpu or "",
                    "ram": f"{pc.ram_gb:g} ГБ" if pc.ram_gb else "",
                    "gpu": pc.gpu_name or "",
                    "location": loc,
                    "role": "computer",
                },
            },
        )
        short = (pc.hostname or "").split(".")[0]
        if short and short.lower() != (pc.hostname or "").lower():
            alias_id = _canon("alias", short)
            seen.add(alias_id)
            await apply_claim(
                db,
                {
                    "canon_id": alias_id,
                    "kind": "alias",
                    "section": "aliases",
                    "title": short,
                    "tier": 1,
                    "fields": {"alias": short, "canon": canon},
                },
            )
        if pc.ip_address:
            alias_id = _canon("alias", pc.ip_address)
            seen.add(alias_id)
            await apply_claim(
                db,
                {
                    "canon_id": alias_id,
                    "kind": "alias",
                    "section": "aliases",
                    "title": pc.ip_address,
                    "tier": 1,
                    "fields": {"alias": pc.ip_address, "canon": canon},
                },
            )
    for loc, hosts in locations.items():
        canon = _canon("dept", loc)
        seen.add(canon)
        await apply_claim(
            db,
            {
                "canon_id": canon,
                "kind": "department",
                "section": "departments",
                "title": loc,
                "tier": 1,
                "fields": {"name": loc, "hosts": ", ".join(hosts[:12]), "role": "location"},
            },
        )
    printers = (await db.execute(select(Printer).order_by(Printer.name).limit(200))).scalars().all()
    for printer in printers:
        canon = _canon("printer", printer.name)
        seen.add(canon)
        await apply_claim(
            db,
            {
                "canon_id": canon,
                "kind": "printer",
                "section": "hosts",
                "title": printer.name,
                "tier": 1,
                "fields": {"ip": printer.ip_address or "", "location": printer.location or "", "role": "printer"},
            },
        )
    devices = (await db.execute(select(NetworkDevice).order_by(NetworkDevice.ip_address).limit(200))).scalars().all()
    for device in devices:
        title = device.hostname or device.sys_name or device.ip_address
        canon = _canon("net", title)
        seen.add(canon)
        await apply_claim(
            db,
            {
                "canon_id": canon,
                "kind": "network",
                "section": "network",
                "title": title,
                "tier": 1,
                "fields": {
                    "ip": device.ip_address or "",
                    "role": device.device_type or "",
                    "location": device.location or "",
                },
            },
        )
    computers_by_id = {pc.id: pc.hostname for pc in computers}
    tickets = (
        await db.execute(select(ServiceRequest).order_by(ServiceRequest.id.desc()).limit(120))
    ).scalars().all()
    for ticket in tickets:
        canon = f"ticket:{ticket.id}"
        seen.add(canon)
        host = computers_by_id.get(ticket.computer_id) if ticket.computer_id else ""
        closed = (ticket.status or "").lower() in {"closed", "done", "resolved", "cancelled"}
        await apply_claim(
            db,
            {
                "canon_id": canon,
                "kind": "ticket",
                "section": "tickets",
                "title": f"#{ticket.ticket_no or ticket.id} {ticket.title}".strip(),
                "tier": 1,
                "event": "deprecate" if closed else "upsert",
                "fields": {
                    "status": ticket.status or "",
                    "priority": ticket.priority or "",
                    "category": ticket.category or "",
                    "location": ticket.location or "",
                    "host": host or "",
                    "requester": ticket.requester_name or "",
                },
            },
        )
        row = await _entity(db, canon)
        if row is not None:
            if closed:
                row.status = "retired"
            elif row.status == "retired":
                row.status = "active"
    rows = (await db.execute(select(WikiRagBoardEntity).where(WikiRagBoardEntity.source_tier == 1))).scalars().all()
    for row in rows:
        if row.canon_id not in seen and row.status != "retired":
            row.status = "stale"
    await db.commit()


def _card(row: WikiRagBoardEntity) -> dict[str, Any]:
    fields = _loads(row.fields_json, {})
    bits = [f"{key}: {value}" for key, value in fields.items() if str(value).strip()][:6]
    history = _loads(row.history_json, [])
    last = history[-1] if history else None
    return {
        "id": row.canon_id,
        "title": row.title,
        "kind": row.kind,
        "section": row.section,
        "status": row.status,
        "tier": row.source_tier,
        "detail": " · ".join(bits),
        "fields": {str(key): str(value) for key, value in fields.items() if str(value).strip()},
        "doc_id": row.doc_id,
        "last_change": (
            f"{last.get('field')}: {last.get('from')} → {last.get('to')}" if isinstance(last, dict) else ""
        ),
    }


def _variants_text(raw: str) -> str:
    items = _loads(raw, [])
    bits = []
    for item in items:
        if not isinstance(item, dict):
            continue
        value = _clip(item.get("value"), 80)
        doc_id = item.get("doc_id")
        bits.append(f"{value} (doc {doc_id})" if doc_id else value)
    return " · ".join(bits) or raw


def _mermaid(entities: list[WikiRagBoardEntity]) -> str:
    lines = ["graph TD"]
    depts = [row for row in entities if row.section == "departments" and row.status not in {"stale", "retired"}][:8]
    hosts = [row for row in entities if row.section == "hosts" and row.status not in {"stale", "retired"}][:24]
    nets = [row for row in entities if row.section == "network" and row.status not in {"stale", "retired"}][:8]
    if not depts and not hosts and not nets:
        return ""
    for dept in depts:
        lines.append(f'  {_mermaid_id(dept.canon_id)}["{dept.title[:40]}"]')
    for host in hosts:
        fields = _loads(host.fields_json, {})
        loc = _clip(fields.get("location"), 40)
        parent = next((dept for dept in depts if dept.title == loc), None)
        node = f'{_mermaid_id(host.canon_id)}["{host.title[:32]}"]'
        if parent:
            lines.append(f"  {_mermaid_id(parent.canon_id)} --> {node}")
        else:
            lines.append(f"  {node}")
    for device in nets:
        lines.append(f'  {_mermaid_id(device.canon_id)}["{device.title[:32]}"]')
    return "\n".join(lines)


def _map_groups(entities: list[WikiRagBoardEntity]) -> list[dict[str, Any]]:
    groups: dict[str, dict[str, Any]] = {}
    for row in entities:
        if row.status in {"stale", "retired"}:
            continue
        if row.section not in {"hosts", "network", "services", "tickets"}:
            continue
        fields = _loads(row.fields_json, {})
        title = _clip(fields.get("location") or "Парк", 80) or "Парк"
        group = groups.setdefault(title, {"id": _canon("dept", title), "title": title, "nodes": []})
        if len(group["nodes"]) >= 16:
            continue
        group["nodes"].append({"id": row.canon_id, "title": row.title, "status": row.status, "kind": row.kind})
    return list(groups.values())[:12]


async def board_payload(db: AsyncSession) -> dict[str, Any]:
    entities = (await db.execute(select(WikiRagBoardEntity).order_by(WikiRagBoardEntity.title))).scalars().all()
    conflicts = (
        await db.execute(select(WikiRagBoardConflict).where(WikiRagBoardConflict.status == "open"))
    ).scalars().all()
    changes = (
        await db.execute(select(WikiRagBoardChange).order_by(WikiRagBoardChange.id.desc()).limit(40))
    ).scalars().all()
    sources = (await db.execute(select(WikiRagBoardSource).order_by(WikiRagBoardSource.id.desc()).limit(80))).scalars().all()
    columns: dict[str, list[dict[str, Any]]] = {key: [] for key in SECTIONS}
    active = 0
    changed = 0
    red: list[dict[str, Any]] = []
    for row in entities:
        card = _card(row)
        if row.status in {"stale", "retired"}:
            columns["retired"].append(card)
        else:
            columns.setdefault(row.section, []).append(card)
        if row.status == "active":
            active += 1
        if row.status == "changed" or _loads(row.history_json, []):
            changed += 1
        if row.status in {"conflict", "stale"}:
            red.append(card)
    for item in conflicts:
        card = {
            "id": f"conflict:{item.id}",
            "title": f"{item.canon_id} · {item.field}",
            "kind": "conflict",
            "section": "conflicts",
            "status": item.status,
            "tier": 0,
            "detail": _variants_text(item.variants_json),
            "fields": {"field": item.field, "variants": _variants_text(item.variants_json)},
            "doc_id": None,
            "last_change": "",
        }
        columns["conflicts"].append(card)
        red.append(card)
    for item in changes:
        columns["changelog"].append(
            {
                "id": f"change:{item.id}",
                "title": item.canon_id,
                "kind": "change",
                "section": "changelog",
                "status": "changed",
                "tier": 0,
                "detail": f"{item.field}: {item.before} → {item.after}",
                "fields": {"field": item.field, "from": item.before, "to": item.after},
                "doc_id": item.doc_id,
                "last_change": item.created_at.isoformat() if item.created_at else "",
            }
        )
    for item in sources:
        columns["sources"].append(
            {
                "id": f"doc:{item.doc_id}",
                "title": item.filename or f"doc {item.doc_id}",
                "kind": "source",
                "section": "sources",
                "status": "active",
                "tier": item.source_tier,
                "detail": f"sha256 {item.sha256[:12]} · фактов {item.facts_accepted} · tier {item.source_tier}",
                "fields": {
                    "sha256": item.sha256[:12],
                    "facts": str(item.facts_accepted),
                    "tier": str(item.source_tier),
                },
                "doc_id": item.doc_id,
                "last_change": "",
            }
        )
    recent = [
        f"{item.canon_id}: {item.field} {item.before} → {item.after}"
        for item in changes[:4]
    ]
    columns["summary"] = [
        {
            "id": "summary:counts",
            "title": "Сводка",
            "kind": "summary",
            "section": "summary",
            "status": "active",
            "tier": 1,
            "detail": (
                f"сущностей {len(entities)} · активных {active} · с историей {changed} · "
                f"конфликтов {len(conflicts)} · источников {len(sources)}"
            ),
            "fields": {
                "entities": str(len(entities)),
                "active": str(active),
                "changed": str(changed),
                "conflicts": str(len(conflicts)),
            },
            "doc_id": None,
            "last_change": "",
        }
    ]
    if recent:
        columns["summary"].append(
            {
                "id": "summary:recent",
                "title": "Недавние сдвиги",
                "kind": "summary",
                "section": "summary",
                "status": "changed",
                "tier": 1,
                "detail": " · ".join(recent),
                "fields": {},
                "doc_id": None,
                "last_change": "",
            }
        )
    if red:
        columns["summary"].append(
            {
                "id": "summary:red",
                "title": "Требует внимания",
                "kind": "summary",
                "section": "summary",
                "status": "conflict",
                "tier": 1,
                "detail": " · ".join(card["title"] for card in red[:8]),
                "fields": {},
                "doc_id": None,
                "last_change": "",
            }
        )
    return {
        "built_at": datetime.now(timezone.utc).isoformat(),
        "counts": {
            "entities": len(entities),
            "active": active,
            "changed": changed,
            "conflicts": len(conflicts),
            "sources": len(sources),
        },
        "mermaid": _mermaid(entities),
        "map": _map_groups(entities),
        "columns": [{"id": key, "cards": columns.get(key) or []} for key in SECTIONS],
    }


async def rebuild_board(
    db: AsyncSession,
    *,
    lm_base: str | None = None,
    lm_model: str | None = None,
) -> dict[str, Any]:
    await sync_park(db)
    docs = (await db.execute(select(WikiRagDocument).where(WikiRagDocument.index_status == "ready"))).scalars().all()
    use_llm = bool((lm_base or "").strip() or (lm_model or "").strip())
    for doc in docs:
        await ingest_document_id(
            db,
            doc.id,
            force=True,
            use_llm=use_llm,
            lm_base=lm_base,
            lm_model=lm_model,
        )
    return await board_payload(db)


async def query_board(db: AsyncSession, query: str, *, limit: int = 12) -> tuple[str, list[RagSource]]:
    needle = (query or "").strip().lower()
    rows = (await db.execute(select(WikiRagBoardEntity).order_by(WikiRagBoardEntity.title).limit(400))).scalars().all()
    hits = []
    for row in rows:
        blob = f"{row.canon_id} {row.title} {row.fields_json} {row.section}".lower()
        if needle and needle not in blob and not any(part in blob for part in needle.split() if len(part) > 2):
            continue
        hits.append(row)
        if len(hits) >= limit:
            break
    sources: list[RagSource] = []
    if not hits:
        return "### tool:query_board\nНа доске знаний совпадений нет.", []
    lines = ["### tool:query_board", f"Найдено: {len(hits)}."]
    for row in hits:
        card = _card(row)
        lines.append(f"- {card['id']} | {card['title']} | {card['status']} | {card['detail']}")
        if row.doc_id:
            sources.append(
                RagSource(
                    kind="wiki_chunk",
                    label=card["title"],
                    document_id=row.doc_id,
                    excerpt=card["detail"][:240],
                )
            )
    conflicts = (
        await db.execute(select(WikiRagBoardConflict).where(WikiRagBoardConflict.status == "open").limit(6))
    ).scalars().all()
    if conflicts:
        lines.append("Конфликты:")
        for item in conflicts:
            lines.append(f"- {item.canon_id} · {item.field}: {_variants_text(item.variants_json)}")
    return "\n".join(lines), sources
