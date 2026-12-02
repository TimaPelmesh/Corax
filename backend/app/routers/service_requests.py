from io import BytesIO
import hashlib
import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request, UploadFile, File
from fastapi.responses import StreamingResponse
from sqlalchemy import delete, func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import load_only

from fpdf import FPDF

from app.auth import get_current_user, get_current_editor_or_superuser
from app.bitrix_bot_notify import clear_close_notice, deliver_close_notice, plan_close_notice
from app.database import get_db
from app.models import (
    Computer,
    ServiceRequest,
    ServiceRequestTemplate,
    User,
    service_request_assignees,
    service_request_template_assignees,
)
from app.rate_limit import limiter
from app.schemas import (
    ServiceRequestAiInsight,
    ServiceRequestAiInsightsRequest,
    ServiceRequestAiSuggestOut,
    ServiceRequestCreate,
    ServiceRequestListResponse,
    ServiceRequestOut,
    ServiceRequestPatch,
    ServiceRequestTemplateCreate,
    ServiceRequestTemplateListResponse,
    ServiceRequestTemplateOut,
    ServiceRequestTemplatePatch,
)
from app.wikirag_lm import (
    ensure_model_num_ctx,
    is_bad_lm_answer,
    lm_studio_chat,
    normalize_lm_base_url,
    _sanitize_model_output,
)
from app.service_request_tickets import (
    clear_closed_at_if_open,
    ensure_ticket_no,
    is_service_request_closed,
    stamp_closed_at_if_needed,
)
from app.search_index import delete_search_document, index_service_request

router = APIRouter(prefix="/service-requests", tags=["service-requests"])

_AI_CACHE_SECONDS = 600.0
_AI_CACHE: dict[str, tuple[float, ServiceRequestAiInsight]] = {}
_AI_SUMMARY_KEYS = (
    "period",
    "total",
    "done",
    "cancelled",
    "active",
    "overdue",
    "overdue_rate",
    "completion_rate",
    "sla_hit_rate",
    "avg_close_hours",
    "median_close_hours",
    "high_share",
    "per_day",
    "top_category",
    "top_assignee",
    "trend",
)


def _compact_ticket_summary(raw: dict[str, Any] | None) -> dict[str, Any]:
    src = raw or {}
    out: dict[str, Any] = {key: src[key] for key in _AI_SUMMARY_KEYS if key in src}
    trend = out.get("trend")
    if isinstance(trend, list):
        out["trend"] = trend[-14:]
    return out

_GLPI_HEADERS = [
    "ID",
    "Заголовок",
    "Местоположение",
    "Статус",
    "Последнее изменение",
    "Инициатор запроса - Инициатор запроса",
    "Дата открытия",
    "Приоритет",
    "Категория",
]

_GLPI_DT_FMT = "%d-%m-%Y %H:%M"


# List rows never need the GLPI blob. Brief rows (bell, search) also skip
# the description text: the table and the dialog still load it.
_LIST_COLUMNS = (
    ServiceRequest.id,
    ServiceRequest.ticket_no,
    ServiceRequest.glpi_id,
    ServiceRequest.title,
    ServiceRequest.description,
    ServiceRequest.status,
    ServiceRequest.priority,
    ServiceRequest.glpi_status,
    ServiceRequest.glpi_priority,
    ServiceRequest.glpi_updated_at,
    ServiceRequest.external_source,
    ServiceRequest.external_id,
    ServiceRequest.external_url,
    ServiceRequest.requester_name,
    ServiceRequest.category,
    ServiceRequest.location,
    ServiceRequest.ai_title_suggestion,
    ServiceRequest.ai_enriched_at,
    ServiceRequest.created_by_id,
    ServiceRequest.computer_id,
    ServiceRequest.opened_at,
    ServiceRequest.planned_close_at,
    ServiceRequest.closed_at,
    ServiceRequest.created_at,
    ServiceRequest.updated_at,
)


def _row_to_out(
    row: ServiceRequest,
    *,
    users: dict[int, User],
    computers: dict[int, Computer],
    assignees: dict[int, list[tuple[int, str]]],
    include_description: bool = True,
) -> ServiceRequestOut:
    created_by = users.get(row.created_by_id)
    computer = computers.get(row.computer_id) if row.computer_id else None
    assignee_rows = assignees.get(row.id, [])
    created_at = row.created_at or row.updated_at or datetime.now(timezone.utc)
    return ServiceRequestOut(
        id=row.id,
        ticket_no=row.ticket_no,
        glpi_id=row.glpi_id,
        title=(row.title or "").strip() or "—",
        description=row.description if include_description else None,
        status=row.status or "open",
        priority=row.priority or "normal",
        glpi_status=row.glpi_status,
        glpi_priority=row.glpi_priority,
        glpi_updated_at=row.glpi_updated_at,
        external_source=getattr(row, "external_source", None),
        external_id=getattr(row, "external_id", None),
        external_url=getattr(row, "external_url", None),
        requester_name=row.requester_name,
        category=row.category,
        location=row.location,
        ai_title_suggestion=getattr(row, "ai_title_suggestion", None),
        ai_enriched_at=getattr(row, "ai_enriched_at", None),
        created_by_id=int(row.created_by_id or 0),
        created_by_username=(created_by.username if created_by and created_by.username else "unknown"),
        assignee_ids=[int(x[0]) for x in assignee_rows],
        assignee_usernames=[str(x[1]) for x in assignee_rows],
        computer_id=row.computer_id,
        computer_hostname=(computer.hostname if computer else None),
        created_at=created_at,
        updated_at=row.updated_at or created_at,
        opened_at=row.opened_at,
        planned_close_at=row.planned_close_at,
        closed_at=row.closed_at,
    )


async def _to_out_many(
    db: AsyncSession, rows: list[ServiceRequest], *, include_description: bool = True
) -> list[ServiceRequestOut]:
    if not rows:
        return []
    user_ids = {row.created_by_id for row in rows}
    computer_ids = {row.computer_id for row in rows if row.computer_id}
    request_ids = [row.id for row in rows]

    users: dict[int, User] = {}
    if user_ids:
        ur = await db.execute(
            select(User)
            .options(load_only(User.id, User.username))
            .where(User.id.in_(user_ids))
        )
        users = {u.id: u for u in ur.scalars().all()}

    computers: dict[int, Computer] = {}
    if computer_ids:
        cr = await db.execute(
            select(Computer)
            .options(load_only(Computer.id, Computer.hostname))
            .where(Computer.id.in_(computer_ids))
        )
        computers = {c.id: c for c in cr.scalars().all()}

    assignees: dict[int, list[tuple[int, str]]] = {rid: [] for rid in request_ids}
    ar = await db.execute(
        select(service_request_assignees.c.request_id, User.id, User.username)
        .join(User, User.id == service_request_assignees.c.user_id)
        .where(service_request_assignees.c.request_id.in_(request_ids))
        .order_by(User.username.asc())
    )
    for request_id, uid, username in ar.all():
        assignees.setdefault(int(request_id), []).append((int(uid), str(username)))

    return [
        _row_to_out(
            row,
            users=users,
            computers=computers,
            assignees=assignees,
            include_description=include_description,
        )
        for row in rows
    ]


async def _to_out(db: AsyncSession, row: ServiceRequest) -> ServiceRequestOut:
    return (await _to_out_many(db, [row]))[0]


async def _template_to_out(db: AsyncSession, row: ServiceRequestTemplate) -> ServiceRequestTemplateOut:
    created_by = await db.get(User, row.created_by_id)
    ar = await db.execute(
        select(User.id, User.username)
        .join(service_request_template_assignees, service_request_template_assignees.c.user_id == User.id)
        .where(service_request_template_assignees.c.template_id == row.id)
        .order_by(User.username.asc())
    )
    assignee_rows = ar.all()
    return ServiceRequestTemplateOut(
        id=row.id,
        title=row.title,
        description=row.description,
        status=row.status,
        priority=row.priority,
        requester_name=row.requester_name,
        category=row.category,
        computer_id=row.computer_id,
        assignee_ids=[int(x[0]) for x in assignee_rows],
        assignee_usernames=[str(x[1]) for x in assignee_rows],
        opened_at=row.opened_at,
        planned_close_at=row.planned_close_at,
        closed_at=row.closed_at,
        created_by_id=row.created_by_id,
        created_by_username=(created_by.username if created_by else "unknown"),
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


@router.get("", response_model=ServiceRequestListResponse)
async def list_service_requests(
    current: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    status: str | None = Query(None),
    skip: int = Query(0, ge=0, le=1_000_000),
    limit: int = Query(200, ge=1, le=10000),
    q: str | None = Query(None, max_length=200),
    assigned: str | None = Query(None, max_length=16),
    brief: bool = Query(False),
    counts: bool = Query(False),
):
    columns = _LIST_COLUMNS if not brief else tuple(c for c in _LIST_COLUMNS if c is not ServiceRequest.description)
    stmt = select(ServiceRequest).options(load_only(*columns))
    if assigned == "me":
        stmt = stmt.order_by(ServiceRequest.updated_at.desc())
    else:
        stmt = stmt.order_by(ServiceRequest.id.desc())
    if status:
        stmt = stmt.where(ServiceRequest.status == status)
    elif assigned == "me":
        stmt = stmt.where(ServiceRequest.status.in_(("open", "in_progress")))
    needle = (q or "").strip()
    if needle:
        like = f"%{needle}%"
        host_match = (
            select(Computer.id)
            .where(Computer.id == ServiceRequest.computer_id, Computer.hostname.ilike(like))
            .exists()
        )
        parts = [
            ServiceRequest.title.ilike(like),
            ServiceRequest.requester_name.ilike(like),
            ServiceRequest.location.ilike(like),
            ServiceRequest.category.ilike(like),
            host_match,
        ]
        if needle.isdigit() and len(needle) <= 9:
            parts.append(ServiceRequest.ticket_no == int(needle))
        stmt = stmt.where(or_(*parts))
    if assigned == "me":
        owner_ids = [current.id]
        if current.linked_directory_user_id:
            owner_ids.append(int(current.linked_directory_user_id))
        stmt = stmt.where(
            ServiceRequest.id.in_(
                select(service_request_assignees.c.request_id).where(
                    service_request_assignees.c.user_id.in_(owner_ids)
                )
            )
        )
    stmt = stmt.offset(skip).limit(limit)
    r = await db.execute(stmt)
    rows = list(r.scalars().all())
    out = await _to_out_many(db, rows, include_description=not brief)
    # Bell and search only need the page they asked for. The list screen asks
    # for counts so pagination is the real total, still without the body text.
    if brief and not counts:
        return ServiceRequestListResponse(items=out, total=len(out))
    total_stmt = select(func.count()).select_from(ServiceRequest)
    if status:
        total_stmt = total_stmt.where(ServiceRequest.status == status)
    total = int(await db.scalar(total_stmt) or 0)
    active = int(
        await db.scalar(
            select(func.count())
            .select_from(ServiceRequest)
            .where(ServiceRequest.status.in_(("open", "in_progress")))
        )
        or 0
    )
    all_total = total
    if status:
        all_total = int(await db.scalar(select(func.count()).select_from(ServiceRequest)) or 0)
    return ServiceRequestListResponse(items=out, total=total, active=active, all_total=all_total)


@router.post("", response_model=ServiceRequestOut)
async def create_service_request(
    body: ServiceRequestCreate,
    current: User = Depends(get_current_editor_or_superuser),
    db: AsyncSession = Depends(get_db),
):
    row = ServiceRequest(
        title=body.title.strip(),
        description=body.description,
        status=body.status,
        priority=body.priority,
        requester_name=(body.requester_name.strip() if body.requester_name else None),
        category=(body.category.strip() if body.category else None),
        location=(body.location.strip() if body.location else None),
        created_by_id=current.id,
        computer_id=body.computer_id,
        opened_at=body.opened_at,
        planned_close_at=body.planned_close_at,
        closed_at=body.closed_at,
    )
    db.add(row)
    await db.flush()
    clear_closed_at_if_open(row)
    stamp_closed_at_if_needed(row, was_closed=False)
    await ensure_ticket_no(db, row)
    for uid in body.assignee_ids:
        await db.execute(service_request_assignees.insert().values(request_id=row.id, user_id=uid))
    await index_service_request(db, row)
    await db.commit()
    await db.refresh(row)
    return await _to_out(db, row)


@router.post("/ai-insights", response_model=ServiceRequestAiInsight)
@limiter.limit("10/hour")
async def service_request_ai_insights(
    request: Request,
    body: ServiceRequestAiInsightsRequest = Body(...),
    _: User = Depends(get_current_editor_or_superuser),
):
    context = _compact_ticket_summary(body.summary)
    context_json = json.dumps(context, ensure_ascii=False, separators=(",", ":"), default=str)
    cache_key = hashlib.sha256(
        f"{body.base_url}|{body.model}|{body.response_mode}|{context_json}".encode("utf-8")
    ).hexdigest()
    now_mono = time.monotonic()
    cached = _AI_CACHE.get(cache_key)
    if not body.force and cached and cached[0] > now_mono:
        return cached[1].model_copy(update={"cached": True})

    system = (
        "Ты локальный аналитик заявок CORAX. Тебе передана только агрегированная сводка "
        "за выбранный период. Не выдумывай заявки, людей, категории или цифры. "
        "Найди 3–6 практически полезных инсайтов: динамика потока, концентрация нагрузки, "
        "просрочка, SLA, приоритеты. Разделяй наблюдение и рекомендацию. "
        "Пиши по-русски, коротко, без JSON и без таблиц."
    )
    user = (
        "Прокомментируй статистику заявок. Сначала один вывод руководителю, затем "
        "маркированный список приоритетов на ближайшую неделю.\n\n"
        f"Сводка CORAX:\n{context_json}"
    )
    try:
        base_url = normalize_lm_base_url(body.base_url)
        await ensure_model_num_ctx(base_url=base_url, model=body.model)
        text, used_model = await lm_studio_chat(
            [{"role": "system", "content": system}, {"role": "user", "content": user}],
            base_url=base_url,
            model=body.model,
            mode="simple",
            response_mode=body.response_mode,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=503,
            detail=str(exc) or "Локальная модель недоступна. Проверьте настройки LLM.",
        ) from exc
    text = _sanitize_model_output(text) or (text or "").strip()
    if is_bad_lm_answer(text):
        raise HTTPException(
            status_code=502,
            detail="Локальная модель вернула неполный или некорректный анализ.",
        )

    result = ServiceRequestAiInsight(
        generated_at=datetime.now(timezone.utc),
        model=used_model,
        text=text.strip(),
        cached=False,
    )
    _AI_CACHE[cache_key] = (now_mono + _AI_CACHE_SECONDS, result)
    return result


@router.post("/delete-all")
async def delete_all_service_requests(
    current: User = Depends(get_current_editor_or_superuser),
    db: AsyncSession = Depends(get_db),
):
    if not current.is_superuser:
        raise HTTPException(status_code=403, detail="Только администратор может удалять все заявки")

    deleted = int(await db.scalar(select(func.count()).select_from(ServiceRequest)) or 0)
    if deleted == 0:
        return {"ok": True, "deleted": 0}

    await db.execute(delete(service_request_assignees))
    await db.execute(text("DELETE FROM search_documents WHERE entity_type = 'service_request'"))
    await db.execute(delete(ServiceRequest))
    await db.commit()
    return {"ok": True, "deleted": deleted}


@router.get("/import-status")
async def import_status(_: User = Depends(get_current_user)):
    from app.service_request_import import service_request_import_runner

    return service_request_import_runner.snapshot()


async def _start_import_job(
    *,
    file: UploadFile,
    kind: str,
    current: User,
):
    from app.service_request_import import service_request_import_runner

    filename = (file.filename or "").strip()
    expected_suffix = ".csv" if kind == "glpi_csv" else ".json"
    if not filename.lower().endswith(expected_suffix):
        raise HTTPException(status_code=400, detail=f"Ожидается файл {expected_suffix}.")
    raw = await file.read()
    try:
        return await service_request_import_runner.start(
            kind=kind,
            raw=raw,
            filename=filename,
            created_by_id=current.id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/import-glpi-csv", status_code=202)
async def import_glpi_csv(
    file: UploadFile = File(...),
    current: User = Depends(get_current_editor_or_superuser),
):
    return await _start_import_job(file=file, kind="glpi_csv", current=current)


@router.post("/import-json", status_code=202)
async def import_json(
    file: UploadFile = File(...),
    current: User = Depends(get_current_editor_or_superuser),
):
    return await _start_import_job(file=file, kind="corax_json", current=current)


@router.get("/export-glpi-csv")
async def export_glpi_csv(
    _: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    status: str | None = Query(None),
    limit: int = Query(2000, ge=1, le=20000),
):
    stmt = select(ServiceRequest).order_by(ServiceRequest.glpi_id.desc().nullslast(), ServiceRequest.id.desc()).limit(limit)
    if status:
        stmt = stmt.where(ServiceRequest.status == status)
    r = await db.execute(stmt)
    rows = r.scalars().all()

    def q(v: str) -> str:
        return '"' + v.replace('"', '""') + '"'

    # GLPI export ends lines with a trailing ';' (empty last column)
    out_lines = [";".join(q(h) for h in _GLPI_HEADERS) + ";"]
    for t in rows:
        glpi_id = str(t.glpi_id) if t.glpi_id is not None else str(t.id)
        last_change = (t.glpi_updated_at or t.updated_at)
        opened = t.opened_at
        out_lines.append(
            ";".join(
                [
                    q(glpi_id),
                    q(t.title or ""),
                    q(t.location or ""),
                    q(t.glpi_status or t.status or ""),
                    q(last_change.strftime(_GLPI_DT_FMT) if last_change else ""),
                    q(t.requester_name or ""),
                    q(opened.strftime(_GLPI_DT_FMT) if opened else ""),
                    q(t.glpi_priority or ""),
                    q(t.category or ""),
                ]
            )
            + ";"
        )

    data = BytesIO(("\r\n".join(out_lines) + "\r\n").encode("utf-8-sig"))
    return StreamingResponse(
        data,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": "attachment; filename=glpi.csv"},
    )


def _load_pdf_font(pdf: FPDF) -> bool:
    """Embed a Unicode face so Cyrillic is real text, not Latin-1 garbage."""
    candidates = [
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
        Path("C:/Windows/Fonts/arial.ttf"),
        Path("C:/Windows/Fonts/tahoma.ttf"),
        Path("C:/Windows/Fonts/calibri.ttf"),
    ]
    for path in candidates:
        if not path.is_file():
            continue
        try:
            pdf.add_font("UI", "", str(path))
            pdf.add_font("UI", "B", str(path))
            pdf.set_font("UI", style="B", size=14)
            return True
        except Exception:
            continue
    return False


@router.get("/export-pdf")
async def export_pdf(
    _: User = Depends(get_current_user),
    status: str | None = Query(None),
    limit: int = Query(400, ge=1, le=4000),
    db: AsyncSession = Depends(get_db),
):
    stmt = select(ServiceRequest)
    if status:
        stmt = stmt.where(ServiceRequest.status == status)
    last_change = func.coalesce(ServiceRequest.glpi_updated_at, ServiceRequest.updated_at)
    stmt = stmt.order_by(last_change.desc(), ServiceRequest.id.desc()).limit(limit)
    r = await db.execute(stmt)
    rows = r.scalars().all()

    def _dt(v: datetime | None) -> str:
        if not v:
            return ""
        try:
            return v.strftime(_GLPI_DT_FMT)
        except Exception:
            return ""

    pdf = FPDF(orientation="L", unit="mm", format="A4")
    pdf.set_auto_page_break(auto=True, margin=10)
    pdf.set_margins(8, 10, 8)
    pdf.add_page()

    font_loaded = _load_pdf_font(pdf)
    if not font_loaded:
        pdf.set_font("Helvetica", style="B", size=14)
    pdf.cell(0, 9, "Service requests report", ln=1)
    pdf.set_font("UI" if font_loaded else "Helvetica", size=10)
    pdf.cell(0, 6, f"Status filter: {status or 'all'}", ln=1)
    pdf.cell(0, 6, f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M')}", ln=1)
    pdf.ln(2)

    headers = ["ID", "Title", "Status", "Last change", "Requester", "Opened", "Priority", "Category"]
    # Keep the table inside the printable width (A4 landscape − margins).
    usable = float(getattr(pdf, "epw", 0) or (297.0 - 16.0))
    weights = [14, 88, 22, 28, 36, 24, 20, 49]
    weight_sum = float(sum(weights))
    col_w = [round(usable * (w / weight_sum), 2) for w in weights]
    drift = round(usable - sum(col_w), 2)
    if col_w:
        col_w[-1] = round(col_w[-1] + drift, 2)

    def _fit(text: str, width: float) -> str:
        raw = str(text or "").replace("\n", " ").strip()
        if not font_loaded:
            raw = raw.encode("ascii", "ignore").decode("ascii")
        if not raw:
            return ""
        pad = 1.4
        if pdf.get_string_width(raw) <= max(1.0, width - pad):
            return raw
        ell = "…" if font_loaded else "..."
        out = raw
        while out and pdf.get_string_width(out + ell) > max(1.0, width - pad):
            out = out[:-1]
        return (out + ell) if out else ell

    pdf.set_font("UI" if font_loaded else "Helvetica", style="B", size=9)
    for h, w in zip(headers, col_w):
        pdf.cell(w, 7, _fit(h, w), border=1)
    pdf.ln()

    pdf.set_font("UI" if font_loaded else "Helvetica", size=8)
    for t in rows:
        display_id = str(t.ticket_no) if t.ticket_no is not None else str(t.id)
        last_change_txt = _dt(t.glpi_updated_at or t.updated_at)
        opened_txt = _dt(t.opened_at)
        status_txt = (t.glpi_status or t.status or "")
        prio_txt = (t.glpi_priority or t.priority or "")
        title = (t.title or "").replace("\n", " ").strip()
        requester = (t.requester_name or "").replace("\n", " ").strip()
        category = (t.category or "").replace("\n", " ").strip()

        cells = [display_id, title, status_txt, last_change_txt, requester, opened_txt, prio_txt, category]
        for text, w in zip(cells, col_w):
            pdf.cell(w, 6, _fit(text, w), border=1)
        pdf.ln()

    out = pdf.output(dest="S")
    data = BytesIO(out if isinstance(out, (bytes, bytearray)) else out.encode("latin-1"))
    return StreamingResponse(
        data,
        media_type="application/pdf",
        headers={"Content-Disposition": "attachment; filename=service_requests_report.pdf"},
    )


@router.get("/templates", response_model=ServiceRequestTemplateListResponse)
async def list_templates(
    _: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    limit: int = Query(200, ge=1, le=1000),
):
    stmt = select(ServiceRequestTemplate).order_by(ServiceRequestTemplate.updated_at.desc(), ServiceRequestTemplate.id.desc()).limit(limit)
    r = await db.execute(stmt)
    rows = r.scalars().all()
    out = [await _template_to_out(db, x) for x in rows]
    total = int(await db.scalar(select(func.count()).select_from(ServiceRequestTemplate)) or 0)
    return ServiceRequestTemplateListResponse(items=out, total=total)


@router.post("/templates", response_model=ServiceRequestTemplateOut)
async def create_template(
    body: ServiceRequestTemplateCreate,
    current: User = Depends(get_current_editor_or_superuser),
    db: AsyncSession = Depends(get_db),
):
    row = ServiceRequestTemplate(
        title=body.title.strip(),
        description=body.description,
        status=body.status,
        priority=body.priority,
        requester_name=(body.requester_name.strip() if body.requester_name else None),
        category=(body.category.strip() if body.category else None),
        computer_id=body.computer_id,
        opened_at=body.opened_at,
        planned_close_at=body.planned_close_at,
        closed_at=body.closed_at,
        created_by_id=current.id,
    )
    db.add(row)
    await db.flush()
    for uid in body.assignee_ids:
        await db.execute(service_request_template_assignees.insert().values(template_id=row.id, user_id=uid))
    await db.commit()
    await db.refresh(row)
    return await _template_to_out(db, row)


@router.patch("/templates/{template_id}", response_model=ServiceRequestTemplateOut)
async def patch_template(
    template_id: int,
    body: ServiceRequestTemplatePatch,
    _: User = Depends(get_current_editor_or_superuser),
    db: AsyncSession = Depends(get_db),
):
    row = await db.get(ServiceRequestTemplate, template_id)
    if not row:
        raise HTTPException(status_code=404, detail="Шаблон не найден")
    patch = body.model_dump(exclude_unset=True)
    for k in [
        "title",
        "description",
        "status",
        "priority",
        "requester_name",
        "category",
        "computer_id",
        "opened_at",
        "planned_close_at",
        "closed_at",
    ]:
        if k in patch:
            setattr(row, k, patch[k])
    if "assignee_ids" in patch:
        await db.execute(
            delete(service_request_template_assignees).where(
                service_request_template_assignees.c.template_id == template_id
            )
        )
        for uid in patch["assignee_ids"] or []:
            await db.execute(service_request_template_assignees.insert().values(template_id=template_id, user_id=uid))
    await db.commit()
    await db.refresh(row)
    return await _template_to_out(db, row)


@router.post("/templates/{template_id}/delete")
async def delete_template(
    template_id: int,
    _: User = Depends(get_current_editor_or_superuser),
    db: AsyncSession = Depends(get_db),
):
    row = await db.get(ServiceRequestTemplate, template_id)
    if row:
        await db.delete(row)
        await db.commit()
    return {"ok": True}


# Parameterized ticket routes MUST stay after static paths (/templates, /export-*,
# /import-*), otherwise FastAPI binds e.g. "templates" to request_id and returns
# 422 "path.request_id: Input should be a valid integer".
@router.get("/{request_id}", response_model=ServiceRequestOut)
async def get_service_request(
    request_id: int,
    _: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    row = await db.get(ServiceRequest, request_id)
    if not row:
        raise HTTPException(status_code=404, detail="Заявка не найдена")
    return await _to_out(db, row)


@router.patch("/{request_id}", response_model=ServiceRequestOut)
async def patch_service_request(
    request_id: int,
    body: ServiceRequestPatch,
    _: User = Depends(get_current_editor_or_superuser),
    db: AsyncSession = Depends(get_db),
):
    row = await db.get(ServiceRequest, request_id)
    if not row:
        raise HTTPException(status_code=404, detail="Заявка не найдена")
    was_closed = is_service_request_closed(row)
    patch = body.model_dump(exclude_unset=True)
    for k in [
        "title",
        "description",
        "status",
        "priority",
        "requester_name",
        "category",
        "location",
        "computer_id",
        "opened_at",
        "planned_close_at",
        "closed_at",
    ]:
        if k in patch:
            setattr(row, k, patch[k])
    if "assignee_ids" in patch:
        await db.execute(delete(service_request_assignees).where(service_request_assignees.c.request_id == request_id))
        for uid in patch["assignee_ids"] or []:
            await db.execute(service_request_assignees.insert().values(request_id=request_id, user_id=uid))
    clear_closed_at_if_open(row)
    stamp_closed_at_if_needed(row, was_closed=was_closed)
    await ensure_ticket_no(db, row)
    if was_closed and not is_service_request_closed(row):
        clear_close_notice(row)
    notice = None
    if not was_closed and is_service_request_closed(row):
        notice = await plan_close_notice(db, row)
    await index_service_request(db, row)
    await db.commit()
    await db.refresh(row)
    body = await _to_out(db, row)
    # Bitrix waits up to 20s. The ticket row is already committed, so the
    # panel connection goes back to the pool before that call.
    await db.close()
    if notice is not None:
        await deliver_close_notice(notice)
    return body


@router.post("/{request_id}/ai-suggest", response_model=ServiceRequestAiSuggestOut)
async def ai_suggest_service_request(
    request_id: int,
    persist: bool = Query(default=True),
    _: User = Depends(get_current_editor_or_superuser),
    db: AsyncSession = Depends(get_db),
):
    """Classify category + suggest a cleaner title. Does not overwrite title.

    persist=false is used by the ticket form: show recommendations first,
    apply them only when the operator accepts the suggestion.
    """
    from app.routers.ticket_handler import _get_or_create_config
    from app.ticket_handler_runtime import enrich_service_request

    row = await db.get(ServiceRequest, request_id)
    if not row:
        raise HTTPException(status_code=404, detail="Заявка не найдена")
    cfg = await _get_or_create_config(db)
    result = await enrich_service_request(db, cfg=cfg, request_id=request_id, persist=persist)
    return ServiceRequestAiSuggestOut(
        ok=result.ok,
        category=result.category,
        title_suggestion=result.title_suggestion,
        model=result.model,
        error_detail=result.error_detail,
    )


@router.post("/{request_id}/delete")
async def delete_service_request(
    request_id: int,
    _: User = Depends(get_current_editor_or_superuser),
    db: AsyncSession = Depends(get_db),
):
    row = await db.get(ServiceRequest, request_id)
    if row:
        await delete_search_document(db, "service_request", row.id)
        await db.delete(row)
        await db.commit()
    return {"ok": True}
