from __future__ import annotations

import json
import re
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any, Literal

import httpx

from app.config import settings
from app.wikirag_context_budget import (
    human_lm_studio_error,
    is_context_overflow_error,
    parse_lm_error_body,
    shrink_messages,
)

ChatMode = Literal["simple", "rag"]
QuestionFocus = Literal["os_hardware", "software", "tickets", "network", "printers", "risks", "general"]

WIKIRAG_SYSTEM_RAG = """Ты помощник CORAX. Отвечаешь по-русски на заданный вопрос.

Сначала пойми, о чём вопрос. Документ, регламент, инструкция, заметка или обычный вопрос по базе — отвечай по найденным фрагментам базы знаний. Парк компьютеров, принтеры, сеть, ПО, заявки и риски открывай только если вопрос прямо про них.

Правила:
1) Факты, имена, адреса, даты и цифры бери только из контекста. Не выдумывай.
2) Отвечай на вопрос. Не пересказывай весь контекст и не добавляй парк, если его не спрашивали.
3) Если в контексте есть ответ — скажи его коротко и по делу. Если записей нет, так и скажи.
4) Пиши как человек в чате: несколько фраз. Список — только если позиций больше пяти.
5) Не оформляй ответ планом, справкой или перечнем шагов. Без английских рассуждений вслух.
6) Имена файлов пиши как есть, без выдуманных URL. Не обрывай ответ на полуслове.
7) В конце одна строка: «Проверено по: …» и только те источники, которые реально использованы.
8) Если просят продолжить, допиши только недостающее и не повторяй уже сказанное.
9) Сводка хостов, конфликтов и источников с доски знаний важнее догадок. Живой парк открывай только если вопрос про него.
"""

WIKIRAG_OS_GUIDANCE = ""

WIKIRAG_SYSTEM_SIMPLE = (
    "Ты помощник CORAX. Отвечай по-русски кратко и по делу, без JSON и без английских рассуждений."
)
WIKIRAG_SYSTEM_FAST = ""

# 0 в settings = авто (макс. контекст модели). Кэш: (base|model) → (expires_at, num_ctx)
_CTX_CACHE: dict[str, tuple[float, int]] = {}
_CTX_CACHE_TTL_SEC = 600.0
_AUTO_CTX_FALLBACK = 16384
_AUTO_CTX_HARD_MAX = 32768


def ollama_num_ctx() -> int:
    """Активный num_ctx: UI / .env или последний авто-детект / fallback."""
    from app.wikirag_options import get_lm_context_tokens

    configured = get_lm_context_tokens()
    if configured > 0:
        return max(2048, min(configured, _AUTO_CTX_HARD_MAX))
    # Берём самый свежий кэш (любая модель) — обычно одна LLM на инстанс.
    now = time.monotonic()
    best = 0
    for exp, ctx in _CTX_CACHE.values():
        if exp > now and ctx > best:
            best = ctx
    return best or _AUTO_CTX_FALLBACK


def sampling_temperature(*, mode: ChatMode) -> float:
    """Ask/RAG держим почти жадным; small-talk чуть свободнее."""
    return 0.05 if mode == "rag" else 0.2


def _ollama_options(*, max_tokens: int, mode: ChatMode) -> dict[str, Any]:
    """options для Ollama: без num_ctx модель часто остаётся на 4096 → мусор на больших RAG-промптах."""
    opts: dict[str, Any] = {
        "num_predict": max_tokens,
        "temperature": sampling_temperature(mode=mode),
        "top_p": 0.9 if mode == "rag" else 0.95,
        "num_ctx": ollama_num_ctx(),
        "repeat_penalty": 1.05 if mode == "rag" else 1.08,
    }
    if mode == "rag":
        opts["seed"] = 42
    return opts


def completion_max_tokens(
    *,
    mode: ChatMode,
    response_mode: str = "fast",
    last_user_chars: int = 0,
) -> int:
    """Бюджет ответа: достаточно для списка hostname, но не съедает всё окно."""
    configured = int(settings.lm_studio_max_tokens or 2048)
    max_tokens = max(768, configured)
    rm = (response_mode or "fast").strip().lower()
    if mode == "rag":
        # detailed (Research / длинные списки) — до 3072; fast Ask — до 1536.
        ceiling = 3072 if rm == "detailed" else 1536
        floor = 1024 if rm == "detailed" else 768
        max_tokens = max(min(max_tokens, ceiling), floor)
    else:
        max_tokens = min(max(max_tokens, 512), 1536)
        if last_user_chars < 80:
            max_tokens = min(max_tokens, 1024)
    ctx = ollama_num_ctx()
    hard_cap = max(768, min(4096, ctx // 4))
    return max(512, min(max_tokens, hard_cap))


def _parse_model_context_length(payload: dict[str, Any]) -> int | None:
    """Достаёт context length из ответа Ollama /api/show.

    Приоритет: PARAMETER num_ctx из Modelfile (явный тюнинг) → architecture max.
    """
    params = payload.get("parameters")
    if isinstance(params, str):
        m = re.search(r"num_ctx\s+(\d+)", params, re.IGNORECASE)
        if m:
            try:
                n = int(m.group(1))
                if n >= 2048:
                    return n
            except ValueError:
                pass
    info = payload.get("model_info") if isinstance(payload.get("model_info"), dict) else {}
    for key, val in info.items():
        if str(key).endswith("context_length") or str(key).endswith(".context_length"):
            try:
                n = int(val)
                if n >= 2048:
                    return n
            except (TypeError, ValueError):
                continue
    details = payload.get("details") if isinstance(payload.get("details"), dict) else {}
    for key in ("context_length", "context"):
        try:
            n = int(details.get(key) or 0)
            if n >= 2048:
                return n
        except (TypeError, ValueError):
            continue
    return None


async def ensure_model_num_ctx(*, base_url: str | None, model: str | None) -> int:
    """0 в настройках / WIKI_RAG_LM_CONTEXT_TOKENS → спросить у Ollama максимум модели и закэшировать."""
    from app.wikirag_options import get_lm_context_tokens

    configured = get_lm_context_tokens()
    if configured > 0:
        ctx = max(2048, min(configured, _AUTO_CTX_HARD_MAX))
        return ctx

    base = _base_url(base_url)
    provider = detect_llm_provider(base)
    picked = (model or "").strip() or (settings.lm_studio_model or "").strip() or "default"
    cache_key = f"{base}|{picked}"
    now = time.monotonic()
    hit = _CTX_CACHE.get(cache_key)
    if hit and hit[0] > now:
        return hit[1]

    ctx = _AUTO_CTX_FALLBACK
    if provider == "ollama":
        root = base[:-3] if base.lower().endswith("/v1") else base
        try:
            async with _lm_client(read=8.0) as client:
                res = await client.post(f"{root}/api/show", json={"name": picked})
                if res.status_code == 200:
                    data = res.json()
                    if isinstance(data, dict):
                        parsed = _parse_model_context_length(data)
                        if parsed:
                            ctx = max(2048, min(parsed, _AUTO_CTX_HARD_MAX))
        except Exception:
            pass
    _CTX_CACHE[cache_key] = (now + _CTX_CACHE_TTL_SEC, ctx)
    return ctx

_THINK_BLOCK_RE = re.compile(r"<\s*think\b[\s\S]*?<\s*/\s*think\s*>", re.IGNORECASE)
_THINK_OPEN_RE = re.compile(r"^<\s*think\b[\s\S]*", re.IGNORECASE)
_CYRILLIC_RE = re.compile(r"[а-яёА-ЯЁ]")
_REASONING_DUMP_MARKERS = (
    "here's a thinking",
    "thinking process",
    "**analyze the request",
    "self-correction",
    "simulate data analysis",
    "since no data is provided",
    "no actual image/data",
    "no actual data",
    "i must assume",
    "structure the response",
    "review constraints",
    "construct the suggested response",
)


def _cyrillic_char_ratio(text: str) -> float:
    if not text:
        return 0.0
    cyr = len(_CYRILLIC_RE.findall(text))
    return cyr / max(len(text), 1)


def _looks_like_reasoning_dump(text: str) -> bool:
    low = (text or "").strip().lower()
    if not low:
        return False
    if any(m in low for m in _REASONING_DUMP_MARKERS):
        return True
    head = low[:1200]
    if len(head) > 180 and _cyrillic_char_ratio(head) < 0.04:
        return True
    return False


def _extract_russian_answer(text: str) -> str:
    """Вырезает финальный русский ответ из reasoning-мусора модели."""
    blocks = re.split(r"\n\s*\n+", (text or "").strip())
    russian = [
        b.strip()
        for b in blocks
        if len(b.strip()) >= 30 and _cyrillic_char_ratio(b) >= 0.12
    ]
    if russian:
        return "\n\n".join(russian)
    return ""


def _strip_think_blocks(text: str) -> str:
    t = _THINK_BLOCK_RE.sub("", text or "").strip()
    if re.search(r"<\s*think\b", t, re.IGNORECASE):
        t = _THINK_OPEN_RE.sub("", t).strip()
    return t


def _sanitize_model_output(text: str) -> str:
    t = _strip_think_blocks((text or "").strip())
    if not t:
        return ""
    if _looks_like_reasoning_dump(t):
        extracted = _extract_russian_answer(t)
        if extracted:
            return extracted
        return ""
    return t


def is_bad_lm_answer(text: str) -> bool:
    t = (text or "").strip()
    if not t:
        return True
    if _looks_like_reasoning_dump(t):
        return True
    low = t.lower()
    if "no data is provided" in low or "no actual data" in low or ("данных нет" in low and len(t) < 120):
        return True
    if len(t) < 80 and _cyrillic_char_ratio(t) < 0.1:
        return True
    return False


def is_weak_or_truncated_answer(text: str, *, question: str = "") -> bool:
    """Только явный обрыв/мусор — не подменяем нормальный краткий анализ модели."""
    t = (text or "").strip()
    if is_bad_lm_answer(t):
        return True
    words = re.findall(r"[A-Za-zА-Яа-яЁё0-9]+", t)
    # Типичный обрыв 1B: 5–12 слов без точки.
    if len(words) <= 12 and not re.search(r"[.!?…]", t):
        return True
    if re.search(r"(?:\s|^)(?:рес|достаточн\w*|профессион\w*)\s*$", t, re.IGNORECASE):
        return True
    last = words[-1].lower() if words else ""
    if len(words) <= 18 and last in {"рес", "для", "и", "на", "с", "в", "по", "не", "что", "как"}:
        return True
    return False


def normalize_lm_base_url(raw: str | None) -> str:
    base = (raw or settings.lm_studio_base_url or "http://127.0.0.1:1234/v1").strip()
    if not base:
        base = "http://127.0.0.1:1234/v1"
    if not re.match(r"^https?://", base, re.IGNORECASE):
        raise ValueError("URL локальной LLM должен начинаться с http:// или https://")
    base = base.rstrip("/")
    from app.net_trust import llm_url_allowed

    if not llm_url_allowed(base):
        raise ValueError(
            "URL локальной LLM должен указывать на LAN/loopback. "
            "Для внешнего хоста задайте LLM_ALLOW_PUBLIC_URL=true"
        )
    # Ollama native API is /api/*; OpenAI-compatible surface is /v1 (same as LM Studio).
    if not base.lower().endswith("/v1"):
        base = f"{base}/v1"
    return base.rstrip("/")


def rewrite_lm_base_url_for_runtime(base: str) -> str:
    """When CORAX runs in Docker, browser localhost is the host — not the container."""
    if not settings.corax_docker:
        return base
    match = re.match(r"^https?://(127\.0\.0\.1|localhost):(\d+)/v1$", base, re.IGNORECASE)
    if not match:
        return base
    return f"http://host.docker.internal:{match.group(2)}/v1"


def detect_llm_provider(base_url: str | None) -> str:
    """Heuristic: Ollama (11434) vs LM Studio (1234) vs generic OpenAI-compatible."""
    raw = (base_url or "").strip().lower()
    if "11434" in raw or "ollama" in raw:
        return "ollama"
    if "1234" in raw or "lmstudio" in raw or "lm-studio" in raw:
        return "lm_studio"
    return "openai_compat"


def llm_provider_label(provider: str) -> str:
    if provider == "ollama":
        return "Ollama"
    if provider == "lm_studio":
        return "LM Studio"
    return "локальная LLM"


def _base_url(override: str | None = None) -> str:
    return rewrite_lm_base_url_for_runtime(normalize_lm_base_url(override))


def _lm_client(*, read: float) -> httpx.AsyncClient:
    # Важно: не использовать системный прокси (trust_env=False), иначе localhost → 504.
    return httpx.AsyncClient(
        timeout=httpx.Timeout(connect=15.0, read=read, write=30.0, pool=15.0),
        trust_env=False,
    )


_NUDGE_MARKERS = (
    "подумай",
    "подймай",
    "подымай",
    "сам реши",
    "реши поставлен",
    "ты же исслед",
    "ты же след",
    "исследоват",
    "следовател",
    "ты им явля",
    "сам посчитай",
    "ну так сам",
    "сделай вывод",
    "проанализир",
    "рассчитай",
    "посчитай",
)


def _is_nudge(text: str) -> bool:
    low = (text or "").strip().lower()
    return bool(low) and len(low) < 120 and any(marker in low for marker in _NUDGE_MARKERS)


def retrieval_question(question: str, history: list[dict[str, str]] | None) -> str:
    """«Подумай сам» не ищет следователя: к запросу добавляется исходная задача из истории."""
    q = (question or "").strip()
    if not _is_nudge(q):
        return q
    prior = ""
    for item in reversed(history or []):
        if (item.get("role") or "") != "user":
            continue
        content = (item.get("content") or "").strip()
        if not content or content == q or _is_nudge(content):
            continue
        prior = content
        break
    if not prior:
        return q
    return f"{prior}\n{q}"


def classify_wikirag_question(question: str) -> QuestionFocus:
    low = (question or "").strip().lower()
    # Принтеры/тонер раньше «сеть», иначе «принтер на сети» уходит в network.
    if any(
        k in low
        for k in (
            "принтер",
            "принтеры",
            "тонер",
            "toner",
            "картридж",
            "cartridge",
            "мфу",
            "расходник",
            "чернил",
        )
    ):
        return "printers"
    if any(
        k in low
        for k in (
            "риск",
            "риски",
            "уязвим",
            "threat",
            "security finding",
            "центр риск",
            "fleet health",
            "без антивирус",
            "rdp открыт",
            "smb1",
        )
    ):
        return "risks"
    # ПО раньше «установ*», иначе «у кого установлено Chrome» уходит в os_hardware.
    if any(
        k in low
        for k in (
            "програм",
            " софт",
            "1с",
            "1c",
            "установлен",
            "установлено",
            "по на",
            "какое по",
            "каталог по",
            "состав парка",
            "dr.web",
            "dr web",
            "антивирус",
            "каспер",
            "office",
            "chrome",
            "firefox",
        )
    ):
        return "software"
    if any(k in low for k in ("заявк", "тикет", "обращен", "инцидент")):
        return "tickets"
    if any(
        k in low
        for k in (
            "шлюз",
            "gateway",
            "коммутатор",
            "свитч",
            "switch",
            "маршрутизатор",
            "роутер",
            "router",
            "vlan",
            "подсет",
            "lldp",
            "cdp",
            "сетев",
            "mikrotik",
            "cisco",
            "точка доступа",
            "access point",
            "firewall",
            "межсетев",
            "network device",
        )
    ):
        return "network"
    if any(
        k in low
        for k in (
            "windows",
            "виндов",
            "win10",
            "win 10",
            "win11",
            "win 11",
            "операцион",
            "обнов",
            "апгрейд",
            "ставить",
            "upgrade",
            "желез",
            "ram",
            "озу",
            "процессор",
            "cpu",
            "gpu",
            "видеокарт",
            "мощност",
            "слаб",
            "кому лучше",
            "кого обнов",
            "диск",
            "ssd",
            "hdd",
        )
    ):
        return "os_hardware"
    return "general"


def is_small_talk(question: str) -> bool:
    q = question.strip().lower().rstrip("?!.…")
    if len(q) > 60:
        return False
    exact = {
        "привет",
        "здравствуй",
        "здравствуйте",
        "hi",
        "hello",
        "hey",
        "ку",
        "хай",
        "добрый день",
        "доброе утро",
        "добрый вечер",
        "как дела",
        "что делаешь",
    }
    if q in exact:
        return True
    # Инвентарные / wiki-вопросы всегда идут в RAG (как в script.py).
    inventory_keys = (
        "пк",
        "комп",
        "хост",
        "hostname",
        "озу",
        "ram",
        "cpu",
        "gpu",
        "win",
        "windows",
        "принтер",
        "заявк",
        "тег",
        "софт",
        "по ",
        "установ",
        "слаб",
        "сколько",
        "найди",
        "кто ",
        "у кого",
        "где ",
        "какой",
        "какая",
        "какие",
        "список",
        "corax",
        "документ",
        "файл",
        "md",
        "шлюз",
        "коммутатор",
        "свитч",
        "роутер",
        "vlan",
        "lldp",
        "сетев",
    )
    if any(k in q for k in inventory_keys):
        return False
    if len(q.split()) <= 2:
        keywords = ("документ", "файл", "найди", "расскаж", "что в", "где ", "как ", "почему", "заявк", "инструк")
        return not any(k in q for k in keywords)
    return False


_LM_ERROR_MARKERS = (
    "ошибка связи с lm studio",
    "lm studio:",
    "http/status",
    "channel error",
    "таймаут 504",
    "client error",
    "server error",
)
_CHANNEL_ERR_RE = re.compile(r"channel error", re.IGNORECASE)


def _is_error_turn(content: str) -> bool:
    low = (content or "").strip().lower()
    if not low:
        return True
    return any(m in low for m in _LM_ERROR_MARKERS)


def sanitize_chat_history(history: list[dict[str, str]]) -> list[dict[str, str]]:
    """Только успешные пары user→assistant; ошибки и «висячие» user не уходят в LM Studio."""
    pending_user: dict[str, str] | None = None
    pairs: list[tuple[dict[str, str], dict[str, str]]] = []

    for h in history:
        role = (h.get("role") or "").strip()
        if role not in ("user", "assistant"):
            continue
        content = (h.get("content") or "").strip()[:1500]
        if not content:
            continue
        if role == "user":
            pending_user = {"role": "user", "content": content}
            continue
        if role == "assistant":
            if _is_error_turn(content) or pending_user is None:
                pending_user = None
                continue
            pairs.append(
                (pending_user, {"role": "assistant", "content": normalize_assistant_for_history(content)})
            )
            pending_user = None

    # Только последняя пара — меньше шума и быстрее; новый чат приходит с history=[].
    out: list[dict[str, str]] = []
    for u, a in pairs[-1:]:
        out.append(u)
        out.append(a)
    return out


def _rag_user_suffix(question: str, focus: QuestionFocus) -> str:
    q = question.strip()
    hint = ""
    if focus in {"os_hardware", "software"}:
        hint = (
            "\nЕсли в контексте есть tool:search_computers / выборка ПК — опирайся на неё и на поле "
            "«Под фильтр попало»; не ограничивайся первыми двумя hostname из wiki-чанков."
        )
    elif focus == "tickets":
        hint = (
            "\nЕсли есть tool:search_tickets — разбери показанные заявки и итоги по статусам; "
            "не делай вывод только по одному фрагменту."
        )
    elif focus == "printers":
        hint = (
            "\nЕсли есть tool:search_printers — перечисли принтеры из выборки (имя, IP, тонер %). "
            "Не пиши «в контексте нет», если в блоке есть строки принтеров."
        )
    return f"\n\nВопрос: {q}{hint}\n\nОтвет:"


def build_messages(
    question: str,
    documents_block: str,
    history: list[dict[str, str]],
    *,
    corax_block: str = "",
    mode: ChatMode = "rag",
    data_char_budget: int | None = None,
    question_focus: QuestionFocus | None = None,
    response_mode: str = "fast",
) -> list[dict[str, str]]:
    del response_mode
    focus = question_focus or classify_wikirag_question(question)
    custom_prompt = ""
    if mode != "simple":
        from app.wikirag_options import get_system_prompt

        custom_prompt = get_system_prompt()
    system = WIKIRAG_SYSTEM_SIMPLE if mode == "simple" else (custom_prompt or WIKIRAG_SYSTEM_RAG)
    messages: list[dict[str, str]] = [{"role": "system", "content": system}]
    hist = [] if mode == "simple" else sanitize_chat_history(history)
    for h in hist:
        role = h.get("role") or "user"
        if role not in ("user", "assistant"):
            continue
        content = (h.get("content") or "").strip()[:1200]
        if content:
            messages.append({"role": role, "content": content})
    if mode == "simple":
        messages.append({"role": "user", "content": question.strip()})
    else:
        default_cap = int(getattr(settings, "wiki_rag_classic_context_chars", None) or 9_000)
        max_data = data_char_budget or default_cap
        # Live tool selections need headroom beyond classic RAG's ~9–10k slice.
        hard_cap = 16_000 if (corax_block or "").strip() else 10_000
        max_data = max(4_000, min(max_data, hard_cap))
        parts: list[str] = []
        corax = (corax_block or "").strip()
        ctx = (documents_block or "").strip()
        if corax:
            parts.append(corax)
        # Prefer keeping the full tool selection; trim wiki chunks first if over budget.
        if ctx:
            room = max_data - (len(corax) + (2 if corax else 0))
            if room >= 400:
                parts.append(ctx if len(ctx) <= room else ctx[: room - 20].rstrip() + "\n… [обрезано]")
        joined = "\n\n".join(parts).strip()
        if len(joined) > max_data:
            joined = joined[: max_data - 20].rstrip() + "\n… [обрезано]"
        if not joined:
            joined = "(контекст пуст — в индексе ничего не найдено)"
        lead = "" if custom_prompt else (
            "Факты бери из контекста. Если вопрос про выбор или приоритет — сравни цифры и дай конкретный ответ с расчётом. "
            "Не ищи в тексте готовую фразу «кому стоит».\n\n"
        )
        user_body = f"{lead}Контекст:\n{joined}{_rag_user_suffix(question, focus)}"
        messages.append({"role": "user", "content": user_body})
    return messages


def messages_stats(messages: list[dict[str, str]]) -> dict[str, Any]:
    total = sum(len(m.get("content") or "") for m in messages)
    return {
        "total_chars": total,
        "message_count": len(messages),
        "roles": [m.get("role") for m in messages],
    }


def _unescape_json_string(s: str) -> str:
    return (
        s.replace("\\n", "\n")
        .replace("\\r", "\r")
        .replace("\\t", "\t")
        .replace('\\"', '"')
        .replace("\\\\", "\\")
    )


def parse_assistant_json(raw: str) -> dict[str, Any] | None:
    text = (raw or "").strip()
    if not text:
        return None
    try:
        obj = json.loads(text)
        if isinstance(obj, dict):
            return obj
    except json.JSONDecodeError:
        pass
    m = re.search(r"\{[\s\S]*\}", text)
    if not m:
        return None
    try:
        obj = json.loads(m.group(0))
        return obj if isinstance(obj, dict) else None
    except json.JSONDecodeError:
        return None


def extract_answer_text(raw: str) -> str:
    """Текст для UI: plain text как есть; JSON — только если есть непустой answer."""
    text = _sanitize_model_output((raw or "").strip())
    if not text:
        return ""

    parsed = parse_assistant_json(text)
    if parsed:
        ans = parsed.get("answer")
        if isinstance(ans, str) and ans.strip():
            return _sanitize_model_output(ans.strip())
        # JSON без полезного answer — показываем исходник, не выбрасываем
        if not (text.startswith("{") and text.endswith("}")):
            return text

    if '"answer"' in text or "'answer'" in text:
        for pat in (
            r'"answer"\s*:\s*"((?:\\.|[^"\\])*)"\s*,\s*"(?:confidence|sources|follow_up|suggested_actions)"',
            r'"answer"\s*:\s*"((?:\\.|[^"\\])*)"\s*\}\s*$',
            r"'answer'\s*:\s*'((?:\\.|[^'\\])*)'\s*,\s*'(?:confidence|sources)",
        ):
            m = re.search(pat, text, re.DOTALL | re.IGNORECASE)
            if m:
                got = _unescape_json_string(m.group(1).strip())
                if got and not got.startswith("{"):
                    return _sanitize_model_output(got)

        m = re.search(r'"answer"\s*:\s*"(.*)', text, re.DOTALL | re.IGNORECASE)
        if m:
            tail = m.group(1)
            tail = re.split(r'"\s*,\s*"(?:confidence|sources|follow_up|suggested_actions)"', tail, maxsplit=1)[0]
            tail = re.sub(r'"\s*\}\s*$', "", tail).strip()
            got = _unescape_json_string(tail)
            if got:
                return _sanitize_model_output(got)

    return text


def _message_text_from_lm(msg: dict[str, Any]) -> str:
    """Текст ответа: content без think/reasoning-мусора; reasoning — только если content пуст."""
    if not isinstance(msg, dict):
        return ""
    main_parts: list[str] = []
    content = msg.get("content")
    if isinstance(content, str) and content.strip():
        main_parts.append(content.strip())
    elif isinstance(content, list):
        for block in content:
            if isinstance(block, dict):
                t = block.get("text") or block.get("content")
                if isinstance(t, str) and t.strip():
                    main_parts.append(t.strip())
    if main_parts:
        merged = _sanitize_model_output("\n".join(main_parts))
        if merged:
            return merged

    for key in ("reasoning_content", "reasoning"):
        v = msg.get(key)
        if isinstance(v, str) and v.strip():
            cleaned = _sanitize_model_output(v.strip())
            if cleaned and not _looks_like_reasoning_dump(cleaned):
                return cleaned
            # Truncated English CoT often still ends with a Russian draft — salvage it.
            extracted = _extract_russian_answer(v.strip())
            if extracted and not is_bad_lm_answer(extracted):
                return extracted
    return ""


_REASONING_KEYS = ("reasoning_content", "reasoning", "thinking")
_THINK_INNER_RE = re.compile(r"<\s*think\b[^>]*>([\s\S]*?)<\s*/\s*think\s*>", re.IGNORECASE)
_THINKING_MODEL_RE = re.compile(r"(?:^|[^a-z0-9])(?:r1|qwq|qwen3|reason|think|marco-o)", re.IGNORECASE)


def reasoning_from_message(msg: dict[str, Any] | None) -> str:
    """Reasoning text only. The visible answer stays in content."""
    if not isinstance(msg, dict):
        return ""
    parts: list[str] = []
    for key in _REASONING_KEYS:
        value = msg.get(key)
        if isinstance(value, str) and value.strip():
            parts.append(value.strip())
    content = msg.get("content")
    if isinstance(content, str) and re.search(r"<\s*think\b", content, re.IGNORECASE):
        for match in _THINK_INNER_RE.finditer(content):
            inner = (match.group(1) or "").strip()
            if inner:
                parts.append(inner)
        open_at = re.search(r"<\s*think\b[^>]*>", content, re.IGNORECASE)
        if open_at and not re.search(r"<\s*/\s*think\s*>", content[open_at.end() :], re.IGNORECASE):
            tail = content[open_at.end() :].strip()
            if tail:
                parts.append(tail)
    text = "\n\n".join(dict.fromkeys(parts)).strip()
    return text[:6000]


def _split_stream_think(buf: str, in_think: bool) -> tuple[str, str, str, bool]:
    """Split a stream buffer into visible answer and think text. Holds an unfinished tag."""
    visible: list[str] = []
    hidden: list[str] = []
    text = buf or ""
    while text:
        if in_think:
            close = re.search(r"<\s*/\s*think\s*>", text, re.IGNORECASE)
            if not close:
                hold = 16 if len(text) > 16 else 0
                hidden.append(text[:-hold] if hold else text)
                return "".join(visible), "".join(hidden), text[-hold:] if hold else "", True
            hidden.append(text[: close.start()])
            text = text[close.end() :]
            in_think = False
            continue
        open_at = re.search(r"<\s*think\b[^>]*>", text, re.IGNORECASE)
        if not open_at:
            partial = re.search(r"<[^>]*$", text)
            if partial and "<" in partial.group(0):
                visible.append(text[: partial.start()])
                return "".join(visible), "".join(hidden), text[partial.start() :], False
            visible.append(text)
            break
        visible.append(text[: open_at.start()])
        text = text[open_at.end() :]
        in_think = True
    return "".join(visible), "".join(hidden), "", in_think


def reasoning_from_delta(delta: dict[str, Any] | None) -> str:
    if not isinstance(delta, dict):
        return ""
    parts: list[str] = []
    for key in _REASONING_KEYS:
        value = delta.get(key)
        if isinstance(value, str) and value:
            parts.append(value)
    return "".join(parts)


def model_may_think(model: str | None) -> bool:
    return bool(_THINKING_MODEL_RE.search(model or ""))


def clip_reasoning(text: str, limit: int = 4000) -> str:
    body = (text or "").strip()
    if len(body) <= limit:
        return body
    return body[: limit - 1].rstrip() + "…"


def _has_reasoning_only(msg: dict[str, Any]) -> bool:
    """True if LM filled reasoning_* but left content empty (typical for thinking models)."""
    if not isinstance(msg, dict):
        return False
    content = msg.get("content")
    if isinstance(content, str) and content.strip():
        return False
    if isinstance(content, list):
        for block in content:
            if isinstance(block, dict):
                t = block.get("text") or block.get("content")
                if isinstance(t, str) and t.strip():
                    return False
    for key in _REASONING_KEYS:
        v = msg.get(key)
        if isinstance(v, str) and v.strip():
            return True
    return False


_EMPTY_LENGTH_HINT = (
    "\n\n[Служебно: ответь сразу по-русски финальным текстом. "
    "Без thinking process, без плана, без английских рассуждений.]"
)


_FINISH_ANSWER_HINT = (
    "\n\n[Служебно: рассуждение уже есть. Теперь напиши только готовый ответ по-русски.]"
)


def _append_finish_answer_hint(messages: list[dict[str, str]]) -> list[dict[str, str]]:
    out = [dict(m) for m in messages]
    for i in range(len(out) - 1, -1, -1):
        if out[i].get("role") == "user":
            body = (out[i].get("content") or "").rstrip()
            if _FINISH_ANSWER_HINT.strip() not in body:
                out[i]["content"] = body + _FINISH_ANSWER_HINT
            break
    return out


def _append_no_think_hint(messages: list[dict[str, str]]) -> list[dict[str, str]]:
    out = [dict(m) for m in messages]
    for i in range(len(out) - 1, -1, -1):
        if out[i].get("role") == "user":
            body = (out[i].get("content") or "").rstrip()
            if _EMPTY_LENGTH_HINT.strip() not in body:
                out[i]["content"] = body + _EMPTY_LENGTH_HINT
            break
    return out


def coerce_parsed(raw: str) -> dict[str, Any]:
    answer = extract_answer_text(raw)
    if not answer:
        answer = _sanitize_model_output((raw or "").strip())
    if not answer or is_bad_lm_answer(answer):
        answer = ""
    if not answer:
        answer = "Модель не вернула текст. Попробуйте короче вопрос или отключите «Подмешивать CORAX» в настройках чата."
    parsed = parse_assistant_json(raw) or {}
    sources = parsed.get("sources") if isinstance(parsed.get("sources"), list) else []
    return {
        "answer": answer,
        "confidence": parsed.get("confidence") or "medium",
        "sources": sources,
        "follow_up_questions": parsed.get("follow_up_questions") or [],
        "suggested_actions": parsed.get("suggested_actions") or [],
        "_plain_text": not bool(parse_assistant_json(raw)),
    }


def normalize_assistant_for_history(content: str) -> str:
    c = (content or "").strip()
    if not c:
        return c
    if c.startswith("{") and ("answer" in c or '"answer"' in c):
        return extract_answer_text(c)[:1500]
    return c[:1500]


def _messages_without_system_role(messages: list[dict[str, str]]) -> list[dict[str, str]]:
    """
    Фолбэк для моделей/шаблонов LM Studio, где разрешены только user/assistant.
    Переносим system-инструкцию в начало первого user-сообщения.
    """
    if not messages:
        return messages
    system_parts: list[str] = []
    out: list[dict[str, str]] = []
    for m in messages:
        role = (m.get("role") or "").strip()
        content = (m.get("content") or "").strip()
        if not content:
            continue
        if role == "system":
            system_parts.append(content)
            continue
        if role in ("user", "assistant"):
            out.append({"role": role, "content": content})
    if system_parts:
        preface = "Инструкция:\n" + "\n\n".join(system_parts).strip()
        if out and out[0].get("role") == "user":
            out[0]["content"] = f"{preface}\n\n{out[0]['content']}"
        else:
            out.insert(0, {"role": "user", "content": preface})
    return out


async def _fetch_model_ids(client: httpx.AsyncClient, base: str) -> list[str]:
    res = await client.get(f"{base}/models")
    if res.status_code != 200:
        return []
    data = res.json()
    models = data.get("data") if isinstance(data, dict) else data
    ids: list[str] = []
    if isinstance(models, list):
        for m in models:
            if isinstance(m, dict) and m.get("id"):
                ids.append(str(m["id"]))
    return ids


def _pick_model(configured: str, available: list[str], preferred: str | None = None) -> str | None:
    pref = (preferred or "").strip()
    if pref and available:
        for mid in available:
            if mid == pref or pref in mid or mid.endswith(pref.split("/")[-1]):
                return mid
    cfg = (configured or "").strip()
    if not available:
        return pref or cfg or None
    if len(available) == 1:
        return available[0]
    if cfg:
        for mid in available:
            if mid == cfg or cfg in mid or mid.endswith(cfg.split("/")[-1]):
                return mid
    for mid in available:
        if "gemma" in mid.lower():
            return mid
    return available[0]


def _parse_tool_calls(msg: dict[str, Any]) -> list[dict[str, Any]]:
    """Normalize OpenAI-style tool_calls from a chat completion message."""
    raw = msg.get("tool_calls")
    if not isinstance(raw, list):
        return []
    out: list[dict[str, Any]] = []
    for i, tc in enumerate(raw):
        if not isinstance(tc, dict):
            continue
        fn = tc.get("function") if isinstance(tc.get("function"), dict) else {}
        name = str(fn.get("name") or tc.get("name") or "").strip()
        if not name:
            continue
        args_raw = fn.get("arguments", tc.get("arguments", "{}"))
        if isinstance(args_raw, dict):
            args = args_raw
        else:
            try:
                args = json.loads(args_raw or "{}")
                if not isinstance(args, dict):
                    args = {}
            except (TypeError, json.JSONDecodeError):
                args = {}
        out.append(
            {
                "id": str(tc.get("id") or f"call_{i}"),
                "type": "function",
                "function": {"name": name, "arguments": json.dumps(args, ensure_ascii=False)},
                "name": name,
                "arguments": args,
            }
        )
    return out


@dataclass
class LmChatResult:
    content: str
    model: str | None
    tool_calls: list[dict[str, Any]]
    finish_reason: str
    raw_message: dict[str, Any]
    reasoning: str = ""


async def lm_studio_chat_raw(
    messages: list[dict[str, Any]],
    *,
    base_url: str | None = None,
    model: str | None = None,
    mode: ChatMode = "rag",
    response_mode: str = "fast",
    tools: list[dict[str, Any]] | None = None,
    tool_choice: str | dict[str, Any] | None = None,
    max_tokens_override: int | None = None,
) -> LmChatResult:
    """One non-stream completion; optionally with OpenAI tools. Returns tool_calls when present."""
    base = _base_url(base_url)
    provider = detect_llm_provider(base)
    label = llm_provider_label(provider)
    read_timeout = float(settings.lm_studio_timeout_seconds or 300)
    configured = (settings.lm_studio_model or "").strip()
    preferred = (model or "").strip() or None
    last_len = len(str((messages[-1].get("content") or ""))) if messages else 0
    max_tokens = max_tokens_override or completion_max_tokens(
        mode=mode, response_mode=response_mode, last_user_chars=last_len
    )

    attempt_messages: list[dict[str, Any]] = [dict(m) for m in messages]
    last_detail = ""
    role_fallback_applied = False
    length_retry_done = False
    tools_stripped = False
    think_disabled = False
    _MAX_OUT_TOKENS = 4096
    picked_model = preferred or configured or None

    async with _lm_client(read=read_timeout) as client:
        url = f"{base}/chat/completions"
        for attempt in range(4):
            payload: dict[str, Any] = {
                "messages": attempt_messages,
                "temperature": sampling_temperature(mode=mode),
                "top_p": 0.9 if mode == "rag" else 0.95,
                "max_tokens": max_tokens,
                "stream": False,
            }
            if mode == "rag":
                payload["seed"] = 42
            if provider == "ollama":
                payload["options"] = _ollama_options(max_tokens=max_tokens, mode=mode)
                if model_may_think(picked_model) and not think_disabled:
                    payload["think"] = True
            if picked_model:
                payload["model"] = picked_model
            if tools and not tools_stripped:
                payload["tools"] = tools
                payload["tool_choice"] = tool_choice or "auto"

            try:
                res = await client.post(url, json=payload)
            except httpx.ReadTimeout as e:
                hint = (
                    "Увеличьте num_predict / timeout в Ollama или упростите вопрос."
                    if provider == "ollama"
                    else "Увеличьте Server Timeout в LM Studio."
                )
                raise RuntimeError(f"{label} не ответил за {int(read_timeout)} с. {hint}") from e
            except httpx.ConnectError as e:
                hint = (
                    "Запустите Ollama (`ollama serve`) и проверьте URL."
                    if provider == "ollama"
                    else "Проверьте, что Local Server запущен."
                )
                raise RuntimeError(f"Нет соединения с {label} ({base}). {hint}") from e
            except httpx.HTTPError as e:
                raise RuntimeError(f"Нет связи с {label} ({base}): {e}") from e

            if res.status_code == 200:
                try:
                    data = res.json()
                except Exception as e:
                    raise RuntimeError(f"{label} вернул не JSON") from e
                choices = data.get("choices") or []
                if not choices:
                    raise RuntimeError(f"{label} вернул пустой ответ")
                choice0 = choices[0] if isinstance(choices[0], dict) else {}
                msg = choice0.get("message") or {}
                if not isinstance(msg, dict):
                    msg = {}
                tool_calls = _parse_tool_calls(msg)
                content = _message_text_from_lm(msg)
                reasoning = reasoning_from_message(msg)
                fr = str(choice0.get("finish_reason") or data.get("finish_reason") or "").lower()
                used_model = data.get("model") or picked_model
                if tool_calls:
                    return LmChatResult(
                        content=content or "",
                        model=used_model,
                        tool_calls=tool_calls,
                        finish_reason=fr or "tool_calls",
                        raw_message=msg,
                        reasoning=reasoning,
                    )
                if content:
                    return LmChatResult(
                        content=content,
                        model=used_model,
                        tool_calls=[],
                        finish_reason=fr or "stop",
                        raw_message=msg,
                        reasoning=reasoning,
                    )
                if (
                    not length_retry_done
                    and attempt < 3
                    and (fr in ("length", "max_tokens") or _has_reasoning_only(msg) or bool(reasoning))
                ):
                    length_retry_done = True
                    max_tokens = min(_MAX_OUT_TOKENS, max(max_tokens * 2, 3072))
                    # Thinking already happened. Ask only for the finished answer and keep the reasoning.
                    attempt_messages = _append_finish_answer_hint(
                        [{**m, "content": str(m.get("content") or "")} for m in attempt_messages]
                    )
                    continue
                raise RuntimeError(
                    f"{label} вернул пустой текст (finish_reason={fr!r}). "
                    "Попробуйте модель без reasoning или увеличьте LM_STUDIO_MAX_TOKENS."
                )

            body_text = res.text
            try:
                body_json = res.json()
            except Exception:
                body_json = None
            last_detail = parse_lm_error_body(body_text, body_json)
            low = (last_detail or "").lower()
            if (
                provider == "ollama"
                and not think_disabled
                and "think" in low
                and res.status_code in (400, 422)
            ):
                think_disabled = True
                continue
            if tools and not tools_stripped and (
                "tool" in low or "function" in low or res.status_code in (400, 422)
            ):
                tools_stripped = True
                continue
            if is_context_overflow_error(last_detail) and attempt < 3:
                attempt_messages = shrink_messages(
                    [{**m, "content": str(m.get("content") or "")} for m in attempt_messages]
                )
                max_tokens = max(256, int(max_tokens * 0.8))
                continue
            if (
                "only user and assistant roles are supported" in low
                and not role_fallback_applied
                and attempt < 3
            ):
                attempt_messages = _messages_without_system_role(
                    [{**m, "content": str(m.get("content") or "")} for m in attempt_messages]
                )
                role_fallback_applied = True
                continue
            if _CHANNEL_ERR_RE.search(last_detail or "") and attempt < 3:
                attempt_messages = shrink_messages(
                    [{**m, "content": str(m.get("content") or "")} for m in attempt_messages]
                )
                max_tokens = max(256, int(max_tokens * 0.7))
                continue
            if res.status_code == 504:
                raise RuntimeError(human_lm_studio_error(504, last_detail, provider=provider))
            raise RuntimeError(human_lm_studio_error(res.status_code, last_detail, provider=provider))

    raise RuntimeError(
        human_lm_studio_error(0, last_detail or "неизвестная ошибка", provider=provider)
    )


async def lm_studio_chat(
    messages: list[dict[str, str]],
    *,
    base_url: str | None = None,
    model: str | None = None,
    mode: ChatMode = "rag",
    response_mode: str = "fast",
) -> tuple[str, str | None]:
    result = await lm_studio_chat_raw(
        list(messages),
        base_url=base_url,
        model=model,
        mode=mode,
        response_mode=response_mode,
    )
    return result.content, result.model


def _continuation_messages(messages: list[dict[str, Any]], partial: str) -> list[dict[str, str]]:
    """Ask the model to continue from a truncated answer without re-dumping tools."""
    system = ""
    for m in messages:
        if m.get("role") == "system":
            system = str(m.get("content") or "")
            break
    clipped = (partial or "").strip()
    if len(clipped) > 2500:
        clipped = clipped[-2500:]
    out: list[dict[str, str]] = []
    if system:
        out.append({"role": "system", "content": system})
    out.append(
        {
            "role": "user",
            "content": (
                "Предыдущий ответ оборвался. Продолжи строго с места обрыва "
                "по-русски, без повтора уже сказанного и без thinking process.\n\n"
                f"Обрыв:\n{clipped}"
            ),
        }
    )
    return _append_no_think_hint(out)


def read_stream_usage(event: dict[str, Any]) -> tuple[int | None, int | None]:
    """Токены ответа и длительность генерации из чанка Ollama или OpenAI.

    eval_duration приходит в наносекундах, если сервер его отдаёт.
    """
    tokens: int | None = None
    duration_ns: int | None = None
    usage = event.get("usage")
    if isinstance(usage, dict):
        for key in ("completion_tokens", "eval_count"):
            val = usage.get(key)
            if isinstance(val, int) and val >= 0:
                tokens = val
                break
        dur = usage.get("eval_duration")
        if isinstance(dur, int) and dur > 0:
            duration_ns = dur
    if tokens is None:
        val = event.get("eval_count")
        if isinstance(val, int) and val >= 0:
            tokens = val
    if duration_ns is None:
        dur = event.get("eval_duration")
        if isinstance(dur, int) and dur > 0:
            duration_ns = dur
    return tokens, duration_ns


def tokens_per_second(
    tokens: int,
    *,
    eval_duration_ns: int | None,
    elapsed_s: float | None,
) -> float | None:
    """Скорость генерации по более длинным из двух часов.

    Ollama считает только чистый eval и завышает то, что видно на экране.
    Настенные часы стартуют на уже пришедшем первом токене, поэтому интервал
    растягивается на один пропуск.
    """
    if tokens <= 0:
        return None
    durations: list[float] = []
    if eval_duration_ns and eval_duration_ns > 0:
        durations.append(eval_duration_ns / 1_000_000_000)
    if elapsed_s and elapsed_s >= 0.05:
        gaps = max(tokens - 1, 1)
        durations.append(elapsed_s * tokens / gaps)
    if not durations:
        return None
    return round(tokens / max(durations), 1)


async def lm_studio_chat_stream(
    messages: list[dict[str, str]],
    *,
    base_url: str | None = None,
    model: str | None = None,
    mode: ChatMode = "rag",
    response_mode: str = "fast",
    question: str = "",
) -> AsyncIterator[tuple[str, str | None, dict[str, Any] | None]]:
    """Стримит текстовые delta OpenAI-compatible chat completion.

    Модель выбирается без /models, чтобы первый токен не ждал лишний запрос.
    При finish_reason=length / пустом / слабом ответе — один non-stream continuation.
    """
    base = _base_url(base_url)
    provider = detect_llm_provider(base)
    label = llm_provider_label(provider)
    read_timeout = float(settings.lm_studio_timeout_seconds or 300)
    configured = (settings.lm_studio_model or "").strip()
    picked_model = (model or "").strip() or configured or None
    last_len = len((messages[-1].get("content") or "")) if messages else 0
    max_tokens = completion_max_tokens(mode=mode, response_mode=response_mode, last_user_chars=last_len)

    payload: dict[str, Any] = {
        "messages": messages,
        "temperature": sampling_temperature(mode=mode),
        "top_p": 0.9 if mode == "rag" else 0.95,
        "max_tokens": max_tokens,
        "stream": True,
    }
    if mode == "rag":
        payload["seed"] = 42
    if provider == "ollama":
        # Без num_ctx Ollama часто сидит на 4096, а CORAX шлёт большой RAG — ответ превращается в кашу.
        payload["options"] = _ollama_options(max_tokens=max_tokens, mode=mode)
        # Финальный чанк тогда содержит usage.completion_tokens — из него считается ток/с.
        payload["stream_options"] = {"include_usage": True}
        if model_may_think(picked_model):
            payload["think"] = True
    if picked_model:
        payload["model"] = picked_model

    assembled: list[str] = []
    reasoning_parts: list[str] = []
    think_buf = ""
    in_think = False
    finish_reason = ""
    used_model = picked_model

    async with _lm_client(read=read_timeout) as client:
        try:
            body = payload
            while True:
                async with client.stream("POST", f"{base}/chat/completions", json=body) as res:
                    # Старый Ollama не знает stream_options и отвечает 400. Повтор без него всё равно стримит текст.
                    if res.status_code == 400 and "stream_options" in body:
                        await res.aread()
                        body = {key: value for key, value in body.items() if key != "stream_options"}
                        continue
                    if res.status_code in (400, 422) and body.get("think"):
                        await res.aread()
                        body = {key: value for key, value in body.items() if key != "think"}
                        continue
                    if res.status_code != 200:
                        detail = await res.aread()
                        raise RuntimeError(f"{label}: HTTP {res.status_code}: {detail.decode(errors='replace')[:500]}")
                    usage_tokens: int | None = None
                    eval_duration_ns: int | None = None
                    chunk_count = 0
                    gen_start: float | None = None
                    gen_end: float | None = None
                    async for line in res.aiter_lines():
                        if not line.startswith("data:"):
                            continue
                        data = line[5:].strip()
                        if not data or data == "[DONE]":
                            continue
                        try:
                            event = json.loads(data)
                        except json.JSONDecodeError:
                            continue
                        if not isinstance(event, dict):
                            continue
                        if event.get("model"):
                            used_model = str(event["model"])
                        got_tokens, got_duration = read_stream_usage(event)
                        if got_tokens is not None:
                            usage_tokens = got_tokens
                        if got_duration is not None:
                            eval_duration_ns = got_duration
                        choices = event.get("choices")
                        if not isinstance(choices, list) or not choices:
                            continue
                        choice = choices[0] if isinstance(choices[0], dict) else {}
                        fr = choice.get("finish_reason") or event.get("finish_reason")
                        if isinstance(fr, str) and fr:
                            finish_reason = fr.lower()
                        delta = choice.get("delta") or {}
                        if not isinstance(delta, dict):
                            continue
                        thought = reasoning_from_delta(delta)
                        if thought:
                            reasoning_parts.append(thought)
                            yield "", used_model, {"reasoning_delta": thought}
                        pieces: list[str] = []
                        content = delta.get("content")
                        raw_piece = ""
                        if isinstance(content, str) and content:
                            raw_piece = content
                        elif isinstance(content, list):
                            bits: list[str] = []
                            for block in content:
                                if isinstance(block, dict):
                                    t = block.get("text") or block.get("content")
                                    if isinstance(t, str) and t:
                                        bits.append(t)
                            raw_piece = "".join(bits)
                        if raw_piece:
                            think_buf += raw_piece
                            visible, hidden, think_buf, in_think = _split_stream_think(think_buf, in_think)
                            if hidden:
                                reasoning_parts.append(hidden)
                                yield "", used_model, {"reasoning_delta": hidden}
                            if visible:
                                pieces.append(visible)
                        if pieces:
                            now = time.perf_counter()
                            if gen_start is None:
                                gen_start = now
                            gen_end = now
                            chunk_count += len(pieces)
                        for piece in pieces:
                            assembled.append(piece)
                            yield piece, used_model, None
                    if think_buf and in_think:
                        reasoning_parts.append(think_buf)
                        yield "", used_model, {"reasoning_delta": think_buf}
                        think_buf = ""
                    elif think_buf:
                        assembled.append(think_buf)
                        yield think_buf, used_model, None
                        think_buf = ""
                    if reasoning_parts:
                        yield "", used_model, {"reasoning_done": True, "reasoning": clip_reasoning("".join(reasoning_parts))}
                    if provider == "ollama":
                        tokens = usage_tokens or chunk_count
                        elapsed = (gen_end - gen_start) if gen_start is not None and gen_end is not None else None
                        rate = tokens_per_second(tokens, eval_duration_ns=eval_duration_ns, elapsed_s=elapsed)
                        if rate is not None:
                            yield (
                                "",
                                used_model,
                                {
                                    "provider": "ollama",
                                    "completion_tokens": tokens,
                                    "tokens_per_second": rate,
                                    "finish_reason": finish_reason or None,
                                },
                            )
                    break
        except httpx.ReadTimeout as e:
            raise RuntimeError(f"{label} не передал данные за {int(read_timeout)} с.") from e
        except httpx.ConnectError as e:
            hint = (
                "Запустите Ollama (`ollama serve`) и проверьте URL."
                if provider == "ollama"
                else "Проверьте, что Local Server запущен."
            )
            raise RuntimeError(f"Нет соединения с {label} ({base}). {hint}") from e
        except httpx.HTTPError as e:
            raise RuntimeError(f"Нет связи с {label} ({base}): {e}") from e

    text = _sanitize_model_output("".join(assembled))
    need_continue = (
        finish_reason in ("length", "max_tokens")
        or not text
        or is_weak_or_truncated_answer(text, question=question)
    )
    if not need_continue:
        return
    try:
        cont_msgs = _continuation_messages(list(messages), text or "".join(assembled))
        cont_budget = min(4096, max(max_tokens * 2, 2048))
        result = await lm_studio_chat_raw(
            cont_msgs,
            base_url=base_url,
            model=model,
            mode=mode,
            response_mode=response_mode,
            max_tokens_override=cont_budget,
        )
        extra = (result.content or "").strip()
        if (result.reasoning or "").strip():
            yield "", result.model or used_model, {
                "reasoning_done": True,
                "reasoning": clip_reasoning(result.reasoning),
            }
        if not extra:
            return
        # If first pass was empty/weak — replace by yielding only continuation
        # (UI already got weak deltas; append continuation so the answer completes).
        if text and not is_weak_or_truncated_answer(text, question=question):
            # True length cut: append with a newline separator if needed.
            if not text.endswith(("\n", " ", "-", "—")):
                yield "\n", result.model or used_model, {"continued": True}
            yield extra, result.model or used_model, {"continued": True}
        else:
            # Weak/empty first pass: still append so user sees something usable.
            if text:
                yield "\n", result.model or used_model, {"continued": True}
            yield extra, result.model or used_model, {"continued": True}
    except Exception:
        # Continuation is best-effort — keep whatever the stream already sent.
        return


async def lm_studio_health(*, base_url: str | None = None, preferred_model: str | None = None) -> dict[str, Any]:
    try:
        base = _base_url(base_url)
    except ValueError as e:
        return {"ok": False, "detail": str(e), "proxy_bypass": True, "base_url": base_url}
    provider = detect_llm_provider(base)
    label = llm_provider_label(provider)
    configured = (settings.lm_studio_model or "").strip()
    try:
        async with _lm_client(read=30.0) as client:
            res = await client.get(f"{base}/models")
            if res.status_code == 200:
                ids = await _fetch_model_ids(client, base)
                picked = _pick_model(configured, ids, preferred_model)
                return {
                    "ok": True,
                    "models": ids[:20],
                    "selected_model": picked,
                    "base_url": base,
                    "provider": provider,
                    "detail": f"Модель: {picked}" if picked else f"{label} доступен",
                    "proxy_bypass": True,
                }
            if res.status_code == 504:
                picked = preferred_model or configured or None
                return {
                    "ok": True,
                    "models": [picked] if picked else [],
                    "selected_model": picked,
                    "base_url": base,
                    "provider": provider,
                    "detail": (
                        f"Сервер отвечает (504 на /models). Модель должна быть загружена в {label}."
                    ),
                    "proxy_bypass": True,
                }
            return {
                "ok": False,
                "detail": f"HTTP {res.status_code}",
                "proxy_bypass": True,
                "base_url": base,
                "provider": provider,
            }
    except httpx.ConnectError:
        if provider == "ollama":
            hint = "Запустите Ollama (`ollama serve`) и `ollama pull <модель>`, порт 11434."
        elif provider == "lm_studio":
            hint = "LM Studio → Start Server, порт 1234."
        else:
            hint = "Проверьте, что OpenAI-совместимый сервер запущен и URL оканчивается на /v1."
        return {
            "ok": False,
            "detail": f"Нет соединения с {base}. {hint}",
            "proxy_bypass": True,
            "base_url": base,
            "provider": provider,
        }
    except httpx.ReadTimeout:
        picked = preferred_model or configured or None
        return {
            "ok": True,
            "models": [picked] if picked else [],
            "selected_model": picked,
            "base_url": base,
            "provider": provider,
            "detail": "Медленный ответ /models — попробуйте отправить сообщение",
            "proxy_bypass": True,
        }
    except Exception as e:
        return {
            "ok": False,
            "detail": str(e),
            "proxy_bypass": True,
            "base_url": base,
            "provider": provider,
        }
