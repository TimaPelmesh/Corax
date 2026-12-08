"""Agent mode: consumables math is deterministic and does not call the model."""

from __future__ import annotations

from datetime import date
from unittest.mock import AsyncMock, patch

import pytest

from app.wikirag_execute import (
    classify_chroma,
    collect_execute_agent,
    horizon_for,
    is_consumables_request,
    is_ticket_delegate,
    order_qty,
    previous_quarter,
    printer_chroma,
    render_consumables_request,
    scale_need,
)


def test_plain_toner_question_is_not_a_job():
    assert is_consumables_request("какие принтеры без тонера") is False
    assert is_consumables_request(
        "заявка на расходные материалы из расчёта на декабрь-январь "
        "на основе расхода прошлого квартала для цветных и чёрно-белых принтеров"
    )


def test_previous_quarter_before_december():
    start, end, label = previous_quarter(date(2026, 12, 8))
    assert start == date(2026, 7, 1)
    assert end == date(2026, 9, 30)
    assert "III" in label
    assert "2026" in label


def test_dec_jan_horizon_in_december():
    label, months, anchor = horizon_for("расход на декабрь-январь", date(2026, 12, 8))
    assert months == 2
    assert anchor == date(2026, 12, 1)
    assert "декабрь 2026" in label
    assert "январь 2027" in label


def test_order_scales_quarter_to_two_months():
    assert scale_need(9, 2) == 6
    assert order_qty(9, 2, 2) == 4
    assert order_qty(0, 5, 2) == 0
    assert scale_need(1, 2) == 1


def test_color_printer_keeps_black_cartridge():
    assert printer_chroma(name="HP", model="M479", supplies=["Black", "Cyan", "Magenta"]) == "color"
    assert printer_chroma(name="LaserJet", model="", supplies=["Black Toner"]) == "mono"
    assert classify_chroma("картридж ч/б") == "mono"
    assert classify_chroma("тонер цветной") == "color"


def test_render_request_recomputes_order():
    text = render_consumables_request(
        "заявка на расходники декабрь-январь для принтеров",
        printers_text=(
            "Сводка цвета: color=1 mono=1 unknown=0\n"
            "- chroma=color | name=ColorJet | toner=40% | ip=10.0.0.2\n"
            "- chroma=mono | name=MonoJet | toner=8% | ip=10.0.0.3\n"
        ),
        warehouse_text=(
            "Сводка склада: color_used=9 color_stock=2 mono_used=6 mono_stock=1 other_used=0 other_stock=0\n"
            "- chroma=color | name=Картридж цвет | used=9 | stock=2\n"
            "- chroma=mono | name=Картридж ч/б | used=6 | stock=1\n"
        ),
        park_text="### tool:query_corax\n- ПК: 12",
        today=date(2026, 12, 8),
    )
    assert "декабрь 2026 — январь 2027" in text
    assert "к заказу 4" in text
    assert "к заказу 3" in text
    assert "ColorJet" in text
    assert "MonoJet" in text
    assert "Картридж цвет" in text
    assert "не языковая модель" in text
    assert "не закрываю" in text


@pytest.mark.asyncio
async def test_consumables_agent_does_not_call_the_model():
    seen: list[str] = []

    async def fake_tool(name, args, **kwargs):
        seen.append(name)
        if name == "query_corax":
            assert args.get("scope") == "park"
            return "### tool:query_corax focus=park\n- ПК: 4\n- Принтеры: 2", []
        if name == "search_printers":
            assert args.get("list_all") is True
            return (
                "Сводка цвета: color=1 mono=1 unknown=0\n"
                "- chroma=color | name=ColorJet | toner=40% | ip=1\n"
                "- chroma=mono | name=MonoJet | toner=8% | ip=2\n",
                [],
            )
        if name == "search_warehouse":
            assert args.get("quarter_start") == "2026-07-01"
            assert args.get("quarter_end") == "2026-09-30"
            return (
                "Сводка склада: color_used=9 color_stock=2 mono_used=6 mono_stock=1 other_used=0 other_stock=0\n"
                "- chroma=color | name=Картридж цвет | used=9 | stock=2\n",
                [],
            )
        raise AssertionError(name)

    async def no_sleep(*_a, **_k):
        return None

    def boom(*_a, **_k):
        raise AssertionError("model must not be called")

    with (
        patch("app.wikirag_execute._run_tool", new=fake_tool),
        patch("app.wikirag_execute.asyncio.sleep", new=no_sleep),
        patch("app.wikirag_goal.lm_studio_chat_raw", new=boom),
    ):
        result = await collect_execute_agent(
            db=AsyncMock(),
            question=(
                "заявка на расходные материалы из расчёта на декабрь-январь "
                "на основе расхода прошлого квартала для цветных и чёрно-белых принтеров"
            ),
            documents=[],
            model="tiny-local",
            today=date(2026, 12, 8),
        )

    assert seen == ["query_corax", "search_printers", "search_warehouse"]
    assert result.path == "execute"
    assert result.tools_used[0] == "list_tools"
    assert "search_warehouse" in result.tools_used
    assert "к заказу 4" in result.content
    assert result.model == "tiny-local"
    kinds = [step["kind"] for step in result.stats["trace"]]
    assert kinds[0] == "goal"
    assert "tool" in kinds
    assert "answer" in kinds


@pytest.mark.asyncio
async def test_generic_agent_reads_tools_and_park_then_goal_loop():
    async def fake_tool(name, args, **kwargs):
        assert name == "query_corax"
        assert args.get("scope") == "park"
        return "### tool:query_corax\n- ПК: 3", []

    async def fake_goal(**kwargs):
        yield (
            "done",
            {
                "content": "В парке три ПК.",
                "model": "m",
                "tools_used": ["search_computers"],
                "sources": [],
                "rounds": 1,
                "path": "goal",
                "focus": "os_hardware",
                "goal": {},
                "trace": [
                    {
                        "id": "s1",
                        "kind": "goal",
                        "title": "ПК",
                        "detail": "",
                        "status": "done",
                        "iteration": 0,
                    }
                ],
            },
        )

    async def no_sleep(*_a, **_k):
        return None

    with (
        patch("app.wikirag_execute._run_tool", new=fake_tool),
        patch("app.wikirag_execute.asyncio.sleep", new=no_sleep),
        patch("app.wikirag_goal._iter_goal_live", new=fake_goal),
    ):
        result = await collect_execute_agent(
            db=AsyncMock(),
            question="какие ПК на Windows 10",
            documents=[],
        )

    assert result.content == "В парке три ПК."
    assert result.tools_used[:2] == ["list_tools", "query_corax"]
    assert "search_computers" in result.tools_used
    ids = [step["id"] for step in result.stats["trace"]]
    assert "s1" in ids
    assert any(str(i).startswith("a") for i in ids)


def _delegate_message(*, title: str, description: str = "—", computer: str = "—") -> str:
    return "\n".join(
        [
            "[[corax-delegate]]",
            "Номер: #12",
            f"Заголовок: {title}",
            f"Описание: {description}",
            "Инициатор: Иванов",
            "Категория: —",
            "Статус: Открыта",
            "Приоритет: Обычный",
            "Ответственные: —",
            f"Компьютер: {computer}",
            "Место: —",
            "Разбери заявку. Статус не меняй и заявку не закрывай.",
        ]
    )


def test_delegate_marker_is_not_a_plain_question():
    assert is_ticket_delegate("какие принтеры без тонера") is False
    assert is_ticket_delegate(_delegate_message(title="Принтер не печатает")) is True


@pytest.mark.asyncio
async def test_delegate_reads_ticket_and_does_not_close_it():
    seen: list[str] = []

    async def fake_tool(name, args, **kwargs):
        seen.append(name)
        if name == "search_tickets":
            assert "печатает" in args.get("query", "")
            return "### tool:search_tickets\n- #12 [open/normal] Принтер не печатает", []
        if name == "get_computer":
            assert args.get("hostnames") == ["PC-1"]
            return "### tool:get_computer\n- hostname=PC-1", []
        if name == "search_wiki":
            return "### tool:search_wiki\n- очередь печати", []
        raise AssertionError(name)

    async def no_sleep(*_a, **_k):
        return None

    def boom(*_a, **_k):
        raise AssertionError("model must not be called")

    with (
        patch("app.wikirag_execute._run_tool", new=fake_tool),
        patch("app.wikirag_execute.asyncio.sleep", new=no_sleep),
        patch("app.wikirag_goal.lm_studio_chat_raw", new=boom),
    ):
        result = await collect_execute_agent(
            db=AsyncMock(),
            question=_delegate_message(title="Принтер не печатает", computer="PC-1"),
            documents=[],
            model="tiny-local",
        )

    assert seen == ["search_tickets", "get_computer", "search_wiki"]
    assert "search_warehouse" not in result.tools_used
    assert "не закрываю" in result.content
    assert "Заявка остаётся открытой" in result.content
    assert "#12" in result.content
    assert result.model == "tiny-local"
    kinds = [step["kind"] for step in result.stats["trace"]]
    assert kinds.index("plan") < kinds.index("tool")


@pytest.mark.asyncio
async def test_delegated_consumables_still_uses_the_calculator():
    seen: list[str] = []

    async def fake_tool(name, args, **kwargs):
        seen.append(name)
        if name == "query_corax":
            return "### tool:query_corax\n- ПК: 1", []
        if name == "search_printers":
            return (
                "Сводка цвета: color=1 mono=0 unknown=0\n"
                "- chroma=color | name=ColorJet | toner=40% | ip=1\n",
                [],
            )
        if name == "search_warehouse":
            return (
                "Сводка склада: color_used=9 color_stock=2 mono_used=0 mono_stock=0 other_used=0 other_stock=0\n"
                "- chroma=color | name=Картридж цвет | used=9 | stock=2\n",
                [],
            )
        raise AssertionError(name)

    async def no_sleep(*_a, **_k):
        return None

    with (
        patch("app.wikirag_execute._run_tool", new=fake_tool),
        patch("app.wikirag_execute.asyncio.sleep", new=no_sleep),
        patch("app.wikirag_goal.lm_studio_chat_raw", side_effect=AssertionError("model")),
    ):
        result = await collect_execute_agent(
            db=AsyncMock(),
            question=_delegate_message(
                title=(
                    "заявка на расходные материалы из расчёта на декабрь-январь "
                    "для цветных и чёрно-белых принтеров"
                )
            ),
            documents=[],
            today=date(2026, 12, 8),
        )

    assert seen == ["query_corax", "search_printers", "search_warehouse"]
    assert "к заказу 4" in result.content
    assert "не закрываю" in result.content
