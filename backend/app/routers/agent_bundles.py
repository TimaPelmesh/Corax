from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent_bundle import _resolve_agent_token, build_agent_bundle_zip
from app.auth import get_current_superuser
from app.database import get_db
from app.linux_install import InstallError, installer_source, one_command, push_over_ssh
from app.local_ip import advertise_lan_ipv4, list_lan_ipv4, pick_primary_lan_ipv4, _private_ipv4
from app.models import Computer, User
from app.schemas import AgentBundleCreate, AgentBundleLanIpOut, LinuxSshInstallIn, WindowsWinrmInstallIn
from app.windows_install import (
    WindowsInstallError,
    credentials_rejected,
    discard_windows_exe,
    plan_windows_installs,
    push_over_smb,
    push_over_winrm,
    stage_windows_exe,
)

router = APIRouter(prefix="/agent-bundles", tags=["agent-bundles"])


def _host_header_lan_ip(request: Request) -> str | None:
    """If the admin opened the panel via http://192.168.x.x:3000, that Host is the agent target."""
    raw = (request.headers.get("host") or "").strip()
    if not raw:
        return None
    host = raw.rsplit(":", 1)[0].strip().strip("[]")
    if _private_ipv4(host):
        return host
    return None


@router.get("/lan-ip", response_model=AgentBundleLanIpOut)
async def agent_bundle_lan_ip(
    request: Request,
    _: User = Depends(get_current_superuser),
):
    """LAN IPv4 for agent bundle defaults. Never auto-picks Docker bridge (172.17–24.x)."""
    advertised = advertise_lan_ipv4()
    from_host = _host_header_lan_ip(request)
    detected = list_lan_ipv4(include_container_bridges=False)

    preferred = advertised or from_host or pick_primary_lan_ipv4()
    # Do not list container bridges as candidates — they look "valid" and break agent deploys.
    candidates: list[str] = []
    for ip in (preferred, from_host, *detected):
        if ip and ip not in candidates:
            candidates.append(ip)
    return AgentBundleLanIpOut(ip=preferred, candidates=candidates)


@router.post("")
async def create_agent_bundle(
    body: AgentBundleCreate,
    _: User = Depends(get_current_superuser),
    db: AsyncSession = Depends(get_db),
):
    """Собрать агент: один Windows EXE (токен внутри) или ZIP Linux."""
    try:
        data, filename = await build_agent_bundle_zip(db, body)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except IntegrityError as exc:
        raise HTTPException(
            status_code=409,
            detail=(
                "Не удалось создать токен агента (сбой id в PostgreSQL после миграции). "
                "Перезапустите API или выполните: python scripts/fix_pg_sequences.py"
            ),
        ) from exc

    media = (
        "application/vnd.microsoft.portable-executable"
        if filename.lower().endswith(".exe")
        else "application/zip"
    )
    return Response(
        content=data,
        media_type=media,
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
        },
    )


async def _linux_token(db: AsyncSession, body: AgentBundleCreate) -> str:
    prepared = body.model_copy(update={"target": "linux", "create_token": True})
    try:
        token, _created = await _resolve_agent_token(db, prepared)
    except IntegrityError as exc:
        raise HTTPException(
            status_code=409,
            detail=(
                "Не удалось создать токен агента (сбой id в PostgreSQL после миграции). "
                "Перезапустите API или выполните: python scripts/fix_pg_sequences.py"
            ),
        ) from exc
    if not token:
        raise HTTPException(status_code=400, detail="Linux-агенту нужен токен")
    return token


@router.post("/linux-command")
async def linux_install_command(
    body: AgentBundleCreate,
    _: User = Depends(get_current_superuser),
    db: AsyncSession = Depends(get_db),
):
    """One command for the Linux host. The service, interval, and later actions stay on the panel."""
    token = await _linux_token(db, body)
    interval = 60 if body.audit_interval_seconds is None else body.audit_interval_seconds
    try:
        command = one_command(body.server_url, token, interval)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"command": command, "token": token}


@router.post("/linux-ssh")
async def linux_ssh_install(
    body: LinuxSshInstallIn,
    _: User = Depends(get_current_superuser),
    db: AsyncSession = Depends(get_db),
):
    """Install the same agent over SSH. The password is used once and is not stored."""
    token = await _linux_token(db, body)
    interval = 60 if body.audit_interval_seconds is None else body.audit_interval_seconds
    try:
        script = installer_source(body.server_url, token, interval)
        result = await asyncio.to_thread(
            push_over_ssh,
            body.ssh_host,
            body.ssh_port,
            body.ssh_user,
            body.ssh_password,
            script,
            token,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except InstallError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    result["token"] = token
    return result


async def _push_one(body: WindowsWinrmInstallIn, token: str, exe: bytes, host: str) -> dict:
    if body.method == "smb":
        return await asyncio.to_thread(
            push_over_smb,
            host,
            body.winrm_user,
            body.winrm_password,
            exe,
        )
    stage_windows_exe(token, exe)
    try:
        return await asyncio.to_thread(
            push_over_winrm,
            host,
            body.winrm_port,
            body.winrm_user,
            body.winrm_password,
            body.server_url,
            token,
        )
    finally:
        discard_windows_exe(token)


@router.post("/windows-winrm")
async def windows_winrm_install(
    body: WindowsWinrmInstallIn,
    _: User = Depends(get_current_superuser),
    db: AsyncSession = Depends(get_db),
):
    """Install the tray agent on one LAN PC, or on inventory PCs the admin picked.

    The password is used for the push and is not stored. A fleet token is pinned
    to that computer's hostname. A rejected login stops the rest of the batch.
    """
    from app.agent_bundle import _resolve_agent_token
    from app.agent_cpp_build import build_cpp_agent_exe

    if body.scope == "one":
        prepared = body.model_copy(update={"target": "windows", "create_token": True})
        try:
            token, _created = await _resolve_agent_token(db, prepared)
        except IntegrityError as exc:
            raise HTTPException(
                status_code=409,
                detail=(
                    "Не удалось создать токен агента (сбой id в PostgreSQL после миграции). "
                    "Перезапустите API или выполните: python scripts/fix_pg_sequences.py"
                ),
            ) from exc
        if not token:
            raise HTTPException(status_code=400, detail="Агенту нужен токен")
        try:
            exe, _name = build_cpp_agent_exe(prepared, token, quiet=True)
        except (FileNotFoundError, RuntimeError, ValueError) as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc
        try:
            result = await _push_one(body, token, exe, body.winrm_host)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except WindowsInstallError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        result["token"] = token
        return result

    listed = (
        await db.execute(select(Computer.id, Computer.hostname, Computer.ip_address, Computer.os_name))
    ).all()
    try:
        targets = plan_windows_installs(
            [(row[0], row[1], row[2], row[3]) for row in listed],
            scope=body.scope,
            computer_ids=list(body.computer_ids),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    results: list[dict[str, object]] = []
    stopped = False
    for target in targets:
        if stopped:
            results.append(
                {
                    "hostname": target.hostname,
                    "host": target.host,
                    "ok": False,
                    "detail": "Остановлено: учётка не принята, этот компьютер не трогался",
                }
            )
            continue
        prepared = body.model_copy(
            update={
                "target": "windows",
                "create_token": True,
                "allowed_hostname": target.hostname,
                "token_label": f"install {target.hostname}"[:128],
            }
        )
        try:
            token, _created = await _resolve_agent_token(db, prepared)
            if not token:
                raise ValueError("Агенту нужен токен")
            exe, _name = build_cpp_agent_exe(prepared, token, quiet=True)
            pushed = await _push_one(body, token, exe, target.host)
            detail = str(pushed.get("output") or "запущен")
            results.append({"hostname": target.hostname, "host": target.host, "ok": True, "detail": detail})
        except (ValueError, WindowsInstallError, FileNotFoundError, RuntimeError, IntegrityError) as exc:
            if isinstance(exc, IntegrityError):
                await db.rollback()
            detail = str(exc)
            results.append({"hostname": target.hostname, "host": target.host, "ok": False, "detail": detail[:300]})
            if credentials_rejected(detail):
                stopped = True
    installed = sum(1 for row in results if row["ok"])
    failed = len(results) - installed
    lines = [
        f"{row['hostname']} ({row['host']}): {row['detail']}"
        for row in results
    ]
    return {
        "ok": failed == 0 and installed > 0,
        "exit_code": 0 if failed == 0 else 1,
        "output": "\n".join(lines),
        "installed": installed,
        "failed": failed,
        "stopped": stopped,
        "results": results,
    }
