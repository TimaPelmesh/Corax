"""Server-driven inventory collection: on demand or at a configured local time."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone, tzinfo
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AgentCollectHold, AgentCollectPolicy, AgentCollectRequest

MODES = frozenset({"on_demand", "daily", "weekly"})

COLLECT_MODULES = (
    "patches",
    "network",
    "domain_sessions",
    "bitlocker",
    "tpm_secureboot",
    "antivirus",
    "startup",
    "services",
    "storage_health",
    "battery",
    "windows_features",
    "office",
    "usb_history",
    "docker_wsl",
)


@dataclass
class Directive:
    collect: bool
    reason: str
    generation: int
    mode: str
    time_hhmm: str
    weekday: int
    timezone: str
    poll_minutes: int
    helpdesk_shortcut: bool = False
    modules: dict[str, bool] | None = None


def _zone(name: str) -> tzinfo:
    key = (name or "").strip() or "Europe/Moscow"
    try:
        return ZoneInfo(key)
    except ZoneInfoNotFoundError:
        # Windows Python without tzdata. Moscow has been UTC+3 year-round since 2014.
        if key in {"Europe/Moscow", "MSK"}:
            return timezone(timedelta(hours=3), name="MSK")
        return timezone.utc


def parse_collect_modules(raw: str | None) -> dict[str, bool] | None:
    """Keys the panel actually stored. Absent JSON means the agent keeps its baked flags."""
    if not raw or not str(raw).strip():
        return None
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return None
    if not isinstance(data, dict):
        return None
    out = {key: bool(data[key]) for key in COLLECT_MODULES if key in data and isinstance(data[key], bool)}
    return out or None


def schedule_slot(policy: AgentCollectPolicy, now: datetime) -> str | None:
    """Return the slot key if `now` is inside the scheduled minute, else None."""
    mode = (policy.mode or "on_demand").strip().lower()
    if mode not in {"daily", "weekly"}:
        return None
    local = now.astimezone(_zone(policy.timezone))
    hhmm = f"{local.hour:02d}:{local.minute:02d}"
    wanted = (policy.time_hhmm or "09:00").strip()
    if len(wanted) >= 5:
        wanted = wanted[:5]
    if hhmm != wanted:
        return None
    if mode == "weekly" and local.weekday() != int(policy.weekday or 0):
        return None
    return local.strftime("%Y-%m-%d") + "T" + wanted


def apply_schedule_bump(policy: AgentCollectPolicy, now: datetime) -> bool:
    slot = schedule_slot(policy, now)
    if not slot or slot == (policy.last_slot or ""):
        return False
    policy.generation = int(policy.generation or 0) + 1
    policy.last_slot = slot
    policy.last_reason = "schedule"
    return True


def directive_for(
    policy: AgentCollectPolicy,
    *,
    seen_generation: int,
    pending: bool,
    paused: bool = False,
) -> Directive:
    generation = int(policy.generation or 0)
    shortcut = bool(getattr(policy, "helpdesk_shortcut", False))
    if paused:
        return Directive(
            collect=False,
            reason="paused",
            generation=generation,
            mode=(policy.mode or "on_demand").strip().lower(),
            time_hhmm=(policy.time_hhmm or "09:00")[:5],
            weekday=int(policy.weekday or 0),
            timezone=(policy.timezone or "Europe/Moscow").strip() or "Europe/Moscow",
            poll_minutes=max(1, min(int(policy.poll_minutes or 5), 60)),
            helpdesk_shortcut=shortcut,
            modules=parse_collect_modules(getattr(policy, "modules_json", None)),
        )
    if pending:
        collect, reason = True, "now"
    elif seen_generation < generation:
        reason = (policy.last_reason or "now").strip() or "now"
        if reason not in {"now", "schedule"}:
            reason = "now"
        collect = True
    else:
        collect, reason = False, "idle"
    return Directive(
        collect=collect,
        reason=reason,
        generation=generation,
        mode=(policy.mode or "on_demand").strip().lower(),
        time_hhmm=(policy.time_hhmm or "09:00")[:5],
        weekday=int(policy.weekday or 0),
        timezone=(policy.timezone or "Europe/Moscow").strip() or "Europe/Moscow",
        poll_minutes=max(1, min(int(policy.poll_minutes or 5), 60)),
        helpdesk_shortcut=shortcut,
        modules=parse_collect_modules(getattr(policy, "modules_json", None)),
    )


async def get_or_create_policy(db: AsyncSession) -> AgentCollectPolicy:
    row = await db.get(AgentCollectPolicy, 1)
    if row is not None:
        return row
    row = AgentCollectPolicy(
        id=1,
        mode="on_demand",
        time_hhmm="09:00",
        weekday=0,
        timezone="Europe/Moscow",
        generation=0,
        last_slot="",
        last_reason="idle",
        poll_minutes=5,
        helpdesk_shortcut=False,
    )
    db.add(row)
    await db.commit()
    await db.refresh(row)
    return row


def host_labels(hostname: str) -> set[str]:
    """Full name and the short label, so Ivanov matches IVANOV.corp."""
    raw = hostname.strip().lower().rstrip(".")
    if not raw:
        return set()
    short = raw.split(".", 1)[0]
    return {raw, short} if short else {raw}


def hostnames_match(left: str, right: str) -> bool:
    a, b = host_labels(left), host_labels(right)
    return bool(a and b and a & b)


async def has_pending(db: AsyncSession, hostname: str) -> bool:
    if not host_labels(hostname):
        return False
    rows = (await db.execute(select(AgentCollectRequest.hostname))).scalars().all()
    return any(hostnames_match(hostname, name) for name in rows)


async def ack_hostname(db: AsyncSession, hostname: str) -> None:
    if not host_labels(hostname):
        return
    rows = (await db.execute(select(AgentCollectRequest.id, AgentCollectRequest.hostname))).all()
    ids = [row.id for row in rows if hostnames_match(hostname, row.hostname)]
    if ids:
        await db.execute(delete(AgentCollectRequest).where(AgentCollectRequest.id.in_(ids)))


def hold_key(hostname: str) -> str:
    """Short lowercase name. '*' is the fleet-wide pause."""
    raw = " ".join((hostname or "").strip().split()).lower().rstrip(".")
    if not raw or any(ord(ch) < 32 for ch in raw):
        return ""
    if raw == "*":
        return "*"
    short = raw.split(".", 1)[0]
    if not short or len(short) > 255:
        return ""
    return short


async def list_holds(db: AsyncSession) -> tuple[bool, list[str]]:
    rows = (await db.execute(select(AgentCollectHold.hostname).order_by(AgentCollectHold.hostname))).scalars().all()
    names = [(name or "").strip() for name in rows]
    fleet = "*" in names
    hosts = [name for name in names if name and name != "*"]
    return fleet, hosts


async def collection_paused(db: AsyncSession, hostname: str) -> bool:
    fleet, hosts = await list_holds(db)
    if fleet:
        return True
    key = hold_key(hostname)
    if not key:
        return False
    return any(hold_key(name) == key for name in hosts)


async def fleet_paused(db: AsyncSession) -> bool:
    fleet, _hosts = await list_holds(db)
    return fleet


async def apply_holds(
    db: AsyncSession,
    *,
    fleet: bool | None,
    pause: list[str],
    resume: list[str],
    resume_all: bool,
) -> tuple[bool, list[str]]:
    if resume_all:
        await db.execute(delete(AgentCollectHold).where(AgentCollectHold.hostname != "*"))
    else:
        for name in resume:
            key = hold_key(name)
            if not key or key == "*":
                continue
            rows = (await db.execute(select(AgentCollectHold))).scalars().all()
            ids = [row.id for row in rows if hold_key(row.hostname) == key]
            if ids:
                await db.execute(delete(AgentCollectHold).where(AgentCollectHold.id.in_(ids)))
    existing = (await db.execute(select(AgentCollectHold.hostname))).scalars().all()
    have = {hold_key(name) for name in existing}
    for name in pause:
        key = hold_key(name)
        if not key or key == "*" or key in have:
            continue
        db.add(AgentCollectHold(hostname=key))
        have.add(key)
    if fleet is True and "*" not in have:
        db.add(AgentCollectHold(hostname="*"))
    elif fleet is False:
        await db.execute(delete(AgentCollectHold).where(AgentCollectHold.hostname == "*"))
    await db.commit()
    return await list_holds(db)


async def build_directive(db: AsyncSession, hostname: str, seen_generation: int) -> Directive:
    policy = await get_or_create_policy(db)
    if apply_schedule_bump(policy, datetime.now(_zone(policy.timezone))):
        await db.commit()
        await db.refresh(policy)
    paused = await collection_paused(db, hostname)
    if paused:
        await ack_hostname(db, hostname)
        await db.commit()
        pending = False
    else:
        pending = await has_pending(db, hostname)
    return directive_for(policy, seen_generation=seen_generation, pending=pending, paused=paused)
