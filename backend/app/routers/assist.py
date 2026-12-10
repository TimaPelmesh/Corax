from __future__ import annotations

import json
import logging

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.assist_hub import MAX_FRAME_BYTES, WAIT_OFFER_SEC, hub
from app.auth import get_current_editor_or_superuser, get_current_user
from app.database import AsyncSessionLocal, get_db
from app.diagram_live import user_from_access_token
from app.models import User
from app.remote_assist_policy import can_remote_assist, deny_detail
from app.routers.agent import verify_agent_token

router = APIRouter(prefix="/assist", tags=["assist"])
log = logging.getLogger("corax.assist")

_AUTH_TTL_SEC = 20.0
_auth_ok: dict[tuple[str, str], float] = {}


async def _verify_assist_hot(authorization: str | None, hostname: str) -> None:
    """Frame and cursor posts skip a database lookup for a few seconds after a good token."""
    import time

    token = ""
    if authorization and authorization.startswith("Bearer "):
        token = authorization.removeprefix("Bearer ").strip()
    key = (token[-48:], (hostname or "").strip().lower())
    now = time.monotonic()
    fresh = _auth_ok.get(key)
    if token and fresh and fresh > now:
        return
    async with AsyncSessionLocal() as db:
        await verify_agent_token(db, authorization, hostname)
    if len(_auth_ok) > 256:
        _auth_ok.clear()
    _auth_ok[key] = now + _AUTH_TTL_SEC


class AssistStartBody(BaseModel):
    hostname: str = Field(min_length=1, max_length=255)


class AssistAnswerBody(BaseModel):
    accept: bool
    hostname: str = Field(min_length=1, max_length=255)


def _display_name(user: User) -> str:
    name = (user.full_name or "").strip()
    return name or (user.username or "").strip() or "администратор"


def _frame_meta(request: Request) -> dict:
    q = request.query_params

    def _num(name: str, cast, default):
        raw = (q.get(name) or "").strip()
        if not raw:
            return default
        try:
            return cast(raw)
        except (TypeError, ValueError):
            return default

    screens: list[dict] = []
    raw_screens = (q.get("screens") or "").strip()
    for i, item in enumerate(raw_screens.split(",")):
        part = item.strip()
        if not part:
            continue
        primary = part.endswith("p")
        if primary:
            part = part[:-1]
        if "x" not in part:
            continue
        w_s, h_s = part.split("x", 1)
        try:
            screens.append({"i": i, "w": int(w_s), "h": int(h_s), "p": primary})
        except ValueError:
            continue
    meta = {
        "mon": _num("mon", int, 0),
        "mc": _num("mc", int, len(screens) or 1),
        "cx": _num("cx", float, 0.0),
        "cy": _num("cy", float, 0.0),
        "cv": _num("cv", int, 0),
        "sd": _num("sd", int, 0),
        "w": _num("w", int, 0),
        "h": _num("h", int, 0),
        "mw": _num("mw", int, 0),
        "mh": _num("mh", int, 0),
        "screens": screens,
    }
    return meta


@router.get("/access")
async def assist_access(
    hostname: str | None = Query(default=None, max_length=255),
    computer_id: int | None = Query(default=None, ge=1),
    current: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """UI probe: whether the current panel user may start Assist on this PC."""
    host = (hostname or "").strip() or None
    if not host and not computer_id:
        raise HTTPException(status_code=400, detail="Нужен hostname или computer_id")
    allowed, reason = await can_remote_assist(
        db, current, computer_id=computer_id, hostname=host
    )
    return {
        "allowed": allowed,
        "reason": reason or None,
        "detail": None if allowed else deny_detail(reason),
    }


@router.post("/sessions")
async def start_session(
    body: AssistStartBody,
    current: User = Depends(get_current_editor_or_superuser),
    db: AsyncSession = Depends(get_db),
):
    allowed, reason = await can_remote_assist(db, current, hostname=body.hostname)
    if not allowed:
        raise HTTPException(status_code=403, detail=deny_detail(reason))
    try:
        sess = await hub.create(body.hostname, current.id, _display_name(current))
    except ValueError:
        raise HTTPException(status_code=400, detail="Нужно имя компьютера") from None
    except RuntimeError:
        raise HTTPException(status_code=409, detail="На этом ПК уже идёт Assist") from None
    log.info(
        "assist start id=%s host=%s admin_id=%s admin=%s",
        sess.id,
        sess.hostname,
        sess.admin_id,
        sess.admin_name,
    )
    return hub.public(sess)


@router.get("/pending")
async def pending_offer(
    request: Request,
    hostname: str = Query(min_length=1, max_length=255),
    db: AsyncSession = Depends(get_db),
    authorization: str | None = Header(None),
):
    _ = request
    await verify_agent_token(db, authorization, hostname)
    sess = await hub.wait_offer(hostname, WAIT_OFFER_SEC)
    if sess is None:
        return {"id": None, "status": "idle"}
    return hub.public(sess)


@router.post("/sessions/{session_id}/answer")
async def answer_session(
    session_id: str,
    body: AssistAnswerBody,
    db: AsyncSession = Depends(get_db),
    authorization: str | None = Header(None),
):
    await verify_agent_token(db, authorization, body.hostname)
    sess = await hub.answer(session_id, body.hostname, body.accept)
    if sess is None:
        raise HTTPException(status_code=404, detail="Сессия Assist не найдена")
    return hub.public(sess)


@router.post("/sessions/{session_id}/end")
async def end_session_admin(session_id: str, current: User = Depends(get_current_editor_or_superuser)):
    sess = await hub.end(session_id)
    if sess is None:
        raise HTTPException(status_code=404, detail="Сессия Assist не найдена")
    log.info(
        "assist end id=%s host=%s by=admin admin_id=%s",
        sess.id,
        sess.hostname,
        current.id,
    )
    return hub.public(sess)


@router.post("/sessions/{session_id}/hangup")
async def hangup_session_agent(
    session_id: str,
    hostname: str = Query(min_length=1, max_length=255),
    db: AsyncSession = Depends(get_db),
    authorization: str | None = Header(None),
):
    await verify_agent_token(db, authorization, hostname)
    sess = await hub.get(session_id)
    if sess is None or not hub.hosts_match(sess.hostname, hostname):
        raise HTTPException(status_code=404, detail="Сессия Assist не найдена")
    ended = await hub.end(session_id)
    log.info(
        "assist hangup id=%s host=%s by=agent admin=%s",
        session_id,
        hostname,
        (ended.admin_name if ended else "") or "",
    )
    return hub.public(ended) if ended else {"id": session_id, "status": "ended"}


@router.post("/sessions/{session_id}/frame")
async def push_frame(
    session_id: str,
    request: Request,
    hostname: str = Query(min_length=1, max_length=255),
    authorization: str | None = Header(None),
):
    await _verify_assist_hot(authorization, hostname)
    body = await request.body()
    if len(body) > MAX_FRAME_BYTES:
        raise HTTPException(status_code=413, detail="Кадр слишком большой")
    sess = await hub.get(session_id)
    if sess is None:
        raise HTTPException(status_code=410, detail="Сессия Assist закрыта")
    events = await hub.push_frame(session_id, hostname, body, _frame_meta(request))
    return {"ok": True, "events": events}


@router.post("/sessions/{session_id}/pulse")
async def pulse_session(
    session_id: str,
    request: Request,
    hostname: str = Query(min_length=1, max_length=255),
    authorization: str | None = Header(None),
):
    """Cursor position without a JPEG. Older agents never call this."""
    await _verify_assist_hot(authorization, hostname)
    sess = await hub.get(session_id)
    if sess is None:
        raise HTTPException(status_code=410, detail="Сессия Assist закрыта")
    events = await hub.note_meta(session_id, hostname, _frame_meta(request))
    if events is None:
        raise HTTPException(status_code=404, detail="Сессия Assist не найдена")
    return {"ok": True, "events": events}


@router.get("/sessions/{session_id}/events")
async def pull_events(
    session_id: str,
    hostname: str = Query(min_length=1, max_length=255),
    authorization: str | None = Header(None),
):
    await _verify_assist_hot(authorization, hostname)
    sess = await hub.get(session_id)
    if sess is None:
        raise HTTPException(status_code=410, detail="Сессия Assist закрыта")
    events = await hub.pull_input(session_id, hostname)
    if events is None:
        raise HTTPException(status_code=404, detail="Сессия Assist не найдена")
    return {"ok": True, "events": events}


@router.websocket("/sessions/{session_id}/live")
async def assist_live(websocket: WebSocket, session_id: str):
    await websocket.accept()
    user = await user_from_access_token(websocket.cookies.get("access_token"))
    if user is None or (not user.is_superuser and (user.role or "") != "editor"):
        await websocket.close(code=4401)
        return
    sess = await hub.attach_admin(session_id, websocket)
    if sess is None:
        await websocket.close(code=4404)
        return
    from app.database import AsyncSessionLocal

    async with AsyncSessionLocal() as db:
        allowed, _reason = await can_remote_assist(db, user, hostname=sess.hostname)
    if not allowed:
        await hub.detach_admin(session_id, websocket)
        await websocket.close(code=4403)
        return
    try:
        await websocket.send_text(json.dumps({"type": "hello", "status": sess.status, "hostname": sess.hostname}))
        while True:
            raw = await websocket.receive_text()
            try:
                packet = json.loads(raw)
            except json.JSONDecodeError:
                continue
            if not isinstance(packet, dict):
                continue
            kind = packet.get("type")
            if kind == "pong" or kind == "ping":
                if kind == "ping":
                    await websocket.send_text(json.dumps({"type": "pong", "t": packet.get("t")}))
                continue
            if kind == "input":
                events = packet.get("events")
                if isinstance(events, list):
                    clean = [item for item in events if isinstance(item, dict)]
                    await hub.push_input(session_id, clean[:32])
            elif kind == "end":
                await hub.end(session_id)
                break
    except WebSocketDisconnect:
        pass
    finally:
        await hub.detach_admin(session_id, websocket)
