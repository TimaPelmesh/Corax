import asyncio
import json
import logging
import re
from datetime import datetime, timezone
from pathlib import Path
import hashlib
import hmac

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from fastapi.responses import FileResponse, Response
from sqlalchemy import delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.computer_ip import primary_ipv4_from_extended, resolve_computer_ipv4
from app.config import settings
from app.rate_limit import limiter
from app.database import AsyncSessionLocal, get_db
from app.models import AgentToken, Computer, DiskVolume, InstalledSoftware, Peripheral, User
from app.gpu_normalize import resolve_gpu_name
from app.oem_normalize import normalize_manufacturer, normalize_system_model
from app.os_normalize import correct_windows_11_name
from app.peripheral_display import is_noise_peripheral
from app.schemas import AgentAuditJobResult, AgentAuditReport, AgentInventoryReport
from app.server_audit_jobs import finish_job, lease_next_job
from app.server_audit_store import audit_directive, record_audit_sample
from app.agent_policy import ack_hostname, build_directive, collection_paused, host_labels, hostnames_match
from app.agent_bundle import linux_scripts_zip_bytes
from app.linux_install import installer_source
from app.windows_install import claim_windows_exe
from app.agent_release import release_file, release_meta
from app.search_index import sync_computer

router = APIRouter(prefix="/agent", tags=["agent"])
log = logging.getLogger("corax.agent")
# Inventory replaces thousands of software rows and holds a connection the
# whole time. Four at once leaves the rest of the pool for the panel.
_INVENTORY_DB = asyncio.Semaphore(4)

_AGENT_TOKEN_PREFIX = "hmac256:"


def _token_matches(left: str, right: str) -> bool:
    if not left or not right or len(left) != len(right):
        return False
    return hmac.compare_digest(left, right)
_PLACEHOLDER_SERIALS = frozenset(
    {
        "",
        "none",
        "n/a",
        "na",
        "null",
        "to be filled by o.e.m.",
        "default string",
        "system serial number",
        "0",
    }
)


def _norm_mac(value: str | None) -> str:
    return re.sub(r"[^0-9A-Fa-f]", "", value or "").upper()


def _usable_serial(value: str | None) -> str:
    s = (value or "").strip()
    if s.lower() in _PLACEHOLDER_SERIALS:
        return ""
    return s


def _guard_agent_identity(existing: Computer, report: AgentInventoryReport) -> None:
    if not bool(getattr(settings, "agent_bind_identity", True)):
        return
    old_mac = _norm_mac(existing.mac_primary)
    new_mac = _norm_mac(report.mac_primary)
    if old_mac and new_mac and old_mac != new_mac:
        raise HTTPException(
            status_code=403,
            detail="Токен агента не может перезаписать этот hostname: MAC не совпадает",
        )
    old_sn = _usable_serial(existing.serial_number)
    new_sn = _usable_serial(report.serial_number)
    if old_sn and new_sn and old_sn.lower() != new_sn.lower():
        raise HTTPException(
            status_code=403,
            detail="Токен агента не может перезаписать этот hostname: серийный номер не совпадает",
        )


_WINDOWS_KEY_FIELDS = {
    "product_key",
    "partial_product_key",
    "partialproductkey",
    "productkey",
    "productkeyid",
    "productkeyid2",
    "product_key_id",
    "oa3xoriginalproductkey",
    "digital_product_id",
    "digitalproductid",
    "windows_product_key",
}


def _looks_like_windows_product_key(value: object) -> bool:
    if not isinstance(value, str):
        return False
    compact = "".join(ch for ch in value if ch not in "- \t")
    return len(compact) == 25 and compact.isalnum()


def _strip_windows_product_keys(node, *, inside_office: bool = False):
    """Drop Windows product-key fields. Office last-five partial_key is kept."""
    if isinstance(node, dict):
        out = {}
        for key, value in node.items():
            normalized = str(key).lower().replace("-", "_")
            if normalized in _WINDOWS_KEY_FIELDS:
                continue
            if not inside_office and normalized in {"partial_key", "partialkey"}:
                continue
            child_office = inside_office or normalized == "office_licenses"
            cleaned = _strip_windows_product_keys(value, inside_office=child_office)
            if normalized == "activation" and _looks_like_windows_product_key(cleaned):
                continue
            out[key] = cleaned
        return out
    if isinstance(node, list):
        return [_strip_windows_product_keys(item, inside_office=inside_office) for item in node]
    return node


def _agent_version(value: str | None) -> str | None:
    ver = (value or "").strip()[:32]
    if not ver or any(ord(ch) < 32 for ch in ver):
        return None
    return ver


async def _remember_agent_version(db: AsyncSession, hostname: str, version: str | None) -> None:
    ver = _agent_version(version)
    labels = host_labels(hostname)
    if not ver or not labels:
        return
    short = min(labels, key=len).replace("%", "").replace("_", "")
    clauses = [func.lower(Computer.hostname).in_(list(labels))]
    if short:
        clauses.append(func.lower(Computer.hostname).like(short + ".%"))
    rows = (await db.execute(select(Computer).where(or_(*clauses)).limit(8))).scalars().all()
    changed = False
    for pc in rows:
        if not hostnames_match(hostname, pc.hostname):
            continue
        if (pc.agent_version or "") == ver:
            continue
        pc.agent_version = ver
        changed = True
    if changed:
        await db.commit()


def lean_raw_payload_json(dump: dict) -> str:
    """Store inventory JSON without the full software list (normalized table holds rows)."""
    from app.physical_disks import scrub_disk_life

    data = _strip_windows_product_keys(dict(dump))
    scrub_disk_life(data)
    software_list = data.pop("software", None) or []
    data["software"] = []
    data["software_count"] = len(software_list)
    return json.dumps(data, ensure_ascii=False)


def _hmac_secret(secret: str) -> str:
    key = (settings.agent_token_pepper or settings.secret_key).encode("utf-8")
    return hmac.new(key, secret.encode("utf-8"), hashlib.sha256).hexdigest()


def _save_inbox_json(hostname: str, computer_id: int, raw: str, when: datetime) -> None:
    if not (settings.agent_inbox_dir or "").strip():
        return
    base = Path(settings.agent_inbox_dir)
    if not base.is_absolute():
        base = Path(__file__).resolve().parent.parent.parent / base
    base.mkdir(parents=True, exist_ok=True)
    safe = re.sub(r"[^\w\-.]+", "_", hostname, flags=re.ASCII)[:80] or "pc"
    name = f"{safe}_{when:%Y%m%dT%H%M%S}_{computer_id}.json"
    (base / name).write_text(raw, encoding="utf-8")


def _reported_usernames(extended: dict | None) -> list[str]:
    """Extract domain/local usernames reported by the Windows agent."""
    if not isinstance(extended, dict):
        return []
    candidates: list[str] = []
    system = extended.get("system")
    if isinstance(system, dict) and system.get("primary_user"):
        candidates.append(str(system["primary_user"]))
    sessions = extended.get("sessions")
    if isinstance(sessions, list):
        candidates.extend(str(item.get("username")) for item in sessions if isinstance(item, dict) and item.get("username"))
    normalized: list[str] = []
    for value in candidates:
        name = value.strip()
        if "\\" in name:
            name = name.rsplit("\\", 1)[-1]
        if "@" in name:
            name = name.split("@", 1)[0]
        name = name.strip().lower()
        if name and name not in normalized:
            normalized.append(name)
    return normalized


async def _reported_assigned_user(db: AsyncSession, extended: dict | None) -> User | None:
    names = _reported_usernames(extended)
    if not names:
        return None
    rows = (
        await db.execute(select(User).where(func.lower(User.username).in_(names), User.is_active.is_(True)))
    ).scalars().all()
    by_name: dict[str, list[User]] = {}
    for row in rows:
        by_name.setdefault((row.username or "").strip().lower(), []).append(row)
    for name in names:
        candidates = by_name.get(name) or []
        if not candidates:
            continue
        ldap = [u for u in candidates if u.is_ldap]
        if ldap:
            return ldap[0]
        linked_id = next((u.linked_directory_user_id for u in candidates if u.linked_directory_user_id), None)
        if linked_id:
            linked = await db.get(User, linked_id)
            if linked is not None and linked.is_active:
                return linked
        return candidates[0]
    return None


def _linux_report(os_name: str | None) -> bool:
    """A copied Linux archive uses one token. The node is told apart by hostname."""
    text = (os_name or "").casefold()
    if not text:
        return False
    marks = (
        "linux",
        "ubuntu",
        "debian",
        "centos",
        "rhel",
        "red hat",
        "alma",
        "rocky",
        "suse",
        "fedora",
        "astra",
        "redos",
        "alpine",
        "arch linux",
        "астра",
        "альт",
    )
    return any(mark in text for mark in marks)


async def verify_agent_token(
    db: AsyncSession,
    authorization: str | None,
    hostname: str,
    *,
    any_host: bool = False,
    fleet: bool = False,
) -> None:
    env = (settings.environment or "").strip().lower()
    if env == "development" and settings.allow_dev_any_agent_token:
        if authorization and authorization.startswith("Bearer "):
            return
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Нужен заголовок Authorization: Bearer <token>")
    token = authorization.removeprefix("Bearer ").strip()
    legacy_tokens = {t.strip() for t in settings.agent_legacy_tokens.split(",") if t.strip()}
    if _token_matches(token, settings.agent_token) or any(_token_matches(token, item) for item in legacy_tokens):
        return
    if token != settings.agent_token:
        if "." not in token:
            raise HTTPException(status_code=403, detail="Неверный токен агента")
        prefix, secret = token.split(".", 1)
        r = await db.execute(
            select(AgentToken).where(AgentToken.public_id_prefix == prefix, AgentToken.revoked_at.is_(None))
        )
        row = r.scalar_one_or_none()
        if row is None:
            raise HTTPException(status_code=403, detail="Неверный токен агента")
        expected = (row.token_hash or "").strip()
        ok = False
        if expected.startswith(_AGENT_TOKEN_PREFIX):
            expected_hex = expected.removeprefix(_AGENT_TOKEN_PREFIX)
            ok = hmac.compare_digest(expected_hex, _hmac_secret(secret))
        else:
            if settings.allow_legacy_agent_token_hashes:
                ok = hmac.compare_digest(expected, secret)
        if not ok:
            raise HTTPException(status_code=403, detail="Неверный токен агента")
        host = hostname.strip()
        allow = (row.allowed_hostname or "").strip()
        # "*" is a Linux fleet token. An empty host locks to the first inventory name.
        # Audit calls pass any_host so a machine token can still deliver corax_send.
        # A Linux report never pins the token. The same archive is meant for every node.
        # An empty Windows token still locks to the first PC that reports inventory.
        if not fleet and allow != "*" and not any_host and host and host.lower() != "directive":
            if not allow:
                row.allowed_hostname = host
            elif not hostnames_match(host, allow):
                raise HTTPException(status_code=403, detail="Токен агента не разрешён для этого хоста")
        row.last_used_at = datetime.now(timezone.utc)


@router.post("/inventory")
@limiter.limit(settings.rate_limit_agent)
async def submit_inventory(
    request: Request,
    report: AgentInventoryReport,
    authorization: str | None = Header(None),
):
    """Идемпотентно по имени ПК: новый hostname — новая строка; тот же (без учёта регистра) — обновление и замена списка ПО."""
    async with _INVENTORY_DB:
        async with AsyncSessionLocal() as db:
            return await _submit_inventory_db(report, db, authorization)


async def _submit_inventory_db(
    report: AgentInventoryReport,
    db: AsyncSession,
    authorization: str | None,
):
    hn = report.hostname.strip()
    await verify_agent_token(db, authorization, hn, fleet=_linux_report(report.os_name))
    if await collection_paused(db, hn):
        return {"ok": True, "hostname": hn, "action": "paused"}

    hn_key = hn.lower()
    r = await db.execute(
        select(Computer).where(func.lower(Computer.hostname) == hn_key).limit(1)
    )
    pc = r.scalar_one_or_none()
    now = datetime.now(timezone.utc)
    # Persist lean raw: software lives in installed_software; keep count only in blob.
    dump = report.model_dump()
    raw = lean_raw_payload_json(dump)
    reported_user = await _reported_assigned_user(
        db, report.extended if isinstance(report.extended, dict) else None
    )
    ext = report.extended if isinstance(report.extended, dict) else None
    gpu_name = resolve_gpu_name(report.gpu_name, ext)
    mfr = normalize_manufacturer(report.manufacturer)
    model = normalize_system_model(report.model) or normalize_system_model(report.motherboard_product)
    ip_from_agent = primary_ipv4_from_extended(
        report.extended if isinstance(report.extended, dict) else None,
        prefer_mac=report.mac_primary,
    )
    if not ip_from_agent:
        ip_from_agent = resolve_computer_ipv4(
            hostname=hn,
            mac_primary=report.mac_primary,
            raw_payload=None,
        )

    old_software: set[str] = set()
    hardware_lines: list[str] = []
    if pc:
        _guard_agent_identity(pc, report)
        action = "updated"
        old_software = set(
            (
                await db.execute(select(InstalledSoftware.name).where(InstalledSoftware.computer_id == pc.id))
            ).scalars().all()
        )
        from app.fleet_events import hardware_summaries

        hardware_lines = hardware_summaries(
            old_cpu=pc.cpu,
            new_cpu=report.cpu,
            old_ram=pc.ram_gb,
            new_ram=report.ram_gb,
            old_gpu=pc.gpu_name,
            new_gpu=gpu_name,
        )
        pc.serial_number = report.serial_number or pc.serial_number
        pc.mac_primary = report.mac_primary or pc.mac_primary
        if ip_from_agent:
            pc.ip_address = ip_from_agent
        pc.cpu = report.cpu
        pc.ram_gb = report.ram_gb
        pc.os_name = correct_windows_11_name(
            report.os_name,
            report.os_version,
            family=(ext or {}).get("os_family") if isinstance(ext, dict) else None,
        )
        pc.os_version = report.os_version
        pc.manufacturer = mfr
        pc.model = model
        pc.location = report.location
        pc.gpu_name = gpu_name
        pc.memory_used_percent = report.memory_used_percent
        pc.motherboard_manufacturer = normalize_manufacturer(report.motherboard_manufacturer)
        pc.motherboard_product = normalize_system_model(report.motherboard_product)
        pc.disks_json = (
            json.dumps([d.model_dump() for d in report.disks], ensure_ascii=False)
            if report.disks
            else pc.disks_json
        )
        pc.last_report_at = now
        reported_version = _agent_version(report.agent_version)
        if reported_version:
            pc.agent_version = reported_version
        pc.raw_payload = raw
        if reported_user is not None:
            pc.assigned_user_id = reported_user.id
        await db.execute(delete(InstalledSoftware).where(InstalledSoftware.computer_id == pc.id))
        await db.execute(delete(Peripheral).where(Peripheral.computer_id == pc.id))
        if report.disks:
            await db.execute(delete(DiskVolume).where(DiskVolume.computer_id == pc.id))
    else:
        action = "created"
        pc = Computer(
            hostname=hn,
            serial_number=report.serial_number,
            mac_primary=report.mac_primary,
            ip_address=ip_from_agent,
            cpu=report.cpu,
            ram_gb=report.ram_gb,
            os_name=correct_windows_11_name(
                report.os_name,
                report.os_version,
                family=(ext or {}).get("os_family") if isinstance(ext, dict) else None,
            ),
            os_version=report.os_version,
            manufacturer=mfr,
            model=model,
            location=report.location,
            gpu_name=gpu_name,
            memory_used_percent=report.memory_used_percent,
            motherboard_manufacturer=normalize_manufacturer(report.motherboard_manufacturer),
            motherboard_product=normalize_system_model(report.motherboard_product),
            disks_json=json.dumps([d.model_dump() for d in report.disks], ensure_ascii=False),
            last_report_at=now,
            agent_version=_agent_version(report.agent_version),
            raw_payload=raw,
            assigned_user_id=(reported_user.id if reported_user is not None else None),
        )
        db.add(pc)
        await db.flush()

    # Cap normalized software rows to keep list/detail snappy (full list is rare).
    _SOFTWARE_SAVE_MAX = 2500
    saved_sw = 0
    for s in report.software:
        if saved_sw >= _SOFTWARE_SAVE_MAX:
            break
        if not (s.name or "").strip():
            continue
        db.add(
            InstalledSoftware(
                computer_id=pc.id,
                name=s.name[:512],
                version=s.version[:255] if s.version else None,
            )
        )
        saved_sw += 1

    from app.fleet_events import new_software_summary, note_event

    software_line = new_software_summary(
        old_software,
        {s.name for s in report.software if (s.name or "").strip()},
    )
    try:
        async with db.begin_nested():
            if software_line:
                await note_event(db, kind="software", subject=hn, summary=software_line)
            for line in hardware_lines:
                await note_event(db, kind="hardware", subject=hn, summary=line)
    except Exception:
        log.exception("fleet event skipped for %s", hn)

    for p in report.peripherals:
        k = (p.kind or "other").strip()[:32] or "other"
        n = (p.name or "").strip()[:512]
        if not n or is_noise_peripheral(k, n):
            continue
        db.add(Peripheral(computer_id=pc.id, kind=k, name=n))

    # Вкладка «Принтеры» — только SNMP (сеть) и ручное добавление; очереди Windows остаются в отчёте агента.

    if report.disks:
        for d in report.disks:
            if not (d.mount or "").strip():
                continue
            db.add(
                DiskVolume(
                    computer_id=pc.id,
                    mount=d.mount[:32],
                    label=(d.label[:255] if d.label else None),
                    total_gb=d.total_gb,
                    used_percent=d.used_percent,
                    free_gb=d.free_gb,
                )
            )

    audit_blob = ext.get("server_audit") if isinstance(ext, dict) else None
    if isinstance(audit_blob, dict):
        try:
            async with db.begin_nested():
                await record_audit_sample(db, hn, audit_blob)
        except Exception:
            log.exception("server audit sample skipped for %s", hn)

    await db.flush()
    await sync_computer(db, pc)
    await ack_hostname(db, hn)
    await db.commit()
    try:
        from app.dashboard_snapshot import dashboard_snapshot_worker

        dashboard_snapshot_worker.request_refresh()
    except Exception:
        pass
    try:
        _save_inbox_json(hn, pc.id, raw, now)
    except OSError:
        pass

    return {"ok": True, "computer_id": pc.id, "hostname": hn, "action": action}


@router.get("/directive")
@limiter.limit(settings.rate_limit_agent)
async def agent_directive(
    request: Request,
    hostname: str = Query(default="", max_length=255),
    seen_generation: int = Query(default=0, ge=0),
    ver: str | None = Query(default=None, max_length=32),
    db: AsyncSession = Depends(get_db),
    authorization: str | None = Header(None),
):
    """Agent poll: collect now, or because the server schedule advanced the generation."""
    _ = request
    hn = (hostname or "").strip()
    await verify_agent_token(db, authorization, hn or "directive")
    if ver and hn and hn.lower() != "directive":
        await _remember_agent_version(db, hn, ver)
    directive = await build_directive(db, hn, seen_generation)
    release = release_meta()
    return {
        "collect": directive.collect,
        "reason": directive.reason,
        "generation": directive.generation,
        "mode": directive.mode,
        "time": directive.time_hhmm,
        "weekday": directive.weekday,
        "timezone": directive.timezone,
        "poll_minutes": directive.poll_minutes,
        "helpdesk_shortcut": directive.helpdesk_shortcut,
        "release_version": release["version"],
        "release_sha256": release["sha256"],
        **({"modules": directive.modules} if directive.modules else {}),
    }


@router.get("/release")
@limiter.limit(settings.rate_limit_agent)
async def download_agent_release(
    request: Request,
    hostname: str = Query(default="", max_length=255),
    db: AsyncSession = Depends(get_db),
    authorization: str | None = Header(None),
):
    """Unstamped agent template. The tray copies its own server and token into it."""
    _ = request
    await verify_agent_token(db, authorization, (hostname or "").strip() or "directive")
    path = release_file()
    if path is None:
        raise HTTPException(status_code=404, detail="Шаблон агента ещё не собран")
    return FileResponse(path, media_type="application/octet-stream", filename="CORAX-Agent.exe")


@router.get("/linux-install")
@limiter.limit(settings.rate_limit_agent)
async def download_linux_install(
    request: Request,
    interval: int = Query(default=60),
    server: str = Query(default="", max_length=200),
    db: AsyncSession = Depends(get_db),
    authorization: str | None = Header(None),
):
    """Shell-free installer. One python3 command on the host fetches this and starts the service."""
    _ = request
    await verify_agent_token(db, authorization, "directive", any_host=True)
    token = (authorization or "").removeprefix("Bearer ").strip()
    try:
        body = installer_source(server, token, interval)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return Response(
        content=body,
        media_type="text/x-python; charset=utf-8",
        headers={"Cache-Control": "no-store"},
    )


@router.get("/windows-installer")
@limiter.limit(settings.rate_limit_agent)
async def download_windows_installer(
    request: Request,
    db: AsyncSession = Depends(get_db),
    authorization: str | None = Header(None),
):
    """One stamped EXE staged by a LAN push. The PC downloads it and does not keep the URL."""
    _ = request
    await verify_agent_token(db, authorization, "directive", any_host=True)
    token = (authorization or "").removeprefix("Bearer ").strip()
    data = claim_windows_exe(token)
    if not data:
        raise HTTPException(status_code=404, detail="Установщик уже забран или устарел")
    return Response(
        content=data,
        media_type="application/vnd.microsoft.portable-executable",
        headers={
            "Content-Disposition": 'attachment; filename="CORAX-Agent.exe"',
            "Cache-Control": "no-store",
        },
    )


@router.get("/linux-scripts")
@limiter.limit(settings.rate_limit_agent)
async def download_linux_scripts(
    request: Request,
    hostname: str = Query(default="", max_length=255),
    db: AsyncSession = Depends(get_db),
    authorization: str | None = Header(None),
):
    """Current Linux scripts. The host applies them with update_scripts.sh and keeps its own token."""
    _ = request
    await verify_agent_token(db, authorization, (hostname or "").strip() or "scripts", any_host=True)
    data = linux_scripts_zip_bytes()
    return Response(
        content=data,
        media_type="application/zip",
        headers={
            "Content-Disposition": 'attachment; filename="corax-agent-linux-scripts.zip"',
            "Cache-Control": "no-store",
            "X-Corax-Agent-Version": "3.7.0-linux",
        },
    )


@router.get("/audit-directive")
@limiter.limit(settings.rate_limit_agent)
async def agent_audit_directive(
    request: Request,
    hostname: str = Query(default="", max_length=255),
    db: AsyncSession = Depends(get_db),
    authorization: str | None = Header(None),
):
    """Linux sampler: collect only when this host is enrolled and due."""
    _ = request
    hn = (hostname or "").strip()
    await verify_agent_token(db, authorization, hn or "directive", any_host=True)
    payload = await audit_directive(db, hn)
    jobs, changed = await lease_next_job(db, hn)
    payload["jobs"] = jobs
    if changed:
        await db.commit()
    return payload


@router.post("/audit-job")
@limiter.limit(settings.rate_limit_agent)
async def submit_audit_job(
    request: Request,
    result: AgentAuditJobResult,
    db: AsyncSession = Depends(get_db),
    authorization: str | None = Header(None),
):
    """Result of one allowlisted job. The agent re-checks the action before running it."""
    _ = request
    hn = result.hostname.strip()
    await verify_agent_token(db, authorization, hn, any_host=True)
    stored = await finish_job(db, hn, result.id, result.exit_code, result.output)
    if stored.get("stored"):
        from app.llm_cluster import apply_llm_job_result

        await apply_llm_job_result(db, result.id)
    await db.commit()
    return stored


@router.post("/audit")
@limiter.limit(settings.rate_limit_agent)
async def submit_audit(
    request: Request,
    report: AgentAuditReport,
    db: AsyncSession = Depends(get_db),
    authorization: str | None = Header(None),
):
    """One telemetry point for an enrolled Linux host. Unknown hosts are ignored."""
    _ = request
    hn = report.hostname.strip()
    await verify_agent_token(db, authorization, hn, any_host=True)
    result = await record_audit_sample(db, hn, report.model_dump())
    await db.commit()
    return result
