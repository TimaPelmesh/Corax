from app.wikirag_map import build_wiki_map, link_targets, safe_rel


def test_safe_rel_rejects_traversal():
    assert safe_rel("../secret") is None
    assert safe_rel("a/../../b") is None
    assert safe_rel(".hidden/note.md") is None
    assert safe_rel("contour/network.md") == "contour/network.md"


def test_map_is_outline_without_file_bodies():
    payload = build_wiki_map(
        [
            {
                "id": 4,
                "original_filename": "contour/network.md",
                "index_status": "ready",
                "chunk_count": 3,
                "comment": "do not leak",
                "stored_filename": "deadbeef_network.md",
            }
        ],
        ["contour/empty"],
    )
    assert payload["truncated"] is False
    blob = str(payload)
    assert "do not leak" not in blob
    assert "deadbeef" not in blob
    by_id = {node["id"]: node for node in payload["nodes"]}
    assert by_id["f:contour"]["docs"] == 1
    assert by_id["f:contour"]["ready"] == 1
    assert by_id["f:contour/empty"]["parent"] == "f:contour"
    assert by_id["d:4"]["path"] == "contour/network.md"
    assert by_id["d:4"]["chunk_count"] == 3
    assert by_id["root"]["docs"] == 1
    assert payload["links"] == []
    assert by_id["d:4"]["sections"] == []


def test_map_keeps_short_section_titles_and_drops_the_comment():
    payload = build_wiki_map(
        [
            {
                "id": 1,
                "original_filename": "ops/vlan.md",
                "index_status": "ready",
                "chunk_count": 2,
                "sections": ["VLAN", "x" * 200],
                "comment": "нельзя показывать",
            }
        ]
    )
    node = next(item for item in payload["nodes"] if item["id"] == "d:1")
    assert node["sections"][0] == "VLAN"
    assert len(node["sections"][1]) == 80
    assert "нельзя показывать" not in str(payload)


def test_document_links_resolve_without_keeping_the_text():
    secret = "пароль в теле файла не должен уехать на карту"
    targets = link_targets(f"Смотри [[network]] и [схема](./empty/plan.md).\n{secret}\n[внешняя](https://example.com)")
    assert targets == ["network", "./empty/plan.md"]
    payload = build_wiki_map(
        [
            {"id": 4, "original_filename": "contour/network.md", "index_status": "ready", "chunk_count": 1},
            {"id": 5, "original_filename": "contour/index.md", "index_status": "ready", "chunk_count": 1},
            {"id": 6, "original_filename": "contour/empty/plan.md", "index_status": "pending", "chunk_count": 0},
        ],
        mentions={5: targets},
    )
    assert secret not in str(payload)
    assert {(row["source"], row["target"]) for row in payload["links"]} == {("d:5", "d:4"), ("d:5", "d:6")}
