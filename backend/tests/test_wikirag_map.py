from app.wikirag_map import build_wiki_map, safe_rel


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
