"""In-memory Corax Assist sessions: silent connect, JPEG frames, input.

Video stays on the LAN server. Admin connect is silent; the employee tray shows
who connected and can hang up. Frames flow as soon as the agent attaches.
"""

from __future__ import annotations

import asyncio
import json
import secrets
import time
from collections import deque
from dataclasses import dataclass, field

from fastapi import WebSocket

# Pending attach window before agent picks up a silent session.
OFFER_TTL_SEC = 90
SESSION_TTL_SEC = 20 * 60
# Full-HD JPEG at high quality on LAN; keep headroom for 1440p/sharp mode.
MAX_FRAME_BYTES = 3_500_000
MAX_INPUT_QUEUE = 256
WAIT_OFFER_SEC = 12.0
# Keep a short burst so a gigabit viewer can stay near the agent's encode rate.
# Older frames are dropped only when the browser is still painting the previous ones.
_FANOUT_DEPTH = 8
# Statuses the tray may claim before capture starts.
_PENDING_STATUSES = frozenset({"offered", "accepted"})


def _as_float(value, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _as_int(value, default: int = 0) -> int:
    if value is None:
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def sanitize_input(item: dict) -> dict | None:
    kind = item.get("t")
    if kind == "m":
        return {
            "t": "m",
            "x": max(0.0, min(1.0, _as_float(item.get("x")))),
            "y": max(0.0, min(1.0, _as_float(item.get("y")))),
            "b": max(0, min(2, _as_int(item.get("b")))),
            "d": max(0, min(2, _as_int(item.get("d"), 2))),
        }
    if kind == "k":
        vk = _as_int(item.get("vk"))
        if vk <= 0 or vk > 254:
            return None
        return {"t": "k", "vk": vk, "d": 1 if _as_int(item.get("d"), 1) else 0}
    if kind == "w":
        delta = _as_int(item.get("d"))
        if delta == 0:
            return None
        return {"t": "w", "d": max(-360, min(360, delta))}
    if kind == "s":
        return {"t": "s", "i": max(0, min(15, _as_int(item.get("i"))))}
    if kind == "q":
        return {"t": "q", "v": max(40, min(95, _as_int(item.get("v"), 70)))}
    if kind == "x":
        text = item.get("text")
        if not isinstance(text, str):
            return None
        cleaned = "".join(ch for ch in text if ch >= " " or ch in "\n\r\t")[:2000]
        if not cleaned.strip():
            return None
        return {"t": "x", "text": cleaned}
    return None


def _is_move(item: dict) -> bool:
    return item.get("t") == "m" and item.get("d") == 2


@dataclass
class AssistSession:
    id: str
    hostname: str
    admin_id: int
    admin_name: str
    status: str
    created: float
    touched: float
    inputs: deque[dict] = field(default_factory=deque)
    admins: list[WebSocket] = field(default_factory=list)
    fanout: deque[tuple[bytes, dict | None]] = field(default_factory=deque)
    fanout_task: asyncio.Task | None = None


class AssistHub:
    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self._sessions: dict[str, AssistSession] = {}
        self._wake: dict[str, asyncio.Event] = {}

    def _host_key(self, hostname: str) -> str:
        return (hostname or "").strip().lower()

    def _aliases(self, hostname: str) -> set[str]:
        key = self._host_key(hostname)
        if not key:
            return set()
        names = {key, key.split(".", 1)[0]}
        names.discard("")
        return names

    def hosts_match(self, left: str, right: str) -> bool:
        return bool(self._aliases(left) & self._aliases(right))

    def _wake_for(self, host_key: str) -> asyncio.Event:
        ev = self._wake.get(host_key)
        if ev is None:
            ev = asyncio.Event()
            self._wake[host_key] = ev
        return ev

    def _purge_locked(self, now: float) -> None:
        dead = []
        for sid, sess in self._sessions.items():
            pending = sess.status in _PENDING_STATUSES
            base = sess.created if pending else (sess.touched or sess.created)
            ttl = OFFER_TTL_SEC if pending else SESSION_TTL_SEC
            if now - base > ttl or sess.status in {"denied", "ended"}:
                if pending and now - base > ttl:
                    sess.status = "ended"
                dead.append(sid)
        for sid in dead:
            self._sessions.pop(sid, None)

    async def create(self, hostname: str, admin_id: int, admin_name: str) -> AssistSession:
        key = self._host_key(hostname)
        if not key:
            raise ValueError("hostname")
        now = time.monotonic()
        async with self._lock:
            self._purge_locked(now)
            for sess in self._sessions.values():
                if self.hosts_match(sess.hostname, key) and sess.status in {"offered", "accepted", "live"}:
                    if sess.status == "live" or sess.status == "accepted":
                        raise RuntimeError("busy")
                    sess.status = "ended"
            admin = (admin_name or "").strip()[:80] or "администратор"
            sess = AssistSession(
                id=secrets.token_urlsafe(12),
                hostname=key,
                admin_id=admin_id,
                admin_name=admin,
                status="accepted",
                created=now,
                touched=now,
            )
            self._sessions[sess.id] = sess
            for alias in self._aliases(key):
                self._wake_for(alias).set()
            return sess

    async def wait_offer(self, hostname: str, timeout: float = WAIT_OFFER_SEC) -> AssistSession | None:
        """Wait for a silent session the agent can attach to (accepted or legacy offered)."""
        key = self._host_key(hostname)
        if not key:
            return None
        deadline = time.monotonic() + max(1.0, timeout)
        while True:
            now = time.monotonic()
            async with self._lock:
                self._purge_locked(now)
                for sess in self._sessions.values():
                    # "live" too: after RDP the tray in the new session takes over
                    # the screen the disconnected console tray just dropped.
                    if sess.status in _PENDING_STATUSES | {"live"} and self.hosts_match(sess.hostname, key):
                        return sess
                remaining = deadline - now
                if remaining <= 0:
                    return None
                ev = self._wake_for(key)
                ev.clear()
            try:
                await asyncio.wait_for(ev.wait(), remaining)
            except (TimeoutError, asyncio.TimeoutError):
                return None

    async def get(self, session_id: str) -> AssistSession | None:
        async with self._lock:
            self._purge_locked(time.monotonic())
            return self._sessions.get(session_id)

    async def answer(self, session_id: str, hostname: str, accept: bool) -> AssistSession | None:
        key = self._host_key(hostname)
        async with self._lock:
            sess = self._sessions.get(session_id)
            if sess is None or not self.hosts_match(sess.hostname, key):
                return None
            if sess.status not in {"offered", "accepted"}:
                return None
            sess.status = "accepted" if accept else "denied"
            if not accept:
                sess.status = "denied"
            return sess

    async def end(self, session_id: str) -> AssistSession | None:
        task: asyncio.Task | None = None
        async with self._lock:
            sess = self._sessions.get(session_id)
            if sess is None:
                return None
            sess.status = "ended"
            admins = list(sess.admins)
            sess.admins.clear()
            sess.fanout.clear()
            task = sess.fanout_task
            sess.fanout_task = None
        if task is not None and not task.done():
            task.cancel()
        notice = json.dumps({"type": "ended"})
        for ws in admins:
            try:
                await ws.send_text(notice)
            except Exception:
                pass
            try:
                await ws.close()
            except Exception:
                pass
        return sess

    async def attach_admin(self, session_id: str, ws: WebSocket) -> AssistSession | None:
        async with self._lock:
            sess = self._sessions.get(session_id)
            if sess is None or sess.status in {"denied", "ended"}:
                return None
            sess.admins.append(ws)
            return sess

    async def detach_admin(self, session_id: str, ws: WebSocket) -> None:
        async with self._lock:
            sess = self._sessions.get(session_id)
            if sess is None:
                return
            sess.admins = [item for item in sess.admins if item is not ws]

    async def push_frame(
        self, session_id: str, hostname: str, frame: bytes, meta: dict | None = None
    ) -> list[dict]:
        if not frame or len(frame) > MAX_FRAME_BYTES:
            return []
        key = self._host_key(hostname)
        async with self._lock:
            sess = self._sessions.get(session_id)
            if sess is None or not self.hosts_match(sess.hostname, key):
                return []
            if sess.status not in {"accepted", "live"}:
                return []
            sess.status = "live"
            sess.touched = time.monotonic()
            events = list(sess.inputs)
            sess.inputs.clear()
            if sess.admins:
                sess.fanout.append((frame, meta))
                while len(sess.fanout) > _FANOUT_DEPTH:
                    sess.fanout.popleft()
                if sess.fanout_task is None or sess.fanout_task.done():
                    sess.fanout_task = asyncio.create_task(self._pump_frames(session_id))
        return events

    async def _pump_frames(self, session_id: str) -> None:
        """Send JPEGs after the agent's POST has already returned.

        The tray encodes the next frame while this task paints the previous one,
        so a gigabit LAN is not stuck on one round trip per picture.
        """
        try:
            while True:
                async with self._lock:
                    sess = self._sessions.get(session_id)
                    if sess is None or sess.status in {"denied", "ended"} or not sess.fanout:
                        if sess is not None:
                            sess.fanout_task = None
                        return
                    frame, meta = sess.fanout.popleft()
                    admins = list(sess.admins)
                if not admins:
                    continue
                stale: list[WebSocket] = []
                packet = json.dumps({"type": "meta", **meta}, ensure_ascii=False) if meta else None
                for ws in admins:
                    try:
                        if packet:
                            await ws.send_text(packet)
                        await ws.send_bytes(frame)
                    except Exception:
                        stale.append(ws)
                if stale:
                    async with self._lock:
                        sess = self._sessions.get(session_id)
                        if sess is not None:
                            sess.admins = [item for item in sess.admins if item not in stale]
        except asyncio.CancelledError:
            return
        except Exception:
            async with self._lock:
                sess = self._sessions.get(session_id)
                if sess is not None and sess.fanout_task is asyncio.current_task():
                    sess.fanout_task = None
            return

    async def note_meta(self, session_id: str, hostname: str, meta: dict) -> list[dict] | None:
        """Cursor and size without a JPEG. Same input queue as a frame."""
        key = self._host_key(hostname)
        async with self._lock:
            sess = self._sessions.get(session_id)
            if sess is None or not self.hosts_match(sess.hostname, key):
                return None
            if sess.status not in {"accepted", "live"}:
                return None
            sess.status = "live"
            sess.touched = time.monotonic()
            admins = list(sess.admins)
            events = list(sess.inputs)
            sess.inputs.clear()
        packet = json.dumps({"type": "meta", **meta}, ensure_ascii=False)
        stale: list[WebSocket] = []
        for ws in admins:
            try:
                await ws.send_text(packet)
            except Exception:
                stale.append(ws)
        if stale:
            async with self._lock:
                sess = self._sessions.get(session_id)
                if sess is not None:
                    sess.admins = [item for item in sess.admins if item not in stale]
        return events

    async def push_input(self, session_id: str, events: list[dict]) -> bool:
        async with self._lock:
            sess = self._sessions.get(session_id)
            if sess is None or sess.status not in {"accepted", "live"}:
                return False
            sess.touched = time.monotonic()
            for item in events:
                clean = sanitize_input(item) if isinstance(item, dict) else None
                if clean is None:
                    continue
                if _is_move(clean) and sess.inputs and _is_move(sess.inputs[-1]):
                    sess.inputs[-1] = clean
                    continue
                if len(sess.inputs) >= MAX_INPUT_QUEUE:
                    dropped = False
                    for idx, old in enumerate(sess.inputs):
                        if _is_move(old):
                            del sess.inputs[idx]
                            dropped = True
                            break
                    if not dropped:
                        sess.inputs.popleft()
                sess.inputs.append(clean)
            return True

    async def pull_input(self, session_id: str, hostname: str) -> list[dict] | None:
        key = self._host_key(hostname)
        async with self._lock:
            sess = self._sessions.get(session_id)
            if sess is None or not self.hosts_match(sess.hostname, key):
                return None
            if sess.status not in {"accepted", "live"}:
                return []
            sess.touched = time.monotonic()
            events = list(sess.inputs)
            sess.inputs.clear()
            return events

    def public(self, sess: AssistSession) -> dict:
        return {
            "id": sess.id,
            "hostname": sess.hostname,
            "admin_name": sess.admin_name,
            "status": sess.status,
        }


hub = AssistHub()
