"""Agent-facing outline of the WikiRAG library.

Folders and document names only. No file bytes, embeddings, comments, or disk paths.
"""

from __future__ import annotations

MAX_NODES = 500
MAX_DEPTH = 8
MAX_LABEL = 120
_STATUSES = frozenset({"pending", "ready", "error", "indexing"})


def _clean_piece(piece: str) -> str | None:
    text = piece.strip()
    if not text or text in {".", ".."} or text.startswith("."):
        return None
    if any(ord(ch) < 32 or ch in '/\\:*?"<>|' for ch in text):
        return None
    return text[:MAX_LABEL]


def safe_rel(raw: str) -> str | None:
    cleaned = (raw or "").replace("\\", "/").strip().strip("/")
    if not cleaned:
        return None
    parts: list[str] = []
    for piece in cleaned.split("/"):
        safe = _clean_piece(piece)
        if safe is None:
            return None
        parts.append(safe)
        if len(parts) > MAX_DEPTH:
            return None
    return "/".join(parts)


def _status(raw: str | None) -> str:
    value = (raw or "pending").strip().lower()
    return value if value in _STATUSES else "pending"


def _label(path: str) -> str:
    return path.rsplit("/", 1)[-1][:MAX_LABEL]


def build_wiki_map(
    documents: list[dict],
    folders: list[str] | None = None,
) -> dict:
    """Flat parent/child list. `root` is the library the agent searches."""
    folder_paths: set[str] = set()
    docs: list[tuple[int, str, str, int]] = []
    for item in documents:
        rel = safe_rel(str(item.get("original_filename") or ""))
        if rel is None:
            continue
        try:
            doc_id = int(item["id"])
        except (KeyError, TypeError, ValueError):
            continue
        if doc_id < 1:
            continue
        parent = rel.rsplit("/", 1)[0] if "/" in rel else ""
        cursor = parent
        while cursor:
            folder_paths.add(cursor)
            cursor = cursor.rsplit("/", 1)[0] if "/" in cursor else ""
        chunks = item.get("chunk_count") or 0
        try:
            chunk_count = max(0, int(chunks))
        except (TypeError, ValueError):
            chunk_count = 0
        docs.append((doc_id, rel, _status(item.get("index_status")), chunk_count))

    for raw in folders or []:
        rel = safe_rel(str(raw))
        if rel is None:
            continue
        cursor = rel
        while cursor:
            folder_paths.add(cursor)
            cursor = cursor.rsplit("/", 1)[0] if "/" in cursor else ""

    counts: dict[str, list[int]] = {path: [0, 0, 0, 0] for path in folder_paths}
    # docs, ready, pending, error — including nested files
    for _doc_id, rel, status, _chunks in docs:
        parent = rel.rsplit("/", 1)[0] if "/" in rel else ""
        cursor = parent
        while cursor:
            bucket = counts.setdefault(cursor, [0, 0, 0, 0])
            bucket[0] += 1
            if status == "ready":
                bucket[1] += 1
            elif status == "error":
                bucket[3] += 1
            else:
                bucket[2] += 1
            cursor = cursor.rsplit("/", 1)[0] if "/" in cursor else ""

    nodes: list[dict] = [
        {
            "id": "root",
            "parent": None,
            "kind": "root",
            "label": "library",
            "path": "",
            "document_id": None,
            "index_status": None,
            "chunk_count": 0,
            "docs": len(docs),
            "ready": sum(1 for row in docs if row[2] == "ready"),
            "pending": sum(1 for row in docs if row[2] not in {"ready", "error"}),
            "error": sum(1 for row in docs if row[2] == "error"),
        }
    ]
    truncated = False
    for path in sorted(folder_paths):
        if len(nodes) >= MAX_NODES:
            truncated = True
            break
        parent_path = path.rsplit("/", 1)[0] if "/" in path else ""
        stats = counts.get(path, [0, 0, 0, 0])
        nodes.append(
            {
                "id": f"f:{path}",
                "parent": f"f:{parent_path}" if parent_path else "root",
                "kind": "folder",
                "label": _label(path),
                "path": path,
                "document_id": None,
                "index_status": None,
                "chunk_count": 0,
                "docs": stats[0],
                "ready": stats[1],
                "pending": stats[2],
                "error": stats[3],
            }
        )
    seen_ids: set[int] = set()
    for doc_id, rel, status, chunk_count in sorted(docs, key=lambda row: (row[1].lower(), row[0])):
        if doc_id in seen_ids:
            continue
        if len(nodes) >= MAX_NODES:
            truncated = True
            break
        seen_ids.add(doc_id)
        parent_path = rel.rsplit("/", 1)[0] if "/" in rel else ""
        nodes.append(
            {
                "id": f"d:{doc_id}",
                "parent": f"f:{parent_path}" if parent_path else "root",
                "kind": "document",
                "label": _label(rel),
                "path": rel,
                "document_id": doc_id,
                "index_status": status,
                "chunk_count": chunk_count,
                "docs": 0,
                "ready": 1 if status == "ready" else 0,
                "pending": 0 if status in {"ready", "error"} else 1,
                "error": 1 if status == "error" else 0,
            }
        )
    return {"truncated": truncated, "nodes": nodes}
