"""Ensure static ticket paths are registered before /{request_id}."""

from app.routers import service_requests


def _get_paths() -> list[str]:
    paths: list[str] = []
    for route in service_requests.router.routes:
        methods = getattr(route, "methods", None) or set()
        path = getattr(route, "path", "") or ""
        if "GET" in methods:
            paths.append(path)
    return paths


def _ends_with(path: str, suffix: str) -> bool:
    return path == suffix or path.endswith(suffix)


def test_request_id_route_comes_after_static_gets():
    paths = _get_paths()
    param = next((p for p in paths if _ends_with(p, "/{request_id}")), None)
    assert param is not None, paths
    request_id_at = paths.index(param)

    static = [
        "/import-status",
        "/export-glpi-csv",
        "/export-pdf",
        "/templates",
    ]
    for item in static:
        match = next((p for p in paths if _ends_with(p, item)), None)
        assert match is not None, f"{item} missing in {paths}"
        assert paths.index(match) < request_id_at, f"{match} must be registered before {param}"
