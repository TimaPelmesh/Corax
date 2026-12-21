"""Goal-loop: build_goal, critique, planner, scratchpad, and streamed trace."""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, patch

import pytest

from app.wikirag_goal import (
    AgentObservation,
    answer_is_fact_dump,
    build_goal,
    build_scratchpad_messages,
    compose_checked_answer,
    critique_enough,
    decide_next_action,
    run_goal_agent_loop,
)
from app.wikirag_lm import LmChatResult


def test_build_goal_printers_low_toner():
    goal = build_goal("какие принтеры без тонера", focus="printers")
    assert goal.focus == "printers"
    assert "тонер" in goal.text.lower() or "принтер" in goal.text.lower()
    assert any("≤5%" in c or "5%" in c or "пуст" in c for c in goal.criteria)


def test_build_goal_os_hardware():
    goal = build_goal("какие ПК на Windows 10 с RAM меньше 8", focus="os_hardware")
    assert goal.focus == "os_hardware"
    assert "hostname" in " ".join(goal.criteria).lower() or "ОС" in " ".join(goal.criteria)


def test_critique_enough_asks_for_a_second_printer_source():
    goal = build_goal("принтеры с низким тонером", focus="printers")
    obs = [
        AgentObservation(
            tool="search_printers",
            summary="search_printers: 3 строк",
            facts="### tool:search_printers\n- HP-01 toner=2%\n- HP-02 toner=4%",
            useful=True,
        )
    ]
    ok, msg = critique_enough(goal, obs)
    assert ok is False
    assert "свер" in msg.lower()
    obs.append(
        AgentObservation(
            tool="query_corax",
            summary="снимок",
            facts="### tool:query_corax\nПринтеров в снимке: 2",
            useful=True,
        )
    )
    ok2, msg2 = critique_enough(goal, obs)
    assert ok2 is True
    assert "свер" in msg2.lower()


def test_critique_enough_false_when_empty():
    goal = build_goal("принтеры", focus="printers")
    ok, _ = critique_enough(goal, [])
    assert ok is False
    empty = AgentObservation(
        tool="search_printers",
        summary="пусто",
        facts="### tool:search_printers\n(пусто)",
        useful=False,
    )
    ok2, _ = critique_enough(goal, [empty])
    assert ok2 is False


def test_decide_next_action_printers_then_stop():
    goal = build_goal("принтеры без тонера", focus="printers")
    first = decide_next_action(goal, [], [], iteration=1)
    assert first is not None
    assert first.tool == "search_printers"
    assert first.args.get("toner_lt") == 5

    obs = [
        AgentObservation(
            tool="search_printers",
            summary="ok",
            facts="- HP toner=1%",
            useful=True,
        )
    ]
    nxt = decide_next_action(goal, obs, ["search_printers"], iteration=2)
    assert nxt is not None
    assert nxt.tool == "query_corax"
    obs.append(
        AgentObservation(tool="query_corax", summary="снимок", facts="Принтеров в снимке: 1", useful=True)
    )
    assert decide_next_action(goal, obs, ["search_printers", "query_corax"], iteration=3) is None


def test_decide_next_action_software_uses_catalog_first():
    goal = build_goal("где установлен Chrome", focus="software")
    first = decide_next_action(goal, [], [], iteration=1)
    assert first is not None
    assert first.tool == "search_software_catalog"


def test_decide_next_action_risks_uses_overview():
    goal = build_goal("какие риски по парку", focus="risks")
    first = decide_next_action(goal, [], [], iteration=1)
    assert first is not None
    assert first.tool == "get_risk_overview"


def test_critique_enough_for_software_catalog():
    goal = build_goal("Chrome на ПК", focus="software")
    obs = [
        AgentObservation(
            tool="search_software_catalog",
            summary="ok",
            facts="### tool:search_software_catalog\n- Google Chrome: 12 ПК",
            useful=True,
        )
    ]
    ok, _ = critique_enough(goal, obs)
    assert ok is False
    obs.append(
        AgentObservation(
            tool="search_computers",
            summary="ok",
            facts="### tool:search_computers\n- PC-01 os=Windows 10",
            useful=True,
        )
    )
    ok2, _ = critique_enough(goal, obs)
    assert ok2 is True


def test_scratchpad_contains_goal_observe_facts():
    goal = build_goal("список принтеров", focus="printers")
    obs = [
        AgentObservation(
            tool="search_printers",
            summary="search_printers: 1 строк",
            facts="### tool:search_printers\n- OFFICE-HP toner=3%",
            useful=True,
        )
    ]
    msgs = build_scratchpad_messages(goal, obs)
    user = msgs[-1]["content"]
    assert "Цель:" in user
    assert "Уже сделано:" in user
    assert "Факты:" in user
    assert "OFFICE-HP" in user
    assert "Вопрос:" in user


@pytest.mark.asyncio
async def test_goal_loop_emits_trace_and_retries_refusal():
    steps: list[dict[str, Any]] = []
    calls = {"n": 0}

    async def on_step(payload: dict[str, Any]) -> None:
        steps.append(payload)

    async def fake_exec(name, args, **kwargs):
        assert name in {"search_printers", "query_corax"}
        if name == "query_corax":
            return "### tool:query_corax\nПринтеров в снимке: 2.", []
        return (
            "### tool:search_printers\nПод фильтр: 2. Показано: 2.\n- P1 toner=2%\n- P2 toner=4%",
            [],
        )

    async def fake_raw(messages, **kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            return LmChatResult(
                content="В контексте нет информации.",
                model="test",
                tool_calls=[],
                finish_reason="stop",
                raw_message={},
            )
        return LmChatResult(
            content="Вывод: P1 и P2 почти без тонера.",
            model="test",
            tool_calls=[],
            finish_reason="stop",
            raw_message={},
        )

    with (
        patch("app.wikirag_goal._execute_tool", new=fake_exec),
        patch("app.wikirag_goal.lm_studio_chat_raw", new=fake_raw),
        patch("app.wikirag_goal.classify_wikirag_question", return_value="printers"),
    ):
        result = await run_goal_agent_loop(
            db=AsyncMock(),
            question="какие принтеры без тонера",
            documents=[],
            include_corax=True,
            on_step=on_step,
        )

    assert result.path == "goal"
    assert "search_printers" in result.tools_used
    assert len(result.trace) >= 3
    kinds = [s["kind"] for s in result.trace]
    assert "goal" in kinds
    assert "tool" in kinds
    assert "observe" in kinds
    assert "critique" in kinds
    assert "answer" in kinds
    assert len(steps) >= 3
    assert "P1" in result.content or "тонер" in result.content.lower()
    assert calls["n"] >= 2
    assert "query_corax" in result.tools_used


def test_fact_dump_is_replaced_by_a_conclusion():
    raw = "\n".join(
        [
            "- printer_id=1 name=HP-1 toner=2% ip=10.0.0.1",
            "- printer_id=2 name=HP-2 toner=4% ip=10.0.0.2",
            "- printer_id=3 name=HP-3 toner=1% ip=10.0.0.3",
        ]
    )
    assert answer_is_fact_dump(raw) is True
    assert answer_is_fact_dump("Под вопрос попали HP-1 и HP-2, тонер почти на нуле.") is False
    goal = build_goal("какие принтеры без тонера", focus="printers")
    text = compose_checked_answer(
        goal,
        [
            AgentObservation(tool="search_printers", summary="2", facts=raw, useful=True),
            AgentObservation(
                tool="query_corax",
                summary="снимок",
                facts="### tool:query_corax\n- name=OTHER toner=90%",
                useful=True,
            ),
        ],
    )
    assert "printer_id=" not in text
    assert "HP-1" in text
    assert "OTHER" not in text
    assert text.startswith("Под вопрос попало принтеров:")
    assert "Проверено по:" in text
