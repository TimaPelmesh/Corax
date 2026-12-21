from app.wikirag_index import (
    chunk_overlap,
    chunk_size,
    chunk_structured,
    document_outline,
    normalize_document_text,
    outline_titles,
    prepare_document_chunks,
)
from app.wikirag_tools import tool_survey_wiki


def test_chunk_defaults_are_1500_300(monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "wiki_rag_chunk_size", 1500)
    monkeypatch.setattr(settings, "wiki_rag_chunk_overlap", 300)
    assert chunk_size() == 1500
    assert chunk_overlap() == 300


def test_structured_chunks_keep_each_heading_with_its_body():
    pieces = chunk_structured(
        "# Раздел\n\nабаобабы встречаются только здесь.\n\n# Другой\n\nОбычный текст.",
        filename="регламент.md",
        size=80,
    )
    assert len(pieces) == 2
    assert "раздел: Раздел" in pieces[0].text
    assert "абаобабы" in pieces[0].text
    assert "абаобабы" not in pieces[1].text
    assert pieces[0].meta["section"] == "Раздел"
    assert pieces[1].meta["section"] == "Другой"
    outline = document_outline(pieces)
    assert outline_titles(outline) == ["Раздел", "Другой"]


def test_wrapped_prose_joins_and_code_fence_does_not():
    prose = normalize_document_text(
        "Это достаточно длинная строка которая обрывается\n"
        "на следующем слове и должна склеиться.\n\n"
        "```\n"
        "line one\n"
        "line two\n"
        "```\n"
    )
    assert "обрывается на следующем" in prose
    assert "line one\nline two" in prose


def test_long_section_repeats_its_title_on_every_piece():
    body = "Предложение про доступ. " * 90
    pieces = prepare_document_chunks("ops/доступ.md", "text", f"# Доступ\n\n{body}", )
    assert len(pieces) > 1
    assert all("раздел: Доступ" in piece.text for piece in pieces)
    assert all(piece.meta and piece.meta.get("section") == "Доступ" for piece in pieces)


def test_survey_lists_files_and_sections_without_a_comment():
    class Doc:
        original_filename = "ops/vlan.md"
        index_status = "pending"
        chunk_count = 0
        outline_json = '[{"section":"VLAN","chunks":1}]'
        comment = "секретный комментарий"

    text, sources = tool_survey_wiki([Doc()], query="vlan")
    assert "ops/vlan.md" in text
    assert "VLAN" in text
    assert "ещё не в индексе" in text
    assert "секретный" not in text
    assert sources[0].kind == "wiki_catalog"

    empty, _ = tool_survey_wiki([], query="документы")
    assert "Библиотека пуста" in empty
