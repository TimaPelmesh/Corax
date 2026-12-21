"""Keyword category for a ticket. The longest matching signs win, not the first rule."""

from __future__ import annotations

# (signs, preferred path). A longer sign beats a short one, so «установить 1С»
# is software and «замена монитора» stays a peripheral.
CATEGORY_RULES: list[tuple[tuple[str, ...], str]] = [
    (
        ("монитор", "дисплей", "клавиатур", "мыш", "перифери", "наушник", "колонк", "веб-камер", "вебкамер"),
        "Оборудование > Проблемы с периферийными устройствами",
    ),
    (("картридж", "тонер", "чернил"), "Принтеры и Сканеры > Замена картриджей"),
    (("замин", "замят"), "Принтеры и Сканеры > Замина бумаги"),
    (
        ("драйвер принтер", "не видит принтер", "подключ принтер", "драйвер мфу"),
        "Принтеры и Сканеры > Подключение и драйвер",
    ),
    (("принтер", "сканер", "мфу", "печать", "не печата", "бумаг"), "Принтеры и Сканеры > Прочее"),
    (("bitrix", "битрикс", "б24", "b24"), "Програмное обеспечение > Прочее ПО"),
    (
        ("отбивк", "не приходит пись", "не доходит пись", "письма не приход"),
        "Програмное обеспечение > Outlook > Отбивка почты",
    ),
    (("переадрес",), "Програмное обеспечение > Outlook > Переадресация"),
    (("outlook", "аутлук"), "Програмное обеспечение > Outlook"),
    (("почт", "email", "e-mail"), "Програмное обеспечение > Почта"),
    (
        ("установ", "инсталл", "1с", "1c", "office", "программн", "програм"),
        "Програмное обеспечение > Установка и обновление программ",
    ),
    (("rdp", "удаленн", "remote", "citrix"), "Програмное обеспечение > Настройка удаленного рабочего места"),
    (("vpn", "впн"), "Связь > VPN"),
    (("windows", "операцион", "обновление ос"), "Програмное обеспечение > Обновление ОС"),
    (("zoom", "teams", "trueconf", "видеоконферен", "презентац", "проектор"), "Видеоконференции и презентации"),
    (("интернет", "wifi", "wi-fi", "сеть", "кабель", "пинг"), "Связь > Проблемы с интернетом"),
    (("телефон", "атс", "voip", "трубк"), "Связь > Проблемы с телефонией"),
    (
        ("системн блок", "системный блок", "не включа", "синий экран", "bsod", "перезагруз"),
        "Оборудование > Проблемы с системным блоком",
    ),
    (
        ("доп. оборуд", "дополнительн", "оператив", "видеокарт", "ssd"),
        "Оборудование > Установка доп. оборудования",
    ),
    (("антивирус", "kaspersky", "каспер", "defender", "вирус"), "Безопасность > Антивирус"),
    (
        ("сброс парол", "забыл парол", "сменить парол", "парол", "блокировк", "разблокир"),
        "Доступ > Пароль и блокировка",
    ),
    (("права доступ", "нет прав", "доступ к папк"), "Доступ > Права доступа"),
    (
        ("учётн", "учетн", "учетк", "учётк", "завести пользов"),
        "Доступ > Учётная запись",
    ),
    (("демонтаж",), "Организационные вопросы > демонтаж места сотрудника"),
    (("перенос", "переезд"), "Организационные вопросы > Перенос рабочего места"),
    (("новый сотрудник", "рабочее место для"), "Организационные вопросы > Рабочее место для нового сотрудника"),
]


def match_category_path(candidate: str, paths: list[str]) -> str | None:
    text = (candidate or "").strip()
    if not text:
        return None
    low = text.lower()
    for path in paths:
        if path.lower() == low:
            return path
    for path in paths:
        if low in path.lower() or path.lower() in low:
            return path
    last = low.split(">")[-1].strip()
    for path in paths:
        if path.lower().split(">")[-1].strip() == last:
            return path
    return None


def classify_category_fast(title: str, description: str, paths: list[str]) -> str | None:
    text = f"{title}\n{description}".lower()
    best_score = 0
    best: str | None = None
    for keys, preferred in CATEGORY_RULES:
        score = sum(len(key) for key in keys if key in text)
        if score <= best_score:
            continue
        hit = match_category_path(preferred, paths)
        if hit is None:
            root = preferred.split(">")[0].strip().lower()
            for path in paths:
                if path.lower().startswith(root):
                    hit = path
                    break
        if hit is None:
            continue
        best_score = score
        best = hit
    return best
