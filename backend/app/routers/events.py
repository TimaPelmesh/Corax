from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import get_current_user
from app.database import get_db
from app.models import FleetEvent, User

router = APIRouter(prefix="/events", tags=["events"])


class FleetEventOut(BaseModel):
    id: int
    created_at: str
    kind: str
    subject: str
    summary: str


@router.get("", response_model=list[FleetEventOut])
async def list_fleet_events(
    kind: str | None = Query(default=None),
    limit: int = Query(default=80, ge=1, le=200),
    _: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    wanted = (kind or "").strip().lower()
    stmt = select(FleetEvent).order_by(FleetEvent.id.desc()).limit(limit)
    if wanted in {"software", "hardware", "printer"}:
        stmt = stmt.where(FleetEvent.kind == wanted)
    rows = (await db.execute(stmt)).scalars().all()
    out: list[FleetEventOut] = []
    for row in rows:
        created = row.created_at.isoformat() if row.created_at is not None else ""
        out.append(
            FleetEventOut(
                id=row.id,
                created_at=created,
                kind=row.kind,
                subject=row.subject,
                summary=row.summary,
            )
        )
    return out
