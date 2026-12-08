"""Short fleet journal. Rows are one line each and the table is capped."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import FleetEvent

log = logging.getLogger("corax.events")

KEEP_ROWS = 400
KEEP_DAYS = 21
_KINDS = {"software", "hardware", "printer"}


def new_software_summary(old_names: set[str], new_names: set[str]) -> str | None:
    """Only names that appeared after a previous inventory. The first report is not an install."""
    if not old_names:
        return None
    old_key = {name.strip().lower() for name in old_names if name and name.strip()}
    added = sorted({name.strip() for name in new_names if name and name.strip() and name.strip().lower() not in old_key})
    if not added:
        return None
    head = ", ".join(added[:3])
    more = len(added) - 3
    text = f"Новое ПО: {head}" + (f" и ещё {more}" if more > 0 else "")
    return text[:240]


def _same_value(old: object, new: object) -> bool:
    a = "" if old is None else str(old).strip()
    b = "" if new is None else str(new).strip()
    if not a or not b:
        return True
    try:
        return float(a) == float(b)
    except ValueError:
        return a.lower() == b.lower()


def hardware_summaries(
    *,
    old_cpu: object,
    new_cpu: object,
    old_ram: object,
    new_ram: object,
    old_gpu: object,
    new_gpu: object,
) -> list[str]:
    pairs = (
        ("Процессор", old_cpu, new_cpu),
        ("ОЗУ", old_ram, new_ram),
        ("Видеокарта", old_gpu, new_gpu),
    )
    lines: list[str] = []
    for label, old, new in pairs:
        if _same_value(old, new):
            continue
        lines.append(f"{label}: {str(old).strip()} → {str(new).strip()}"[:240])
    return lines[:2]


def cartridge_replacements(old_raw: str | None, supplies: list[object]) -> list[str]:
    """A cartridge counts as replaced only when its level jumps up by 25 points or more."""
    old_map: dict[str, int] = {}
    try:
        data = json.loads(old_raw or "[]")
    except json.JSONDecodeError:
        data = []
    if isinstance(data, list):
        for item in data:
            if not isinstance(item, dict):
                continue
            name = str(item.get("name") or "").strip()
            pct = item.get("level_percent")
            if name and isinstance(pct, (int, float)):
                old_map[name] = int(pct)
    lines: list[str] = []
    for supply in supplies:
        name = str(getattr(supply, "name", "") or "").strip()
        pct = getattr(supply, "level_percent", None)
        if not name or not isinstance(pct, (int, float)):
            continue
        prev = old_map.get(name)
        if prev is None or int(pct) - prev < 25:
            continue
        lines.append(f"Картридж {name}: {prev}% → {int(pct)}%"[:240])
    return lines[:2]


async def note_event(db: AsyncSession, *, kind: str, subject: str, summary: str) -> None:
    kind = (kind or "").strip().lower()
    subject = (subject or "").strip()[:160]
    summary = " ".join((summary or "").split())[:240]
    if kind not in _KINDS or not subject or not summary:
        return
    cutoff = datetime.now(timezone.utc) - timedelta(hours=6)
    recent = await db.execute(
        select(FleetEvent.id)
        .where(
            FleetEvent.kind == kind,
            FleetEvent.subject == subject,
            FleetEvent.summary == summary,
            FleetEvent.created_at >= cutoff,
        )
        .limit(1)
    )
    if recent.first() is not None:
        return
    db.add(FleetEvent(kind=kind, subject=subject, summary=summary))
    await db.flush()
    old = datetime.now(timezone.utc) - timedelta(days=KEEP_DAYS)
    await db.execute(delete(FleetEvent).where(FleetEvent.created_at < old))
    stale = (
        await db.execute(select(FleetEvent.id).order_by(FleetEvent.id.desc()).offset(KEEP_ROWS))
    ).scalars().all()
    if stale:
        await db.execute(delete(FleetEvent).where(FleetEvent.id.in_(list(stale))))
