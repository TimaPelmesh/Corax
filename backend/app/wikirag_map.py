"""Agent-facing outline of the WikiRAG library.

Folders, document names, and links between documents.
No file bytes, embeddings, comments, or disk paths leave this module.
"""

from __future__ import annotations

import re

MAX_NODES = 500
MAX_DEPTH = 8
MAX_LABEL = 120
MAX_LINKS_PER_DOC = 40
_STATUSES = frozenset({"pending", "ready", "error", "indexing"})
_WIKILINK_RE = re.compile(r"\[\[([^\]|#\n]{1,180})(?:#[^\]|\n]{0,80})?(?:\|[^\]]{0,120})?\]\]")
_MDLINK_RE = re.compile(r"\[[^\]\n]{0,200}\]\(([^)\s]{1,240})\)")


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


def _sections(raw: object) -> list[str]:
    if not isinstance(raw, list):
        return []
    titles: list[str] = []
    for item in raw:
        text = re.sub(r"\s+", " ", str(item or "")).strip()
        if not text:
            continue
        titles.append(text[:80])
        if len(titles) >= 6:
            break
    return titles


def _status(raw: str | None) -> str:
    value = (raw or "pending").strip().lower()
    return value if value in _STATUSES else "pending"


def _label(path: str) -> str:
    return path.rsplit("/", 1)[-1][:MAX_LABEL]


def link_targets(text: str) -> list[str]:
    """Wiki and markdown link targets only. The surrounding text is discarded."""
    found: list[str] = []
    for raw in _WIKILINK_RE.findall(text or ""):
        piece = raw.strip()
        if piece:
            found.append(piece[:180])
    for raw in _MDLINK_RE.findall(text or ""):
        piece = raw.strip().strip("<>")
        lower = piece.lower()
        if not piece or lower.startswith(("http://", "https://", "mailto:", "data:")):
            continue
        found.append(piece[:180])
        if len(found) >= MAX_LINKS_PER_DOC:
            break
    return found[:MAX_LINKS_PER_DOC]


def _link_candidates(source_path: str, raw: str) -> list[str]:
    cleaned = raw.replace("\\", "/").split("#", 1)[0].split("?", 1)[0].strip().strip("/")
    if cleaned.startswith("./"):
        cleaned = cleaned[2:]
    if not cleaned or cleaned.startswith("../"):
        return []
    names = [cleaned]
    leaf = cleaned.rsplit("/", 1)[-1]
    if "." not in leaf:
        names.append(f"{cleaned}.md")
    source_dir = source_path.rsplit("/", 1)[0] if "/" in source_path else ""
    if source_dir:
        names.extend(f"{source_dir}/{name}" for name in list(names))
    unique: list[str] = []
    seen: set[str] = set()
    for name in names:
        key = name.lower()
        if key in seen:
            continue
        seen.add(key)
        unique.append(name)
    return unique


def resolve_document_links(
    documents: list[tuple[int, str]],
    mentions: dict[int, list[str]] | None,
) -> list[dict[str, str]]:
    """Turn link targets into document-to-document edges. Unresolved names are dropped."""
    by_path: dict[str, int] = {}
    by_stem: dict[str, list[tuple[int, str]]] = {}
    path_of: dict[int, str] = {}
    for doc_id, path in documents:
        path_of[doc_id] = path
        by_path[path.lower()] = doc_id
        leaf = path.rsplit("/", 1)[-1]
        stem = leaf.rsplit(".", 1)[0] if "." in leaf else leaf
        by_stem.setdefault(stem.lower(), []).append((doc_id, path))
        by_stem.setdefault(leaf.lower(), []).append((doc_id, path))

    edges: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for source_id, targets in (mentions or {}).items():
        source_path = path_of.get(int(source_id))
        if not source_path:
            continue
        for raw in targets[:MAX_LINKS_PER_DOC]:
            hit: int | None = None
            for candidate in _link_candidates(source_path, raw):
                found = by_path.get(candidate.lower())
                if found:
                    hit = found
                    break
            if hit is None:
                leaf = raw.replace("\\", "/").rsplit("/", 1)[-1].split("#", 1)[0].strip()
                stem = leaf.rsplit(".", 1)[0].lower() if leaf else ""
                options = by_stem.get(stem) or []
                source_dir = source_path.rsplit("/", 1)[0].lower() if "/" in source_path else ""
                same_dir = [item for item in options if (item[1].rsplit("/", 1)[0].lower() if "/" in item[1] else "") == source_dir]
                if len(same_dir) == 1:
                    hit = same_dir[0][0]
                elif len(options) == 1:
                    hit = options[0][0]
            if not hit or hit == source_id:
                continue
            pair = (f"d:{source_id}", f"d:{hit}")
            if pair in seen:
                continue
            seen.add(pair)
            edges.append({"source": pair[0], "target": pair[1]})
    return edges


def build_wiki_map(
    documents: list[dict],
    folders: list[str] | None = None,
    mentions: dict[int, list[str]] | None = None,
) -> dict:
    """Flat parent/child list. `root` is the library the agent searches."""
    folder_paths: set[str] = set()
    docs: list[tuple[int, str, str, int, list[str]]] = []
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
        docs.append((doc_id, rel, _status(item.get("index_status")), chunk_count, _sections(item.get("sections"))))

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
    for _doc_id, rel, status, _chunks, _sections_row in docs:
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
            "sections": [],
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
                "sections": [],
                "docs": stats[0],
                "ready": stats[1],
                "pending": stats[2],
                "error": stats[3],
            }
        )
    seen_ids: set[int] = set()
    for doc_id, rel, status, chunk_count, sections in sorted(docs, key=lambda row: (row[1].lower(), row[0])):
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
                "sections": sections,
                "docs": 0,
                "ready": 1 if status == "ready" else 0,
                "pending": 0 if status in {"ready", "error"} else 1,
                "error": 1 if status == "error" else 0,
            }
        )
    linked_docs = [(doc_id, rel) for doc_id, rel, _status, _chunks, _sections_row in docs if doc_id in seen_ids]
    return {
        "truncated": truncated,
        "nodes": nodes,
        "links": resolve_document_links(linked_docs, mentions),
    }
