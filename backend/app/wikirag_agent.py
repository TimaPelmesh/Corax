"""WikiRAG agent loop: OpenAI tools → execute → second pass with tool results.

Local 3B models often skip tool_calls — then we run compact deterministic tools
once and still do a final completion so the model sees structured results.
"""

from __future__ import annotations

import json
import re
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import WikiRagDocument
from app.wikirag_lm import (
    WIKIRAG_SYSTEM_RAG,
    LmChatResult,
    classify_wikirag_question,
    is_weak_or_truncated_answer,
    lm_studio_chat_raw,
    retrieval_question,
)
from app.wikirag_tools import (
    RagSource,
    ToolPack,
    needs_live_inventory_tools,
    run_wikirag_tools,
    tool_append_ticket_note,
    tool_get_computer,
    tool_get_network_device,
    tool_get_risk_overview,
    tool_get_ticket,
    tool_query_corax,
    tool_search_computers,
    tool_search_printers,
    tool_search_software_catalog,
    tool_search_tickets,
    tool_search_warehouse,
    tool_search_wiki,
    library_catalog,
    tool_survey_wiki,
)

AGENT_READ_TOOLS = frozenset(
    {
        "search_wiki",
        "survey_wiki",
        "search_computers",
        "search_software_catalog",
        "get_risk_overview",
        "search_tickets",
        "search_printers",
        "search_warehouse",
        "get_computer",
        "get_network_device",
        "query_corax",
        "get_ticket",
    }
)
AGENT_WRITE_TOOLS = frozenset({"append_ticket_note"})
AGENT_STATUS_TOOLS = frozenset({"update_ticket_status", "close_ticket", "create_ticket", "set_status"})

_REFUSAL_RE = re.compile(
    r"(в\s+контексте\s+нет|нет\s+информац|не\s+найден[оа]?|не\s+могу\s+найт|"
    r"данных\s+нет|информаци[яи]\s+отсутств)",
    re.IGNORECASE,
)

ProgressCb = Callable[[dict[str, Any]], Awaitable[None] | None]

_MAX_TOOL_ROUNDS = 3

WIKIRAG_AGENT_SYSTEM = """Ты агент-аналитик парка CORAX. Отвечаешь по-русски. Поведение детерминированное.

Цикл работы (сервер уже вызывает тулы; ты отвечаешь по фактам):
1) Понять цель вопроса.
2) Опереться только на результаты тулов / «Факты».
3) Сделать вывод, сверить цифры/hostname с фактами, при необходимости уточнить формулировку.
4) Не рассуждай вслух на английском и не пиши цепочки «Thought:».

Факты приходят карточками «[N] Источник: …» и строками ниже. score, doc_id и номер чанка в них нет — не цитируй и не выдумывай.

Инструменты (узко — не забивай контекст всем парком):
- search_computers — фильтр ПК (os, ram_lt/gt/eq, software, limit). «Сколько / у кого / список».
- search_software_catalog — каталог ПО по парку (название → число ПК, hostname). «Какое ПО / где установлено».
- search_printers — принтеры и тонер (toner_lt).
- get_computer — карточка ПК по hostname/id.
- get_risk_overview — центр рисков: health, категории, топ findings/ПК.
- query_corax — краткая сводка снимка (ОС/ПО/заявки/принтеры/сеть).
- search_tickets — заявки по статусу/тексту.
- get_network_device — IP / hostname / sysName.
- survey_wiki — постер библиотеки: папки, имена файлов, статус индекса, названия разделов. Без текста документов.
- search_wiki — база знаний с карты: и смысл (эмбеддинги), и точные слова, имена файлов, пути. Регламенты, инструкции, заметки. Не подменяй им живой инвентарь.

Правила:
1) Конкретный ПК/IP → get_computer / get_network_device.
2) Принтеры/тонер → search_printers (обязательно до отказа).
3) ПО / каталог программ → search_software_catalog, затем при необходимости search_computers.
4) Риски / уязвимости / AV / SMB1 → get_risk_overview.
5) Фильтр железа/ОС → search_computers или query_corax; limit ≤ 15.
6) Вопрос про документ, регламент, инструкцию, заметку или состав базы → сначала survey_wiki, затем search_wiki. survey_wiki говорит, что лежит в библиотеке и проиндексировано ли. search_wiki даёт фрагменты. В ответе только файлы, разделы и фразы из этих тулов. Файл «ещё не в индексе» не пересказывай. top_k ≤ 8.
7) Не проси «весь парк» и не повторяй тул без новых аргументов.
8) Факты (hostname, IP, версии, %, количества) — только из карточек тулов. Не выдумывай.
9) «Записей нет» — только если тулы пустые. Если есть строки данных — отвечай по ним. Пустая база и недоступная модель — разные ответы.
10) Финальный ответ — только на заданный вопрос. Не пересказывай карточку целиком и не добавляй факты, которые не спрашивали.
11) Перед ответом сверь каждое число, hostname и IP с карточками тулов. Что не сходится — выкинь, не оставляй в тексте.
12) Маркированный список — только если сущностей больше пяти. В конце одна строка: «Проверено по: …» и только тулы, которые реально использовал.
"""


def resolve_agent_system_prompt(custom: str | None = None) -> str:
    """Agent tool rules always win; operator custom text is appended, never replaces tools."""
    base = WIKIRAG_AGENT_SYSTEM.strip()
    extra = (custom or "").strip()
    if not extra or extra == base:
        return base
    # Avoid duplicating the default RAG prompt if someone saved it as custom.
    if "Hostname, IP, версии" in extra and "Контекст" in extra and len(extra) < 900:
        return base
    return f"{base}\n\nДоп. инструкции оператора:\n{extra[:4000]}"


def wikirag_tool_schemas() -> list[dict[str, Any]]:
    """OpenAI-compatible tools list for chat/completions."""
    return [
        {
            "type": "function",
            "function": {
                "name": "survey_wiki",
                "description": (
                    "Постер базы знаний: папки, имена файлов, статус индекса и названия разделов. "
                    "Без текста документов. Вызывай перед search_wiki, если вопрос про документ, "
                    "регламент, инструкцию или состав библиотеки."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {
                            "type": "string",
                            "description": "О чём библиотека: имя файла, папка или тема. Можно пустым.",
                        },
                    },
                    "required": [],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "search_wiki",
                "description": (
                    "Поиск по базе знаний CORAX: чанки документов в PostgreSQL. "
                    "Один вызов совмещает семантику (эмбеддинги) и синтаксис "
                    "(русская морфология, точные слова, имя файла). "
                    "Регламенты, инструкции, заметки с карты знаний. Не заменяет живой инвентарь."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {
                            "type": "string",
                            "description": "Вопрос своими словами или точная фраза, имя файла, термин из заметки",
                        },
                        "top_k": {"type": "integer", "description": "Число чанков (1–15)", "default": 8},
                        "max_chars": {
                            "type": "integer",
                            "description": "Потолок символов результата",
                            "default": 6000,
                        },
                    },
                    "required": ["query"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "search_computers",
                "description": (
                    "Фильтрованная выборка ПК из живого инвентаря CORAX. "
                    "Для больших парков возвращает агрегаты + компактный список, не все 500 карточек."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {"type": "string", "description": "Вопрос / уточнение фильтра"},
                        "os": {
                            "type": "string",
                            "description": "Фильтр ОС: 10 | 11 | windows | linux",
                        },
                        "ram_lt": {"type": "number", "description": "RAM меньше N ГБ"},
                        "ram_gt": {"type": "number", "description": "RAM больше N ГБ"},
                        "ram_eq": {"type": "number", "description": "RAM около N ГБ"},
                        "software": {"type": "string", "description": "Имя ПО для фильтра"},
                        "limit": {"type": "integer", "description": "Сколько ПК показать (1–40)", "default": 15},
                    },
                    "required": [],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "search_software_catalog",
                "description": (
                    "Каталог установленного ПО по парку: название → число ПК, при точном совпадении — hostname. "
                    "Для «какое ПО / где установлено / сколько копий»."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {"type": "string"},
                        "name": {"type": "string", "description": "Имя/фрагмент названия ПО"},
                        "limit": {"type": "integer", "description": "Сколько позиций (1–60)", "default": 25},
                    },
                    "required": [],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_risk_overview",
                "description": (
                    "Центр рисков CORAX: health score, категории, топ ПК и открытые findings "
                    "(антивирус, RDP, диск, Windows и т.п.)."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {"type": "string"},
                        "limit": {"type": "integer", "description": "Сколько топ-строк (3–25)", "default": 12},
                    },
                    "required": [],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_ticket",
                "description": "Одна заявка по номеру. Промах — пусто, без чужих заявок.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "ticket_id": {"type": "string", "description": "Номер заявки"},
                    },
                    "required": ["ticket_id"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "search_tickets",
                "description": "Выборка заявок с фильтрами по статусу/тексту.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {"type": "string"},
                    },
                    "required": [],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "search_printers",
                "description": (
                    "Живой список принтеров CORAX с уровнем тонера. "
                    "Для «без тонера / мало тонера / какие принтеры» — вызывай этот тул."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {"type": "string", "description": "Вопрос / уточнение"},
                        "toner_lt": {
                            "type": "integer",
                            "description": "Тонер меньше или равен N % (без тонера ≈ 5, мало ≈ 15)",
                        },
                        "limit": {"type": "integer", "description": "Сколько показать (1–60)", "default": 25},
                        "list_all": {
                            "type": "boolean",
                            "description": "Весь парк принтеров без фильтра тонера, с делением цвет/ч-б",
                        },
                    },
                    "required": [],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "search_warehouse",
                "description": (
                    "Склад CORAX: остатки и списания (write_off) за квартал. "
                    "Для заявки на расходники — цветные и чёрно-белые позиции."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {"type": "string"},
                        "quarter_start": {"type": "string", "description": "YYYY-MM-DD"},
                        "quarter_end": {"type": "string", "description": "YYYY-MM-DD"},
                        "horizon_months": {"type": "integer", "description": "На сколько месяцев считать заказ", "default": 2},
                    },
                    "required": [],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_computer",
                "description": "Карточка ПК по hostname или id.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "hostnames": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "Список hostname или numeric id",
                        },
                    },
                    "required": ["hostnames"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_network_device",
                "description": "Сетевое устройство по IP / hostname / sysName.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "needles": {
                            "type": "array",
                            "items": {"type": "string"},
                        },
                    },
                    "required": ["needles"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "query_corax",
                "description": "Краткая сводка живого снимка CORAX по фокусу вопроса (ОС/ПО/заявки/сеть).",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {"type": "string"},
                    },
                    "required": [],
                },
            },
        },
    ]


@dataclass
class AgentResult:
    content: str
    model: str | None = None
    tools_used: list[str] = field(default_factory=list)
    sources: list[dict[str, Any]] = field(default_factory=list)
    rounds: int = 0
    path: str = "agent"
    stats: dict[str, Any] = field(default_factory=dict)


async def execute_wikirag_tool(
    name: str,
    args: dict[str, Any],
    *,
    db: AsyncSession,
    documents: list[WikiRagDocument],
    question: str,
    include_corax: bool = True,
    allow_writes: bool = False,
) -> tuple[str, list[RagSource]]:
    """Dispatch one tool call. Writes ignore anything the question text asks for."""
    q = str(args.get("query") or question or "").strip() or question
    n = (name or "").strip()
    del question
    if n in AGENT_STATUS_TOOLS or n not in AGENT_READ_TOOLS | AGENT_WRITE_TOOLS:
        return "### tool:denied\nИнструмент агенту запрещён. Статус не меняю и заявку не создаю.", []
    if n in AGENT_WRITE_TOOLS and not allow_writes:
        return "### tool:append_ticket_note\nЗапись выключена. Статус не менялся. Заявка не создавалась.", []

    if n == "survey_wiki":
        catalog = await library_catalog(db)
        return tool_survey_wiki(catalog or documents, query=q)

    if n == "search_wiki":
        return await tool_search_wiki(
            db,
            q,
            documents,
            top_k=int(args.get("top_k") or 8),
            max_chars=int(args.get("max_chars") or 6000),
        )

    if not include_corax and n not in {"search_wiki", "survey_wiki"}:
        return "### tool:denied\nCORAX отключён в настройках чата.", []

    if n == "search_computers":
        explicit = {
            k: args[k]
            for k in ("os", "ram_lt", "ram_gt", "ram_eq", "software", "terms")
            if args.get(k) is not None and args.get(k) != ""
        }
        return await tool_search_computers(
            db,
            q,
            filters=explicit or None,
            limit=int(args["limit"]) if args.get("limit") is not None else None,
        )
    if n == "search_tickets":
        return await tool_search_tickets(db, q)
    if n == "get_ticket":
        return await tool_get_ticket(db, str(args.get("ticket_id") or q))
    if n == "append_ticket_note":
        return await tool_append_ticket_note(
            db,
            str(args.get("ticket_id") or ""),
            str(args.get("body") or ""),
            allow_writes=allow_writes,
        )
    if n == "search_software_catalog":
        return await tool_search_software_catalog(
            db,
            q,
            name=str(args["name"]).strip() if args.get("name") else None,
            limit=int(args["limit"]) if args.get("limit") is not None else None,
        )
    if n == "get_risk_overview":
        return await tool_get_risk_overview(
            db,
            q,
            limit=int(args["limit"]) if args.get("limit") is not None else None,
        )
    if n == "search_printers":
        list_all = bool(args.get("list_all") or args.get("all"))
        printer_kwargs: dict[str, Any] = {}
        if list_all:
            printer_kwargs["list_all"] = True
        if args.get("name"):
            printer_kwargs["name"] = str(args.get("name") or "")
        if args.get("require_match"):
            printer_kwargs["require_match"] = True
        return await tool_search_printers(
            db,
            q,
            toner_lt=None if list_all else (int(args["toner_lt"]) if args.get("toner_lt") is not None else None),
            limit=int(args["limit"]) if args.get("limit") is not None else None,
            **printer_kwargs,
        )
    if n == "get_computer":
        hosts = args.get("hostnames") or args.get("hostname") or []
        if isinstance(hosts, str):
            hosts = [hosts]
        return await tool_get_computer(db, [str(h) for h in hosts][:12])
    if n == "get_network_device":
        needles = args.get("needles") or args.get("ips") or []
        if isinstance(needles, str):
            needles = [needles]
        return await tool_get_network_device(db, [str(x) for x in needles][:16])
    if n == "query_corax":
        scope = str(args.get("scope") or "").strip() or None
        return await tool_query_corax(db, q, scope=scope)
    if n == "search_warehouse":
        return await tool_search_warehouse(
            db,
            q,
            quarter_start=str(args.get("quarter_start") or ""),
            quarter_end=str(args.get("quarter_end") or ""),
            horizon_months=int(args["horizon_months"]) if args.get("horizon_months") is not None else 2,
        )
    return f"### tool:unknown\nНеизвестный инструмент: {n}", []


def _assistant_tool_message(result: LmChatResult) -> dict[str, Any]:
    msg: dict[str, Any] = {
        "role": "assistant",
        "content": result.content or None,
    }
    if result.tool_calls:
        msg["tool_calls"] = [
            {
                "id": tc["id"],
                "type": "function",
                "function": {
                    "name": tc["name"],
                    "arguments": json.dumps(tc.get("arguments") or {}, ensure_ascii=False),
                },
            }
            for tc in result.tool_calls
        ]
    return msg


def _tool_result_message(call_id: str, name: str, content: str) -> dict[str, Any]:
    return {
        "role": "tool",
        "tool_call_id": call_id,
        "name": name,
        "content": content or "(пусто)",
    }


def build_agent_seed_messages(
    question: str,
    history: list[dict[str, str]],
    *,
    system_prompt: str | None = None,
) -> list[dict[str, Any]]:
    system = resolve_agent_system_prompt(system_prompt)
    messages: list[dict[str, Any]] = [{"role": "system", "content": system}]
    for h in (history or [])[-4:]:
        role = h.get("role") or "user"
        if role not in ("user", "assistant"):
            continue
        content = (h.get("content") or "").strip()[:1200]
        if content:
            messages.append({"role": role, "content": content})
    focus = classify_wikirag_question(question)
    tool_hint = {
        "os_hardware": "Предпочти: query_corax и/или search_computers с os/ram фильтрами.",
        "software": "Предпочти: search_software_catalog, затем search_computers; не тащи весь парк.",
        "risks": "Обязательно: get_risk_overview; при необходимости search_computers по hostname из findings.",
        "tickets": "Предпочти: search_tickets, при необходимости query_corax.",
        "network": "Предпочти: get_network_device или query_corax focus=network.",
        "printers": "Обязательно: search_printers (toner_lt=5 для «без тонера», 15 для «мало»).",
        "general": "Выбери минимальный набор тулов под вопрос.",
    }.get(focus, "Выбери минимальный набор тулов под вопрос.")
    messages.append(
        {
            "role": "user",
            "content": (
                f"Вопрос: {question.strip()}\n\n"
                f"{tool_hint}\n"
                "Сначала тулы с узкими фильтрами, затем ответ: вывод → краткий расчёт. "
                "Не отвечай «в контексте нет», пока не вызвал нужный тул."
            ),
        }
    )
    return messages


async def _fallback_tool_pack(
    db: AsyncSession,
    question: str,
    *,
    documents: list[WikiRagDocument],
    include_corax: bool,
) -> ToolPack:
    return await run_wikirag_tools(
        db,
        question,
        wiki_documents=documents,
        include_corax=include_corax,
    )


def _inject_pack_as_tool(
    messages: list[dict[str, Any]],
    pack: ToolPack,
    *,
    call_id: str = "seed_pack",
    tool_name: str = "query_corax",
) -> None:
    messages.append(
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {
                    "id": call_id,
                    "type": "function",
                    "function": {"name": tool_name, "arguments": "{}"},
                }
            ],
        }
    )
    messages.append(_tool_result_message(call_id, tool_name, pack.context or "(пусто)"))


def _looks_like_refusal(text: str) -> bool:
    t = (text or "").strip()
    if not t:
        return True
    if _REFUSAL_RE.search(t):
        return True
    return is_weak_or_truncated_answer(t)


def _effective_question(question: str, history: list[dict[str, str]] | None) -> str:
    """Nudge «пойди поищи» → исходный вопрос из истории + nudge."""
    return retrieval_question(question, history) or (question or "").strip()


async def run_wikirag_agent_loop(
    *,
    db: AsyncSession,
    question: str,
    documents: list[WikiRagDocument],
    history: list[dict[str, str]] | None = None,
    include_corax: bool = True,
    base_url: str | None = None,
    model: str | None = None,
    response_mode: str = "fast",
    system_prompt: str | None = None,
    on_progress: ProgressCb | None = None,
    chat_mode: str = "ask",
    allow_writes: bool = False,
    actor: str = "operator",
    agent_state: dict[str, Any] | None = None,
) -> AgentResult:
    """Goal-driven loop (plan → tool → observe → critique → answer)."""
    if (chat_mode or "ask") == "agent":
        from app.wikirag_execute import collect_execute_agent

        return await collect_execute_agent(
            db=db,
            question=question,
            documents=documents,
            history=history,
            include_corax=include_corax,
            base_url=base_url,
            model=model,
            response_mode=response_mode,
            system_prompt=system_prompt,
            on_progress=on_progress,
            allow_writes=allow_writes,
            actor=actor,
            agent_state=agent_state,
        )

    from app.wikirag_goal import run_goal_agent_loop

    result = await run_goal_agent_loop(
        db=db,
        question=question,
        documents=documents,
        history=history,
        include_corax=include_corax,
        base_url=base_url,
        model=model,
        response_mode=response_mode,
        system_prompt=system_prompt,
        on_progress=on_progress,
    )
    return AgentResult(
        content=result.content,
        model=result.model,
        tools_used=result.tools_used,
        sources=result.sources,
        rounds=result.rounds,
        path=result.path,
        stats={**(result.stats or {}), "goal": result.goal, "trace": result.trace},
    )


async def iter_wikirag_agent_stream(
    *,
    db: AsyncSession,
    question: str,
    documents: list[WikiRagDocument],
    history: list[dict[str, str]] | None = None,
    include_corax: bool = True,
    base_url: str | None = None,
    model: str | None = None,
    response_mode: str = "fast",
    system_prompt: str | None = None,
    chat_mode: str = "ask",
    allow_writes: bool = False,
    actor: str = "operator",
    agent_state: dict[str, Any] | None = None,
) -> AsyncIterator[tuple[str, dict[str, Any] | None]]:
    """Yield step/progress/delta/done from the goal orchestrator."""
    if (chat_mode or "ask") == "agent":
        from app.wikirag_execute import iter_execute_agent

        async for kind, payload in iter_execute_agent(
            db=db,
            question=question,
            documents=documents,
            history=history,
            include_corax=include_corax,
            allow_writes=allow_writes,
            actor=actor,
            agent_state=agent_state,
            base_url=base_url,
            model=model,
            response_mode=response_mode,
            system_prompt=system_prompt,
        ):
            yield kind, payload
        return

    from app.wikirag_goal import _iter_goal_live

    async for kind, payload in _iter_goal_live(
        db=db,
        question=question,
        documents=documents,
        history=history,
        include_corax=include_corax,
        base_url=base_url,
        model=model,
        response_mode=response_mode,
        system_prompt=system_prompt,
    ):
        yield kind, payload
