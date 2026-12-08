"""Keyword category for a ticket. The device in the text wins over the word «замена»."""

from __future__ import annotations

CATEGORY_RULES: list[tuple[tuple[str, ...], str]] = [
    # «замена» alone is not a cartridge. «замена монитора» is a peripheral.
    (("монитор", "дисплей", "клавиатур", "мыш", "перифери", "наушник", "колонк", "веб-камер", "вебкамер"), "Оборудование > Проблемы с периферийными устройствами"),
    (("картридж", "тонер", "чернил"), "Принтеры и Сканеры > Замена картриджей"),
    (("замин", "бумаг"), "Принтеры и Сканеры > Замина бумаги"),
    (("принтер", "сканер", "мфу", "печать", "не печата"), "Принтеры и Сканеры > Прочее"),
    (("bitrix", "битрикс", "б24", "b24"), "Програмное обеспечение > Прочее ПО"),
    (("outlook", "почт", "отбивк"), "Програмное обеспечение > Outlook > Отбивка почты"),
    (("переадрес",), "Програмное обеспечение > Outlook > Переадресация"),
    (("outlook",), "Програмное обеспечение > Outlook"),
    (("rdp", "удаленн", "remote", "vpn", "citrix"), "Програмное обеспечение > Настройка удаленного рабочего места"),
    (("windows", "обновлен", "ос ", "операцион"), "Програмное обеспечение > Обновление ОС"),
    (("zoom", "teams", "trueconf", "видеоконферен", "презентац", "проектор"), "Видеоконференции и презентации"),
    (("интернет", "wifi", "wi-fi", "сеть", "кабель", "пинг"), "Связь > Проблемы с интернетом"),
    (("телефон", "атс", "voip", "трубк"), "Связь > Проблемы с телефонией"),
    (("системн", "системный блок", "не включа", "синий экран", "bsod", "перезагруз"), "Оборудование > Проблемы с системным блоком"),
    (("установ", "доп. оборуд", "дополнительн"), "Оборудование > Установка доп. оборудования"),
    (("демонтаж",), "Организационные вопросы > демонтаж места сотрудника"),
    (("перенос", "переезд"), "Организационные вопросы > Перенос рабочего места"),
    (("новый сотрудник", "рабочее место для"), "Организационные вопросы > Рабочее место для нового сотрудника"),
    (("организац",), "Организационные вопросы"),
    (("програм", "софт", "office", "1с", "1c"), "Програмное обеспечение > Прочее ПО"),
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
    for keys, preferred in CATEGORY_RULES:
        if any(key in text for key in keys):
            hit = match_category_path(preferred, paths)
            if hit:
                return hit
            root = preferred.split(">")[0].strip().lower()
            for path in paths:
                if path.lower().startswith(root):
                    return path
    return None
