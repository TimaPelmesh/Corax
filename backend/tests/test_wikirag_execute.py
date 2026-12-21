"""Agent mode: consumables math is deterministic and does not call the model."""

from __future__ import annotations

from datetime import date
from unittest.mock import AsyncMock, patch

import pytest

from app.wikirag_execute import (
    PLAYBOOKS,
    ROUTE_PRIORITY,
    acceptance_hides_success,
    build_execute_goal,
    classify_chroma,
    collect_execute_agent,
    horizon_for,
    is_consumables_request,
    is_ticket_delegate,
    iter_execute_agent,
    order_figures,
    order_qty,
    previous_quarter,
    printer_chroma,
    render_consumables_request,
    resolve_execute_question,
    route_playbook,
    scale_need,
)
from app.wikirag_tools import RagSource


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
    assert "прочее" in text.lower()
    assert "Кабель" not in text


def test_printer_request_leaves_other_stock_out():
    text = render_consumables_request(
        "заявка на картриджи для принтеров",
        printers_text=(
            "Сводка цвета: color=1 mono=0 unknown=0\n"
            "- chroma=color | name=ColorJet | toner=40% | ip=1\n"
        ),
        warehouse_text=(
            "Сводка склада: color_used=9 color_stock=2 mono_used=0 mono_stock=0 other_used=20 other_stock=15\n"
            "- chroma=color | name=Картридж цвет | used=9 | stock=2\n"
            "- chroma=other | name=Кабель HDMI | used=20 | stock=15\n"
        ),
        park_text="- ПК: 12",
        today=date(2026, 12, 8),
    )
    assert "Кабель" not in text
    assert "Прочие" not in text
    assert "к заказу 4" in text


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

    assert seen == ["search_printers", "search_warehouse"]
    assert result.path == "execute"
    assert result.tools_used[0] == "search_printers"
    assert "list_tools" not in result.tools_used
    assert "search_warehouse" in result.tools_used
    assert "скачать" in result.content
    assert result.stats["file"]["name"] == "corax-zayavka.xlsx"
    assert "к заказу 4" in result.content
    assert result.stats["acceptance"]["passed"] is True
    assert result.stats["complete"] is True
    assert result.stats["goal"]["intent"] == "order_consumables"
    assert result.stats["goal"]["prohibitions"] == ["change_status", "open_network"]
    assert acceptance_hides_success(result.content, result.stats["acceptance"])
    assert result.model == "tiny-local"
    kinds = [step["kind"] for step in result.stats["trace"]]
    assert kinds[0] == "goal"
    assert "tool" in kinds
    assert "answer" in kinds


@pytest.mark.asyncio
async def test_generic_agent_plans_then_reads_only_the_park():
    seen: list[str] = []

    async def fake_tool(name, args, **kwargs):
        seen.append(name)
        assert name != "search_wiki"
        if name == "query_corax":
            assert args.get("scope") == "park"
            return "### tool:query_corax\n- ПК: 3", []
        if name == "search_computers":
            return "### tool:search_computers\n- PC-1 Windows 10", []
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
            question="какие ПК на Windows 10",
            documents=[],
        )

    assert seen == ["query_corax", "search_computers"]
    assert "search_wiki" not in result.tools_used
    assert "## План" in result.content
    assert "## Перепроверка" in result.content
    assert "PC-1" in result.content
    assert "не языковая модель" in result.content
    kinds = [step["kind"] for step in result.stats["trace"]]
    assert kinds.index("plan") < kinds.index("tool")
    assert "critique" in kinds


def _delegate_message(*, title: str, description: str = "—", computer: str = "—", category: str = "—") -> str:
    return "\n".join(
        [
            "[[corax-delegate]]",
            "Номер: #12",
            f"Заголовок: {title}",
            f"Описание: {description}",
            "Инициатор: Иванов",
            f"Категория: {category}",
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
        if name == "get_ticket":
            assert str(args.get("ticket_id")) in {"12", "#12"}
            return "### tool:get_ticket\n- #12 status=open\n- assignees=\n- due_at=", []
        if name == "get_computer":
            assert args.get("hostnames") == ["PC-1"]
            return "### tool:get_computer\n- hostname=PC-1", []
        if name == "search_printers":
            return "### tool:search_printers\n- name=HP | toner=12% | ip=1", []
        if name == "query_corax":
            assert args.get("scope") == "park"
            return "### tool:query_corax\n- ПК: 4", []
        if name == "search_wiki":
            assert args.get("top_k") == 4
            return "### tool:search_wiki\n(пусто)", []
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

    assert seen == ["get_ticket", "get_computer", "query_corax", "search_printers", "search_wiki"]
    assert "Тонер HP: 12%." in result.content
    assert "срока в снимке нет" in result.content
    assert "Сначала проверьте его" not in result.content
    assert "search_wiki" in result.tools_used
    assert "search_warehouse" not in result.tools_used
    assert "Регламента в WikiRAG нет." in result.content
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
        if name == "get_ticket":
            return "### tool:get_ticket\n- #12 status=open\n- assignees=\n- due_at=", []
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
        if name == "search_wiki":
            assert args.get("top_k") == 4
            return "### tool:search_wiki\n(пусто)", []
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

    assert seen == ["get_ticket", "query_corax", "search_printers", "search_warehouse", "search_wiki"]
    assert "к заказу 4" in result.content
    assert "не закрываю" in result.content
    assert "#12" in result.content
    assert result.stats["goal"]["playbook"] == "ticket"
    assert result.stats["goal"]["intent"] == "order_consumables"
    assert result.stats["acceptance"]["passed"] is True
    assert result.stats["acceptance"]["evidence"]["ticket_id"] == "#12"
    assert result.stats["goal"]["prohibitions"] == ["change_status", "open_network"]


def test_execute_source_does_not_call_the_model():
    import ast
    from pathlib import Path

    path = Path(__file__).resolve().parents[1] / "app" / "wikirag_execute.py"
    tree = ast.parse(path.read_text(encoding="utf-8"))
    banned = {"lm_studio_chat", "lm_studio_chat_raw", "lm_studio_chat_stream"}
    for node in ast.walk(tree):
        names: list[str] = []
        if isinstance(node, ast.ImportFrom):
            assert node.module not in {"wikirag_research", "httpx", "app.wikirag_research"}
            assert not (node.module or "").endswith(".wikirag_research")
            names.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.Import):
            names.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.Attribute):
            names.append(node.attr)
        elif isinstance(node, ast.Name):
            names.append(node.id)
        assert banned.isdisjoint(names)
        assert "wikirag_research" not in names
        assert "httpx" not in names
        assert "AsyncClient" not in names
        assert "Client" not in names


def test_followup_keeps_the_ticket_and_a_new_question_does_not():
    history = [
        {"role": "user", "content": _delegate_message(title="Принтер не печатает", computer="PC-1")},
        {"role": "assistant", "content": "черновик"},
    ]
    follow = resolve_execute_question("посмотри этот ПК", history)
    goal = build_execute_goal(follow)
    assert goal.ticket_id == "#12"
    assert goal.hostname == "PC-1"
    assert goal.playbook == "ticket"
    assert goal.intent == "draft_resolution"
    assert goal.prohibitions == ("change_status", "open_network")

    fresh = resolve_execute_question("какие ПК на Windows 10", history)
    assert "[[corax-delegate]]" not in fresh
    assert build_execute_goal(fresh).playbook == "park"


def test_nudge_stitches_the_previous_task():
    history = [
        {
            "role": "user",
            "content": "заявка на картриджи для принтеров на декабрь-январь",
        },
        {"role": "assistant", "content": "черновик"},
    ]
    stitched = resolve_execute_question("сам посчитай", history)
    assert "картридж" in stitched.lower()
    assert build_execute_goal(stitched).intent == "order_consumables"


@pytest.mark.asyncio
async def test_plan_starts_pending_and_sources_reach_the_result():
    async def fake_tool(name, args, **kwargs):
        if name == "query_corax":
            return (
                "### tool:query_corax\n- ПК: 3",
                [RagSource(kind="corax_tool", label="Парк", source_table="computers", excerpt="ПК: 3")],
            )
        if name == "search_computers":
            return "### tool:search_computers\n- PC-1 Windows 10", []
        raise AssertionError(name)

    async def no_sleep(*_a, **_k):
        return None

    first: dict[str, str] = {}
    with (
        patch("app.wikirag_execute._run_tool", new=fake_tool),
        patch("app.wikirag_execute.asyncio.sleep", new=no_sleep),
    ):
        async for kind, payload in iter_execute_agent(
            db=AsyncMock(),
            question="какие ПК на Windows 10",
            documents=[],
        ):
            if kind == "step" and isinstance(payload, dict) and payload.get("kind") == "plan":
                first.setdefault(str(payload["id"]), str(payload["status"]))
        result = await collect_execute_agent(
            db=AsyncMock(),
            question="какие ПК на Windows 10",
            documents=[],
        )

    assert first
    assert set(first.values()) == {"pending"}
    assert result.sources[0]["label"] == "Парк"
    assert result.sources[0]["source_table"] == "computers"
    assert result.stats["acceptance"]["passed"] is True


@pytest.mark.asyncio
async def test_empty_park_is_not_a_finished_task():
    async def fake_tool(name, args, **kwargs):
        return f"### tool:{name}\n(пусто)", []

    async def no_sleep(*_a, **_k):
        return None

    with (
        patch("app.wikirag_execute._run_tool", new=fake_tool),
        patch("app.wikirag_execute.asyncio.sleep", new=no_sleep),
    ):
        result = await collect_execute_agent(
            db=AsyncMock(),
            question="какие ПК на Windows 10",
            documents=[],
        )

    acceptance = result.stats["acceptance"]
    assert acceptance["passed"] is False
    assert result.stats["complete"] is False
    assert result.content.strip()
    assert "Решение собрано" not in result.content
    assert "Решение предложено" not in result.content
    assert "Чего не хватает" in result.content
    assert "query_corax" in result.content
    assert acceptance_hides_success(result.content, acceptance)


@pytest.mark.asyncio
async def test_followup_run_still_reads_the_same_ticket():
    seen: list[str] = []

    async def fake_tool(name, args, **kwargs):
        seen.append(name)
        if name == "get_ticket":
            return "### tool:get_ticket\n- #12 status=open\n- assignees=\n- due_at=", []
        if name == "get_computer":
            return "### tool:get_computer\n- hostname=PC-1 os=Windows 10", []
        if name == "search_printers":
            return "### tool:search_printers\nпринтер в снимке не найден", []
        if name == "query_corax":
            return "### tool:query_corax\n- ПК: 4", []
        if name == "search_wiki":
            return "### tool:search_wiki\n(пусто)", []
        raise AssertionError(name)

    async def no_sleep(*_a, **_k):
        return None

    history = [
        {"role": "user", "content": _delegate_message(title="Принтер не печатает", computer="PC-1")},
        {"role": "assistant", "content": "черновик"},
    ]
    with (
        patch("app.wikirag_execute._run_tool", new=fake_tool),
        patch("app.wikirag_execute.asyncio.sleep", new=no_sleep),
    ):
        result = await collect_execute_agent(
            db=AsyncMock(),
            question="посмотри этот ПК",
            documents=[],
            history=history,
        )

    assert seen[0] == "get_ticket"
    assert "get_computer" in seen
    assert "search_wiki" in seen
    assert result.stats["goal"]["ticket_id"] == "#12"
    assert result.stats["acceptance"]["passed"] is True
    assert "PC-1" in result.content


def test_route_table_prefers_the_delegate_marker():
    assert [row["id"] for row in ROUTE_PRIORITY] == ["ticket", "consumables", "park"]
    assert set(PLAYBOOKS) == {"ticket", "consumables", "park"}
    phrase = "Заявка: не печатает принтер"
    assert is_consumables_request(phrase) is False
    assert route_playbook(phrase) == "park"
    assert build_execute_goal(phrase).playbook == "park"
    marked = _delegate_message(title=phrase)
    assert route_playbook(marked) == "ticket"
    goal = build_execute_goal(marked)
    assert goal.playbook == "ticket"
    assert goal.intent == "draft_resolution"
    consumables = _delegate_message(
        title="заявка на расходные материалы из расчёта на декабрь-январь для принтеров"
    )
    assert route_playbook(consumables) == "ticket"
    assert build_execute_goal(consumables).intent == "order_consumables"


def test_playbooks_share_one_tool_loop():
    import ast
    from pathlib import Path

    path = Path(__file__).resolve().parents[1] / "app" / "wikirag_execute.py"
    tree = ast.parse(path.read_text(encoding="utf-8"))
    callers: list[str] = []
    catalog_callers: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for sub in ast.walk(node):
            if not isinstance(sub, ast.Call):
                continue
            func = sub.func
            called = func.id if isinstance(func, ast.Name) else getattr(func, "attr", "")
            if called == "_one_tool":
                callers.append(node.name)
            if called == "format_tool_catalog":
                catalog_callers.append(node.name)
    assert set(callers) == {"_run_playbook"}
    assert catalog_callers == []


def _sheet_xml(payload: dict[str, str]) -> str:
    import base64
    import io
    import zipfile

    blob = base64.b64decode(payload["base64"])
    with zipfile.ZipFile(io.BytesIO(blob)) as archive:
        return archive.read("xl/worksheets/sheet1.xml").decode("utf-8")


@pytest.mark.asyncio
async def test_consumables_file_matches_the_printed_order():
    async def fake_tool(name, args, **kwargs):
        if name == "query_corax":
            return "### tool:query_corax\n- ПК: 2", []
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
                "- chroma=color | name=Картридж цвет | used=9 | stock=2\n"
                "- chroma=mono | name=Картридж ч/б | used=6 | stock=1\n",
                [],
            )
        raise AssertionError(name)

    async def no_sleep(*_a, **_k):
        return None

    with (
        patch("app.wikirag_execute._run_tool", new=fake_tool),
        patch("app.wikirag_execute.asyncio.sleep", new=no_sleep),
    ):
        result = await collect_execute_agent(
            db=AsyncMock(),
            question=(
                "заявка на расходные материалы из расчёта на декабрь-январь "
                "для цветных и чёрно-белых принтеров"
            ),
            documents=[],
            today=date(2026, 12, 8),
        )

    assert "к заказу 4" in result.content
    assert "к заказу 3" in result.content
    sheet = _sheet_xml(result.stats["file"])
    assert "<v>9</v>" in sheet
    assert "<v>6</v>" in sheet
    assert "<v>4</v>" in sheet
    assert "<v>3</v>" in sheet
    assert result.stats["file"]["name"].endswith(".xlsx")


@pytest.mark.asyncio
async def test_summary_preference_does_not_attach_a_file():
    async def fake_tool(name, args, **kwargs):
        if name == "query_corax":
            return "### tool:query_corax\n- ПК: 2", []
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
    ):
        result = await collect_execute_agent(
            db=AsyncMock(),
            question="заявка на расходные материалы на декабрь-январь, нужна только сводка",
            documents=[],
            today=date(2026, 12, 8),
        )

    assert result.stats["acceptance"]["passed"] is True
    assert "к заказу 4" in result.content
    assert "скачать" not in result.content.lower()
    assert result.stats["file"] is None


@pytest.mark.asyncio
async def test_printer_fault_without_the_marker_is_a_park_lookup():
    seen: list[str] = []

    async def fake_tool(name, args, **kwargs):
        seen.append(name)
        assert name == "search_printers"
        return "### tool:search_printers\n- chroma=mono | name=HP | toner=10% | ip=1", []

    async def no_sleep(*_a, **_k):
        return None

    with (
        patch("app.wikirag_execute._run_tool", new=fake_tool),
        patch("app.wikirag_execute.asyncio.sleep", new=no_sleep),
    ):
        result = await collect_execute_agent(
            db=AsyncMock(),
            question="Заявка: не печатает принтер",
            documents=[],
        )

    assert seen == ["search_printers"]
    assert result.stats["goal"]["playbook"] == "park"
    assert result.stats["acceptance"]["evidence"]["kind"] == "park_lookup"
    assert result.stats["acceptance"]["passed"] is True
    assert "## Справка" in result.content
    assert "не закрываю" not in result.content
    assert "HP" in result.content


@pytest.mark.asyncio
async def test_ticket_wiki_step_quotes_the_regulation():
    async def fake_tool(name, args, **kwargs):
        if name == "get_ticket":
            return "### tool:get_ticket\n- #12 status=open\n- assignees=\n- due_at=", []
        if name == "search_printers":
            return "### tool:search_printers\n- name=HP | toner=8% | ip=1", []
        if name == "query_corax":
            return "### tool:query_corax\n- ПК: 1", []
        if name == "search_wiki":
            assert args.get("top_k") == 4
            query = args.get("query") or ""
            assert "Печать" in query
            assert "Не печатает" in query
            return (
                "### tool:search_wiki\n- Сначала проверьте кабель.",
                [RagSource(kind="wiki_chunk", label="printer.md", filename="printer.md", excerpt="Сначала проверьте кабель.")],
            )
        raise AssertionError(name)

    async def no_sleep(*_a, **_k):
        return None

    question = _delegate_message(title="Не печатает").replace("Категория: —", "Категория: Печать")
    with (
        patch("app.wikirag_execute._run_tool", new=fake_tool),
        patch("app.wikirag_execute.asyncio.sleep", new=no_sleep),
    ):
        result = await collect_execute_agent(db=AsyncMock(), question=question, documents=[])

    assert "search_wiki" in result.tools_used
    assert "printer.md" in result.content
    assert "Сначала проверьте кабель" in result.content
    assert result.stats["acceptance"]["passed"] is True


@pytest.mark.asyncio
async def test_tool_exception_skips_later_steps():
    seen: list[str] = []

    async def fake_tool(name, args, **kwargs):
        seen.append(name)
        if name == "get_ticket":
            raise RuntimeError("db down")
        return "### tool:unused\n- row", []

    async def no_sleep(*_a, **_k):
        return None

    with (
        patch("app.wikirag_execute._run_tool", new=fake_tool),
        patch("app.wikirag_execute.asyncio.sleep", new=no_sleep),
    ):
        result = await collect_execute_agent(
            db=AsyncMock(),
            question=_delegate_message(title="Принтер не печатает", computer="PC-1"),
            documents=[],
        )

    assert seen == ["get_ticket"]
    assert result.stats["acceptance"]["passed"] is False
    assert result.stats["complete"] is False
    assert result.stats["acceptance"]["evidence"]["error"]["type"] == "RuntimeError"
    assert "RuntimeError" in result.content
    assert "Читаю заявку по номеру" in result.content
    assert "Решение собрано" not in result.content
    assert "Решение предложено" not in result.content
    assert any(step.get("kind") == "plan" and step.get("status") == "skipped" for step in result.stats["trace"])


@pytest.mark.asyncio
async def test_answer_keeps_the_full_selection_and_the_trace_stays_short():
    rows = "\n".join(f"- PC-{index:02d} Windows" for index in range(1, 46))
    facts = f"### tool:search_computers\n{rows}\nещё 3"

    async def fake_tool(name, args, **kwargs):
        if name == "query_corax":
            return "### tool:query_corax\n- ПК: 45", []
        if name == "search_computers":
            return facts, []
        raise AssertionError(name)

    async def no_sleep(*_a, **_k):
        return None

    with (
        patch("app.wikirag_execute._run_tool", new=fake_tool),
        patch("app.wikirag_execute.asyncio.sleep", new=no_sleep),
    ):
        result = await collect_execute_agent(
            db=AsyncMock(),
            question="какие ПК на Windows 10",
            documents=[],
        )

    assert "PC-01" in result.content
    assert "PC-40" in result.content
    assert "PC-41" not in result.content
    assert "Показано 40 из 48." in result.content
    observe = [
        step
        for step in result.stats["trace"]
        if step.get("kind") == "observe" and "PC-01" in str(step.get("detail") or "")
    ]
    assert observe
    assert len(str(observe[0]["detail"])) <= 361


@pytest.mark.asyncio
async def test_get_ticket_miss_is_empty_and_search_marks_a_fallback():
    from types import SimpleNamespace

    from app.wikirag_tools import tool_get_ticket, tool_search_tickets

    other = SimpleNamespace(
        id=9,
        ticket_no=9,
        title="Чужая",
        status="open",
        priority="normal",
        description="",
        computer_id=None,
        requester_name="",
        planned_close_at=None,
    )
    snapshot = AsyncMock(return_value={"requests": [other], "pc_by_id": {}})
    with patch("app.wikirag_tools._load_snapshot", new=snapshot):
        exact, _sources = await tool_get_ticket(AsyncMock(), "1842")
        broad, _sources = await tool_search_tickets(AsyncMock(), "редкийтерминхх")
    assert "(пусто)" in exact
    assert "Чужая" not in exact
    assert "Чужие номера не показаны" in broad
    assert "Под фильтр: 0" in broad
    assert "#9" not in broad


def test_pick_ticket_miss_does_not_return_another_ticket():
    from types import SimpleNamespace

    from app.wikirag_tools import pick_ticket

    other = SimpleNamespace(id=9, ticket_no=9, title="Чужая заявка")
    assert pick_ticket([other], "1842") is None
    assert pick_ticket([other], "") is None
    assert pick_ticket([other, SimpleNamespace(id=9, ticket_no=9, title="Вторая")], "9") is None
    hit = pick_ticket([other, SimpleNamespace(id=3, ticket_no=1842, title="Нужная")], "1842")
    assert hit.title == "Нужная"


def test_note_does_not_change_status_or_create_a_ticket():
    from types import SimpleNamespace

    from app.wikirag_tools import stage_ticket_note

    req = SimpleNamespace(id=12, status="open")
    note = stage_ticket_note(req, "черновик")
    assert req.status == "open"
    assert note.request_id == 12
    assert note.body == "черновик"


@pytest.mark.asyncio
async def test_status_tools_are_denied_and_a_phrase_does_not_write():
    from app.wikirag_agent import execute_wikirag_tool

    db = AsyncMock()
    for name in ("update_ticket_status", "close_ticket", "create_ticket"):
        text, _sources = await execute_wikirag_tool(
            name,
            {"status": "done", "ticket_id": "12"},
            db=db,
            documents=[],
            question="закрой заявку",
            allow_writes=True,
        )
        assert "не создаю" in text or "запрещ" in text
    quiet, _sources = await execute_wikirag_tool(
        "append_ticket_note",
        {"ticket_id": "12", "body": "запиши комментарий"},
        db=db,
        documents=[],
        question="запиши комментарий и закрой заявку",
        allow_writes=False,
    )
    assert "Запись выключена" in quiet
    assert db.add.called is False


@pytest.mark.asyncio
async def test_delegate_repeat_is_the_same_draft_and_the_journal_has_no_body():
    async def fake_tool(name, args, **kwargs):
        if name == "get_ticket":
            return (
                "### tool:get_ticket\n- #12 status=open title=Принтер не печатает\n- assignees=Иванов\n- due_at=",
                [],
            )
        if name == "get_computer":
            return "### tool:get_computer\n- hostname=PC-01 os=Windows 10 ram_gb=16 user=Иванов", []
        if name == "query_corax":
            return "### tool:query_corax\n- ПК: 1", []
        if name == "search_printers":
            return "### tool:search_printers\n- name=HP | toner=12% | ip=1", []
        if name == "search_wiki":
            return "### tool:search_wiki\n(пусто)", []
        raise AssertionError(name)

    async def no_sleep(*_a, **_k):
        return None

    question = _delegate_message(title="Принтер не печатает", computer="PC-01") + "\nзакрой заявку"
    db = AsyncMock()
    with (
        patch("app.wikirag_execute._run_tool", new=fake_tool),
        patch("app.wikirag_execute.asyncio.sleep", new=no_sleep),
    ):
        first = await collect_execute_agent(db=db, question=question, documents=[], today=date(2026, 12, 8))
        second = await collect_execute_agent(db=db, question=question, documents=[], today=date(2026, 12, 8))

    assert first.content == second.content
    assert first.stats["draft"]["draft_hash"] == second.stats["draft"]["draft_hash"]
    assert first.stats["draft"]["draft_hash"] in first.content
    assert "PC-01" in first.content
    assert "Windows" in first.content
    assert "срока в снимке нет" in first.content
    assert "Иванов" in first.content
    assert "open → in_progress" in first.content
    assert "append_ticket_note" not in first.tools_used
    steps = first.stats["draft"]["steps"]
    assert steps
    assert all(step.get("manual") or step.get("check") for step in steps)
    assert any(step.get("manual") for step in steps)
    assert "manual" not in first.stats["acceptance"]["evidence"]["useful_tools"]
    rows = [call.args[0] for call in db.add.call_args_list]
    assert rows
    assert rows[-1].playbook == "ticket"
    assert rows[-1].acceptance_passed is True
    assert "Принтер не печатает" not in (rows[-1].tools or "")


@pytest.mark.asyncio
async def test_mail_ticket_skips_printer_and_warehouse():
    seen: list[str] = []

    async def fake_tool(name, args, **kwargs):
        seen.append(name)
        if name == "get_ticket":
            return "### tool:get_ticket\n- #12 status=open\n- assignees=\n- due_at=2026-12-20", []
        if name == "query_corax":
            return "### tool:query_corax\n- ПК: 1", []
        if name == "search_wiki":
            return "### tool:search_wiki\n(пусто)", []
        raise AssertionError(name)

    async def no_sleep(*_a, **_k):
        return None

    with (
        patch("app.wikirag_execute._run_tool", new=fake_tool),
        patch("app.wikirag_execute.asyncio.sleep", new=no_sleep),
    ):
        result = await collect_execute_agent(
            db=AsyncMock(),
            question=_delegate_message(title="Не открывается почта"),
            documents=[],
        )

    assert "search_printers" not in seen
    assert "search_warehouse" not in seen
    assert "Срок в снимке: 2026-12-20." in result.content
    skipped = [step.get("detail") for step in result.stats["trace"] if step.get("status") == "skipped"]
    assert any("нет печати" in str(item) for item in skipped)


def test_order_uses_the_dict_and_ignores_a_misleading_caption():
    figures = order_figures(
        "расходники на декабрь-январь",
        today=date(2026, 12, 8),
        color_used=9,
        color_stock=2,
        mono_used=6,
        mono_stock=1,
    )
    text = render_consumables_request(
        "заявка на расходники декабрь-январь",
        printers_text="Сводка цвета: color=99 mono=99 unknown=0",
        warehouse_text="color_used=1 color_stock=1 mono_used=1 mono_stock=1",
        park_text="этот текст не входит в расчёт",
        today=date(2026, 12, 8),
        figures=figures,
    )
    assert "к заказу 4" in text
    assert "к заказу 3" in text
    assert "99" not in text


def test_extra_hostname_fails_the_anchor_check():
    from types import SimpleNamespace

    from app.wikirag_execute import verify_draft_anchors

    ran = {"get_computer": SimpleNamespace(facts="hostname=PC-1 os=Windows ram_gb=8")}
    assert verify_draft_anchors("Компьютер PC-1, ОС Windows.", ran) == ""
    assert "PC-99" in verify_draft_anchors("Компьютер PC-99.", ran)


@pytest.mark.asyncio
async def test_empty_ticket_does_not_read_printers_or_warehouse():
    seen: list[str] = []

    async def fake_tool(name, args, **kwargs):
        seen.append(name)
        if name == "get_ticket":
            return "### tool:get_ticket\n(пусто)", []
        if name == "get_computer":
            return "### tool:get_computer\n- hostname=PC-1 os=Windows", []
        if name == "query_corax":
            return "### tool:query_corax\n- ПК: 1", []
        if name == "search_wiki":
            return "### tool:search_wiki\n(пусто)", []
        raise AssertionError(name)

    async def no_sleep(*_a, **_k):
        return None

    with (
        patch("app.wikirag_execute._run_tool", new=fake_tool),
        patch("app.wikirag_execute.asyncio.sleep", new=no_sleep),
    ):
        result = await collect_execute_agent(
            db=AsyncMock(),
            question=_delegate_message(title="Принтер не печатает", computer="PC-1"),
            documents=[],
        )

    assert "search_printers" not in seen
    assert "search_warehouse" not in seen
    assert result.stats["acceptance"]["passed"] is False


@pytest.mark.asyncio
async def test_one_spare_computer_lookup_then_stop():
    seen: list[str] = []

    async def fake_tool(name, args, **kwargs):
        seen.append(name)
        if name == "get_ticket":
            return "### tool:get_ticket\n- #12 status=open", []
        if name == "get_computer":
            return "### tool:get_computer\n(пусто)", []
        if name == "search_computers":
            return "### tool:search_computers\n(пусто)", []
        if name == "query_corax":
            return "### tool:query_corax\n- ПК: 1", []
        if name == "search_printers":
            return "### tool:search_printers\n- name=HP | toner=10%", []
        if name == "search_wiki":
            return "### tool:search_wiki\n(пусто)", []
        raise AssertionError(name)

    async def no_sleep(*_a, **_k):
        return None

    with (
        patch("app.wikirag_execute._run_tool", new=fake_tool),
        patch("app.wikirag_execute.asyncio.sleep", new=no_sleep),
    ):
        result = await collect_execute_agent(
            db=AsyncMock(),
            question=_delegate_message(title="Принтер не печатает", computer="PC-1"),
            documents=[],
        )

    assert seen.count("search_computers") == 1
    assert result.stats["acceptance"]["passed"] is False
    assert result.stats["acceptance"]["evidence"]["blocked_reason"] == "карточка компьютера не найдена"
    assert "Не сошлось" in result.content


@pytest.mark.asyncio
async def test_card_followup_reads_the_session_hostname():
    seen: list[str] = []

    async def fake_tool(name, args, **kwargs):
        seen.append(name)
        if name == "get_computer":
            assert args.get("hostnames") == ["PC-1"]
            return "### tool:get_computer\n- hostname=PC-1 os=Windows ram_gb=16 user=ivanov", []
        raise AssertionError(name)

    async def no_sleep(*_a, **_k):
        return None

    with (
        patch("app.wikirag_execute._run_tool", new=fake_tool),
        patch("app.wikirag_execute.asyncio.sleep", new=no_sleep),
    ):
        result = await collect_execute_agent(
            db=AsyncMock(),
            question="Покажи его карточку",
            documents=[],
            agent_state={"last_hostname": "PC-1", "last_ticket_id": "#12", "last_playbook": "ticket"},
        )

    assert seen == ["get_computer"]
    assert "PC-1" in result.content
    assert "Windows" in result.content
    assert result.stats["session"]["last_hostname"] == "PC-1"


@pytest.mark.asyncio
async def test_full_list_request_stays_incomplete_when_clipped():
    async def fake_tool(name, args, **kwargs):
        if name == "search_computers":
            return "### tool:search_computers\nВсего: 10. Показано: 2.\n- hostname=PC-1\n- … ещё 8", []
        if name == "query_corax":
            return "### tool:query_corax\n- ПК: 10", []
        raise AssertionError(name)

    async def no_sleep(*_a, **_k):
        return None

    with (
        patch("app.wikirag_execute._run_tool", new=fake_tool),
        patch("app.wikirag_execute.asyncio.sleep", new=no_sleep),
    ):
        result = await collect_execute_agent(
            db=AsyncMock(),
            question="перечисли всех компьютеры парка",
            documents=[],
        )

    assert result.stats["acceptance"]["passed"] is False
    assert "показано 2 из 10" in result.content


@pytest.mark.asyncio
async def test_same_snapshot_is_the_same_draft_twice():
    async def fake_tool(name, args, **kwargs):
        if name == "get_ticket":
            return "### tool:get_ticket\n- #12 status=open due_at=2026-12-20 assignees=Иванов", []
        if name == "get_computer":
            return "### tool:get_computer\n- hostname=PC-1 os=Windows ram_gb=8 user=ivanov", []
        if name == "query_corax":
            return "### tool:query_corax\n- ПК: 4", []
        if name == "search_printers":
            return "### tool:search_printers\n- name=HP | toner=12%", []
        if name == "search_wiki":
            return "### tool:search_wiki\n(пусто)", []
        raise AssertionError(name)

    async def no_sleep(*_a, **_k):
        return None

    question = _delegate_message(title="Принтер не печатает", computer="PC-1")
    with (
        patch("app.wikirag_execute._run_tool", new=fake_tool),
        patch("app.wikirag_execute.asyncio.sleep", new=no_sleep),
        patch("app.wikirag_goal.lm_studio_chat_raw", side_effect=AssertionError("model")),
    ):
        first = await collect_execute_agent(db=AsyncMock(), question=question, documents=[], today=date(2026, 12, 8))
        second = await collect_execute_agent(db=AsyncMock(), question=question, documents=[], today=date(2026, 12, 8))

    assert first.content == second.content
    assert first.tools_used == second.tools_used
    assert first.stats["draft"]["draft_hash"] == second.stats["draft"]["draft_hash"]
    assert first.stats["acceptance"]["passed"] is True
    assert second.stats["acceptance"]["passed"] is True
    assert "PC-1" in first.content
    assert "Windows" in first.content


@pytest.mark.asyncio
async def test_routes_do_not_trade_places():
    async def fake_tool(name, args, **kwargs):
        if name == "get_ticket":
            return "### tool:get_ticket\n- #12 status=open", []
        if name == "get_computer":
            return "### tool:get_computer\n- hostname=PC-1 os=Windows", []
        if name == "query_corax":
            return "### tool:query_corax\n- ПК: 2", []
        if name == "search_printers":
            if args.get("list_all"):
                return (
                    "### tool:search_printers\nСводка цвета: color=1 mono=1 unknown=0\n"
                    "- chroma=color | name=Color-1 | toner=40% | ip=1\n"
                    "- chroma=mono | name=Mono-1 | toner=40% | ip=2",
                    [],
                )
            return "### tool:search_printers\n- name=HP | toner=8%", []
        if name == "search_warehouse":
            return (
                "Сводка склада: color_used=9 color_stock=2 mono_used=6 mono_stock=1 other_used=0 other_stock=0\n"
                "- chroma=color | name=Картридж цвет | used=9 | stock=2\n",
                [],
            )
        if name == "search_wiki":
            return "### tool:search_wiki\n(пусто)", []
        raise AssertionError(name)

    async def no_sleep(*_a, **_k):
        return None

    with (
        patch("app.wikirag_execute._run_tool", new=fake_tool),
        patch("app.wikirag_execute.asyncio.sleep", new=no_sleep),
    ):
        ticket = await collect_execute_agent(
            db=AsyncMock(),
            question=_delegate_message(title="Не печатает принтер", computer="PC-1"),
            documents=[],
            today=date(2026, 12, 8),
        )
        park = await collect_execute_agent(
            db=AsyncMock(),
            question="какие принтеры без тонера",
            documents=[],
            today=date(2026, 12, 8),
        )
        order = await collect_execute_agent(
            db=AsyncMock(),
            question=_delegate_message(
                title="Заявка на картриджи",
                description="расходные материалы, расчёт на декабрь-январь по прошлому кварталу",
            ),
            documents=[],
            today=date(2026, 12, 8),
        )

    assert ticket.stats["goal"]["playbook"] == "ticket"
    assert "#12" in ticket.content
    assert ticket.stats["goal"]["intent"] != "order_consumables"
    assert park.stats["goal"]["playbook"] == "park"
    assert "не закрываю" not in park.content
    assert order.stats["goal"]["playbook"] == "ticket"
    assert "#12" in order.content
    assert "к заказу 4" in order.content
    assert "к заказу 3" in order.content


@pytest.mark.asyncio
async def test_dead_network_still_answers_from_the_snapshot(monkeypatch):
    import httpx

    def boom(*_a, **_k):
        raise RuntimeError("network is closed")

    monkeypatch.setattr(httpx, "AsyncClient", boom)
    monkeypatch.setattr(httpx, "Client", boom)

    async def fake_tool(name, args, **kwargs):
        if name == "search_printers":
            return "### tool:search_printers\n- name=HP | toner=4%", []
        if name == "query_corax":
            return "### tool:query_corax\n- ПК: 1", []
        raise AssertionError(name)

    async def no_sleep(*_a, **_k):
        return None

    calls = {"n": 0}

    def count_model(*_a, **_k):
        calls["n"] += 1
        raise AssertionError("model")

    with (
        patch("app.wikirag_execute._run_tool", new=fake_tool),
        patch("app.wikirag_execute.asyncio.sleep", new=no_sleep),
        patch("app.wikirag_goal.lm_studio_chat_raw", new=count_model),
    ):
        result = await collect_execute_agent(
            db=AsyncMock(),
            question="какие принтеры без тонера",
            documents=[],
            today=date(2026, 12, 8),
        )

    assert calls["n"] == 0
    assert "HP" in result.content
    assert result.stats["acceptance"]["passed"] is True


def test_monitor_replacement_is_not_a_cartridge_category():
    from app.request_categories_defaults import DEFAULT_REQUEST_CATEGORIES
    from app.ticket_category import classify_category_fast

    paths = list(DEFAULT_REQUEST_CATEGORIES)
    monitor = classify_category_fast("Замена монитора", "нужно заменить монитор", paths)
    cartridge = classify_category_fast("Замена картриджа", "закончился тонер", paths)
    keyboard = classify_category_fast("Замена клавиатуры", "", paths)
    printer = classify_category_fast("Принтер не печатает", "", paths)
    assert monitor == "Оборудование > Проблемы с периферийными устройствами"
    assert keyboard == "Оборудование > Проблемы с периферийными устройствами"
    assert cartridge == "Принтеры и Сканеры > Замена картриджей"
    assert printer == "Принтеры и Сканеры > Прочее"
    software = classify_category_fast("Установить 1С", "нужна установка на ПК", paths)
    password = classify_category_fast("Сброс пароля", "учётка заблокирована", paths)
    assert software == "Програмное обеспечение > Установка и обновление программ"
    assert password == "Доступ > Пароль и блокировка"


@pytest.mark.asyncio
async def test_monitor_replacement_does_not_become_a_cartridge_job():
    seen: list[str] = []

    async def fake_tool(name, args, **kwargs):
        seen.append(name)
        if name == "get_ticket":
            return "### tool:get_ticket\n- #12 status=open title=Замена монитора", []
        if name == "query_corax":
            return "### tool:query_corax\n- ПК: 1", []
        if name == "search_wiki":
            assert "картридж" not in str(args.get("query") or "").lower()
            assert "монитор" in str(args.get("query") or "").lower()
            return "### tool:search_wiki\n(пусто)", []
        raise AssertionError(name)

    async def no_sleep(*_a, **_k):
        return None

    with (
        patch("app.wikirag_execute._run_tool", new=fake_tool),
        patch("app.wikirag_execute.asyncio.sleep", new=no_sleep),
    ):
        result = await collect_execute_agent(
            db=AsyncMock(),
            question=_delegate_message(
                title="Замена монитора",
                description="нужно заменить монитор",
                category="Принтеры и Сканеры > Замена картриджей",
            ),
            documents=[],
        )

    assert "search_printers" not in seen
    assert "search_warehouse" not in seen
    assert "Замена монитора" in result.content
    assert "не подставляю" in result.content
    assert "Тонер" not in result.content
    assert "к заказу" not in result.content


def test_golden_fixtures_name_the_three_playbooks():
    import json
    from pathlib import Path

    raw = json.loads((Path(__file__).parent / "fixtures" / "agent_goldens.json").read_text(encoding="utf-8"))
    assert raw["today"] == "2026-12-08"
    ids = [case["id"] for case in raw["cases"]]
    assert ids == ["ticket-computer", "consumables", "park"]
    assert [case["playbook"] for case in raw["cases"]] == ["ticket", "consumables", "park"]
