from __future__ import annotations

import pytest

from app.assist_hub import AssistHub


@pytest.mark.asyncio
async def test_silent_create_wait_and_busy():
    hub = AssistHub()
    sess = await hub.create("PC-LAB-01", 7, "Иван")
    assert sess.status == "accepted"
    pending = await hub.wait_offer("pc-lab-01", timeout=0.2)
    assert pending is not None
    assert pending.id == sess.id
    assert pending.admin_name == "Иван"
    assert pending.status == "accepted"

    with pytest.raises(RuntimeError):
        await hub.create("pc-lab-01", 8, "Пётр")

    events = await hub.push_frame(sess.id, "PC-LAB-01", b"jpeg-bytes", {"mon": 0, "mc": 1})
    assert events == []
    live = await hub.get(sess.id)
    assert live is not None
    assert live.status == "live"
    handoff = await hub.wait_offer("PC-LAB-01", timeout=0.2)
    assert handoff is not None
    assert handoff.id == sess.id
    assert handoff.status == "live"

    await hub.push_input(sess.id, [{"t": "m", "x": 0.5, "y": 0.5, "b": 0, "d": 2}])
    queued = await hub.push_frame(sess.id, "PC-LAB-01", b"next")
    assert queued == [{"t": "m", "x": 0.5, "y": 0.5, "b": 0, "d": 2}]


@pytest.mark.asyncio
async def test_frame_returns_input_without_a_viewer():
    hub = AssistHub()
    sess = await hub.create("PC-FAST", 1, "Анна")
    await hub.push_input(sess.id, [{"t": "k", "vk": 67, "d": 1}, {"t": "k", "vk": 67, "d": 0}])
    events = await hub.push_frame(sess.id, "PC-FAST", b"jpeg")
    assert events == [{"t": "k", "vk": 67, "d": 1}, {"t": "k", "vk": 67, "d": 0}]
    assert sess.fanout_task is None
    assert sess.status == "live"


@pytest.mark.asyncio
async def test_input_coalesces_moves_and_keeps_clicks():
    hub = AssistHub()
    sess = await hub.create("PC-LAB-02", 1, "Анна")
    assert sess.status == "accepted"
    await hub.push_frame(sess.id, "PC-LAB-02", b"jpeg")
    await hub.push_input(
        sess.id,
        [
            {"t": "m", "x": 0.1, "y": 0.1, "b": 0, "d": 2},
            {"t": "m", "x": 0.2, "y": 0.2, "b": 0, "d": 2},
            {"t": "m", "x": 0.3, "y": 0.3, "b": 0, "d": 1},
            {"t": "m", "x": 0.3, "y": 0.3, "b": 0, "d": 0},
        ],
    )
    events = await hub.pull_input(sess.id, "PC-LAB-02")
    assert events == [
        {"t": "m", "x": 0.2, "y": 0.2, "b": 0, "d": 2},
        {"t": "m", "x": 0.3, "y": 0.3, "b": 0, "d": 1},
        {"t": "m", "x": 0.3, "y": 0.3, "b": 0, "d": 0},
    ]
    empty = await hub.pull_input(sess.id, "PC-LAB-02")
    assert empty == []
    assert await hub.pull_input(sess.id, "OTHER-PC") is None

    await hub.end(sess.id)
    gone = await hub.get(sess.id)
    assert gone is None or gone.status == "ended"


@pytest.mark.asyncio
async def test_short_hostname_matches_fqdn():
    hub = AssistHub()
    sess = await hub.create("pc-lab-01.office.lan", 1, "Анна")
    pending = await hub.wait_offer("PC-LAB-01", timeout=0.2)
    assert pending is not None
    assert pending.id == sess.id
    assert pending.status == "accepted"


@pytest.mark.asyncio
async def test_legacy_answer_still_works_on_accepted():
    hub = AssistHub()
    sess = await hub.create("PC-LEGACY", 1, "Олег")
    answered = await hub.answer(sess.id, "PC-LEGACY", True)
    assert answered is not None
    assert answered.status == "accepted"
    denied = await hub.create("PC-DENY", 2, "Олег")
    # Force legacy offered path for deny coverage.
    denied.status = "offered"
    result = await hub.answer(denied.id, "PC-DENY", False)
    assert result is not None
    assert result.status == "denied"


@pytest.mark.asyncio
async def test_idle_wait_times_out():
    hub = AssistHub()
    pending = await hub.wait_offer("nobody", timeout=0.15)
    assert pending is None


@pytest.mark.asyncio
async def test_live_session_expires_from_last_activity():
    import time

    hub = AssistHub()
    sess = await hub.create("PC-TTL", 1, "Анна")
    await hub.push_frame(sess.id, "PC-TTL", b"jpeg")
    sess.created = time.monotonic() - 4000
    sess.touched = time.monotonic()
    assert (await hub.get(sess.id)) is not None
    sess.touched = time.monotonic() - 4000
    assert await hub.get(sess.id) is None


@pytest.mark.asyncio
async def test_pulse_returns_pasted_text():
    from app.assist_hub import sanitize_input

    assert sanitize_input({"t": "x", "text": "  "}) is None
    hub = AssistHub()
    sess = await hub.create("PC-TEXT", 1, "Анна")
    await hub.push_frame(sess.id, "PC-TEXT", b"jpeg")
    await hub.push_input(sess.id, [{"t": "x", "text": "C:\\temp"}])
    events = await hub.note_meta(sess.id, "PC-TEXT", {"cx": 0.2, "cy": 0.3, "cv": 1, "w": 800, "h": 600})
    assert events == [{"t": "x", "text": "C:\\temp"}]
