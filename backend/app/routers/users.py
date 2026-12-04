import secrets

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import load_only

from app.auth import (
    get_current_superuser,
    get_current_user,
    hash_password,
    invalidate_panel_gate_flags,
    verify_password,
)
from app.password_change import is_forbidden_new_password
from app.database import get_db
from app.ldap_config import get_effective_ldap_config
from app.models import Computer, Monitor, User, service_request_assignees, service_request_template_assignees
from app.remote_assist_policy import policy_public, set_policy
from app.schemas import UserCreate, UserDirectoryItem, UserOut, UserProfilePatch, UserServiceAccountPatch

router = APIRouter(prefix="/users", tags=["users"])

PANEL_ROLES = frozenset({"observer", "editor"})
LLM_OPERATOR_ROLE = "llm-operator"


def _normalized_role(user: User) -> str:
    role = (getattr(user, "role", "") or "").strip().lower()
    if role in PANEL_ROLES or role in {"directory", LLM_OPERATOR_ROLE}:
        return role
    return "observer"


def _is_directory_user(user: User) -> bool:
    return bool(user.is_ldap) or _normalized_role(user) == "directory"


def _to_user_out(user: User, linked: User | None = None) -> UserOut:
    policy = policy_public(user)
    return UserOut(
        id=user.id,
        username=user.username,
        email=user.email,
        full_name=user.full_name,
        avatar_data=user.avatar_data,
        is_active=user.is_active,
        is_superuser=user.is_superuser,
        is_ldap=bool(user.is_ldap),
        role=_normalized_role(user),
        created_at=user.created_at,
        linked_directory_user_id=user.linked_directory_user_id,
        linked_directory_username=(linked.username if linked else None),
        linked_directory_full_name=(linked.full_name if linked else None),
        must_change_password=bool(getattr(user, "must_change_password", False)),
        remote_assist_mode=policy["remote_assist_mode"],
        remote_assist_tag_ids=policy["remote_assist_tag_ids"],
        remote_assist_computer_ids=policy["remote_assist_computer_ids"],
    )


async def _linked_map(db: AsyncSession, users: list[User]) -> dict[int, User]:
    ids = {u.linked_directory_user_id for u in users if u.linked_directory_user_id}
    if not ids:
        return {}
    r = await db.execute(
        select(User)
        .options(load_only(User.id, User.username, User.full_name))
        .where(User.id.in_(ids))
    )
    return {row.id: row for row in r.scalars().all()}


async def _users_out(db: AsyncSession, users: list[User]) -> list[UserOut]:
    linked = await _linked_map(db, users)
    return [_to_user_out(u, linked.get(u.linked_directory_user_id or -1)) for u in users]


async def _user_out(db: AsyncSession, user: User) -> UserOut:
    linked = None
    if user.linked_directory_user_id:
        linked = await db.get(User, user.linked_directory_user_id)
    return _to_user_out(user, linked)


async def _resolve_directory_link(
    db: AsyncSession,
    *,
    panel_user_id: int | None,
    linked_directory_user_id: int | None,
) -> int | None:
    """Validate soft-link target: must be an active directory person, unique link."""
    if linked_directory_user_id is None:
        return None
    target = await db.get(User, linked_directory_user_id)
    if target is None or not target.is_active:
        raise HTTPException(status_code=400, detail="Человек из справочника не найден")
    if not _is_directory_user(target):
        raise HTTPException(
            status_code=400,
            detail="Связывать можно только с записью справочника (LDAP/импорт), не с учёткой CORAX",
        )
    if panel_user_id is not None and target.id == panel_user_id:
        raise HTTPException(status_code=400, detail="Нельзя связать учётку саму с собой")
    q = select(User).where(
        User.linked_directory_user_id == target.id,
        User.is_active == True,  # noqa: E712
    )
    if panel_user_id is not None:
        q = q.where(User.id != panel_user_id)
    other = (await db.execute(q)).scalar_one_or_none()
    if other is not None:
        raise HTTPException(
            status_code=400,
            detail=f"Этот человек из справочника уже связан с учёткой «{other.username}»",
        )
    return target.id


async def _ensure_unique_username(db: AsyncSession, username: str, exclude_id: int) -> None:
    name = username.strip()
    if not name:
        raise HTTPException(status_code=400, detail="Логин не может быть пустым")
    r = await db.execute(
        select(User).where(func.lower(User.username) == name.lower(), User.id != exclude_id)
    )
    if r.scalar_one_or_none() is not None:
        raise HTTPException(status_code=400, detail="Пользователь с таким логином уже есть")


@router.get("", response_model=list[UserOut])
async def list_users(
    _: User = Depends(get_current_superuser),
    db: AsyncSession = Depends(get_db),
):
    r = await db.execute(
        select(User)
        .options(
            load_only(
                User.id,
                User.username,
                User.email,
                User.full_name,
                User.avatar_data,
                User.is_active,
                User.is_superuser,
                User.is_ldap,
                User.role,
                User.created_at,
                User.linked_directory_user_id,
                User.must_change_password,
                User.remote_assist_mode,
                User.remote_assist_tag_ids_json,
                User.remote_assist_computer_ids_json,
            )
        )
        .order_by(User.id)
    )
    return await _users_out(db, list(r.scalars().all()))


@router.post("", response_model=UserOut)
async def create_user(
    body: UserCreate,
    _: User = Depends(get_current_superuser),
    db: AsyncSession = Depends(get_db),
):
    existing_r = await db.execute(select(User).where(User.username == body.username))
    existing = existing_r.scalar_one_or_none()
    if existing is not None:
        if existing.is_ldap:
            detail = (
                "Логин уже занят: в базе есть учётная запись с тем же именем из LDAP. "
                "Она не отображалась в списке «только локальных» пользователей."
            )
        elif not existing.is_active:
            detail = (
                "Логин уже занят неактивной учётной записью. "
                "Такие записи по умолчанию скрыты в таблице — выберите другой логин или восстановите учётку."
            )
        else:
            detail = "Пользователь с таким именем уже есть"
        raise HTTPException(status_code=400, detail=detail)
    linked_id = await _resolve_directory_link(
        db, panel_user_id=None, linked_directory_user_id=body.linked_directory_user_id
    )
    u = User(
        username=body.username,
        email=body.email,
        full_name=body.full_name,
        hashed_password=hash_password(body.password),
        is_superuser=body.is_superuser,
        role=("editor" if body.is_superuser else body.role),
        is_active=True,
        is_ldap=False,
        linked_directory_user_id=linked_id,
    )
    db.add(u)
    await db.commit()
    await db.refresh(u)
    return await _user_out(db, u)


class UserAdminPatch(BaseModel):
    is_superuser: bool


class UserRolePatch(BaseModel):
    role: str


class ChangeMyPasswordBody(BaseModel):
    current_password: str
    new_password: str


@router.patch("/me/profile", response_model=UserOut)
async def update_my_profile(
    body: UserProfilePatch,
    current: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    if _is_directory_user(current):
        raise HTTPException(status_code=403, detail="Учётная запись справочника не может входить в панель")
    if body.username is not None:
        new_name = body.username.strip()
        if new_name != current.username:
            await _ensure_unique_username(db, new_name, current.id)
            current.username = new_name
    if body.full_name is not None:
        current.full_name = body.full_name.strip() or None
    if body.email is not None:
        current.email = body.email.strip() or None
    if "avatar_data" in body.model_fields_set:
        current.avatar_data = body.avatar_data
        if body.avatar_data:
            current.avatar_emoji = None
            current.avatar_bg = None
    await db.commit()
    await db.refresh(current)
    return await _user_out(db, current)


@router.patch("/{user_id}", response_model=UserOut)
async def update_service_account(
    user_id: int,
    body: UserServiceAccountPatch,
    _: User = Depends(get_current_superuser),
    db: AsyncSession = Depends(get_db),
):
    u = await db.get(User, user_id)
    if u is None:
        raise HTTPException(status_code=404, detail="Пользователь не найден")
    if _is_directory_user(u):
        raise HTTPException(
            status_code=400,
            detail="Запись справочника (LDAP/импорт) только для заявок. Создайте локальную учётку CORAX.",
        )
    if body.username is not None:
        new_name = body.username.strip()
        if new_name != u.username:
            await _ensure_unique_username(db, new_name, u.id)
            u.username = new_name
    if body.full_name is not None:
        u.full_name = body.full_name.strip() or None
    if body.email is not None:
        u.email = body.email.strip() or None
    if body.password is not None:
        pwd = body.password.strip()
        if len(pwd) < 6 or len(pwd) > 128:
            raise HTTPException(status_code=400, detail="Пароль: 6..128 символов")
        u.hashed_password = hash_password(pwd)
    if "linked_directory_user_id" in body.model_fields_set:
        u.linked_directory_user_id = await _resolve_directory_link(
            db,
            panel_user_id=u.id,
            linked_directory_user_id=body.linked_directory_user_id,
        )
    if (
        "remote_assist_mode" in body.model_fields_set
        or "remote_assist_tag_ids" in body.model_fields_set
        or "remote_assist_computer_ids" in body.model_fields_set
    ):
        set_policy(
            u,
            mode=body.remote_assist_mode if "remote_assist_mode" in body.model_fields_set else None,
            tag_ids=body.remote_assist_tag_ids if "remote_assist_tag_ids" in body.model_fields_set else None,
            computer_ids=(
                body.remote_assist_computer_ids
                if "remote_assist_computer_ids" in body.model_fields_set
                else None
            ),
        )
    await db.commit()
    await db.refresh(u)
    return await _user_out(db, u)


@router.patch("/{user_id}/admin", response_model=UserOut)
async def set_user_admin(
    user_id: int,
    body: UserAdminPatch,
    current: User = Depends(get_current_superuser),
    db: AsyncSession = Depends(get_db),
):
    u = await db.get(User, user_id)
    if u is None:
        raise HTTPException(status_code=404, detail="Пользователь не найден")
    if _is_directory_user(u):
        raise HTTPException(status_code=400, detail="Нельзя назначить администратором запись справочника")
    if u.id == current.id and not body.is_superuser:
        raise HTTPException(status_code=400, detail="Нельзя снять права администратора у самого себя")
    u.is_superuser = bool(body.is_superuser)
    if u.is_superuser:
        u.role = "editor"
    await db.commit()
    await db.refresh(u)
    return await _user_out(db, u)


@router.patch("/{user_id}/role", response_model=UserOut)
async def set_user_role(
    user_id: int,
    body: UserRolePatch,
    _: User = Depends(get_current_superuser),
    db: AsyncSession = Depends(get_db),
):
    role = (body.role or "").strip().lower()
    if role not in {"observer", "editor", "llm-operator"}:
        raise HTTPException(status_code=400, detail="Роль должна быть observer, editor или llm-operator")
    u = await db.get(User, user_id)
    if u is None:
        raise HTTPException(status_code=404, detail="Пользователь не найден")
    if _is_directory_user(u):
        raise HTTPException(status_code=400, detail="Роль справочника заявок не меняется — создайте учётку CORAX")
    if u.is_superuser:
        raise HTTPException(status_code=400, detail="Для администратора роль фиксирована")
    u.role = role
    await db.commit()
    await db.refresh(u)
    return await _user_out(db, u)


@router.post("/me/change-password")
async def change_my_password(
    body: ChangeMyPasswordBody,
    current: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    if _is_directory_user(current):
        raise HTTPException(status_code=403, detail="Учётная запись справочника не может менять пароль панели")
    u = await db.get(User, current.id)
    if u is None:
        raise HTTPException(status_code=404, detail="Пользователь не найден")
    new_password = (body.new_password or "").strip()
    current_password = (body.current_password or "").strip()
    if len(new_password) < 6 or len(new_password) > 128:
        raise HTTPException(status_code=400, detail="Новый пароль: 6..128 символов")
    if not verify_password(current_password, u.hashed_password):
        raise HTTPException(status_code=400, detail="Текущий пароль неверный")
    forbidden = is_forbidden_new_password(new_password, current_password)
    if forbidden:
        raise HTTPException(status_code=400, detail=forbidden)
    u.hashed_password = hash_password(new_password)
    u.must_change_password = False
    u.token_version = int(getattr(u, "token_version", 0) or 0) + 1
    await db.commit()
    invalidate_panel_gate_flags(u.username)
    return {"ok": True}


@router.post("/{user_id}/delete")
async def delete_user(
    user_id: int,
    current: User = Depends(get_current_superuser),
    db: AsyncSession = Depends(get_db),
):
    """
    "Удаление" пользователя без поломки ссылок: деактивирует учётку и очищает привязки.
    Заявки/шаблоны, созданные пользователем (created_by_id), сохраняются в истории.
    """
    u = await db.get(User, user_id)
    if u is None:
        raise HTTPException(status_code=404, detail="Пользователь не найден")
    if u.id == current.id:
        raise HTTPException(status_code=400, detail="Нельзя удалить самого себя")

    # 1) Снять роль и деактивировать.
    u.is_superuser = False
    u.role = "observer"
    u.is_active = False
    u.linked_directory_user_id = None

    # 2) Очистить привязки (где возможно) и связи many-to-many.
    await db.execute(
        update(User)
        .where(User.linked_directory_user_id == user_id)
        .values(linked_directory_user_id=None)
    )
    await db.execute(update(Computer).where(Computer.assigned_user_id == user_id).values(assigned_user_id=None))
    await db.execute(update(Monitor).where(Monitor.assigned_user_id == user_id).values(assigned_user_id=None))
    await db.execute(delete(service_request_assignees).where(service_request_assignees.c.user_id == user_id))
    await db.execute(delete(service_request_template_assignees).where(service_request_template_assignees.c.user_id == user_id))

    await db.commit()
    return {"ok": True}


@router.get("/directory", response_model=list[UserDirectoryItem])
async def users_directory(
    _: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    # Справочник для ответственных и инициатора: все активные учётки в БД (локальные и импорт из LDAP).
    r = await db.execute(
        select(User)
        .options(
            load_only(
                User.id,
                User.username,
                User.full_name,
                User.is_ldap,
                User.role,
                User.linked_directory_user_id,
            )
        )
        .where(User.is_active == True)  # noqa: E712
        .order_by(User.username.asc())
    )
    users = list(r.scalars().all())
    linked_from: dict[int, int] = {}
    for u in users:
        if u.linked_directory_user_id:
            linked_from[u.linked_directory_user_id] = u.id
    return [
        UserDirectoryItem(
            id=u.id,
            username=u.username,
            full_name=u.full_name,
            is_ldap=bool(u.is_ldap),
            role=_normalized_role(u),
            linked_from_user_id=linked_from.get(u.id),
        )
        for u in users
    ]


@router.get("/admin/ldap/status")
async def ldap_status(_: User = Depends(get_current_superuser), db: AsyncSession = Depends(get_db)):
    eff, _ = await get_effective_ldap_config(db)
    return {"configured": eff.configured}


@router.post("/admin/ldap/sync")
async def ldap_sync(
    _: User = Depends(get_current_superuser),
    db: AsyncSession = Depends(get_db),
):
    eff, _ = await get_effective_ldap_config(db)
    if not eff.configured:
        raise HTTPException(
            status_code=400,
            detail="LDAP не настроен: откройте Настройки → LDAP и заполните параметры подключения",
        )

    try:
        from ldap3 import Connection, Server
    except Exception as exc:
        raise HTTPException(
            status_code=500,
            detail="Модуль ldap3 не установлен. Установите зависимости backend.",
        ) from exc

    def _attr_value(entry, attr_name: str) -> str | None:
        if attr_name in entry:
            v = entry[attr_name].value
            if isinstance(v, list):
                v = v[0] if v else None
            if v is None:
                return None
            s = str(v).strip()
            return s or None
        return None

    # get_info=ALL can be very slow on some AD setups; bind/search does not require it.
    server = Server(eff.uri)
    try:
        if eff.allow_anonymous:
            conn_ctx = Connection(server, auto_bind=True)
        else:
            conn_ctx = Connection(server, user=eff.bind_dn, password=eff.bind_password, auto_bind=True)
        with conn_ctx as conn:
            attrs = list(
                {
                    eff.username_attr,
                    eff.display_name_attr,
                    eff.email_attr,
                    "telephoneNumber",
                    "mobile",
                }
            )
            conn.search(
                search_base=eff.user_search_base,
                search_filter=eff.user_filter,
                attributes=attrs,
                size_limit=max(1, int(eff.sync_limit)),
            )
            ldap_entries = conn.entries
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Ошибка LDAP: {exc}") from exc

    created_count = 0
    skipped_count = 0
    collision_count = 0
    scanned_count = len(ldap_entries)
    missing_username_attr = 0
    result_entries: list[dict] = []
    collision_usernames: list[str] = []

    # Include inactive rows: username is globally unique, so collisions must not
    # create a second account or convert a soft-deleted/local panel login.
    existing_rows = (await db.execute(select(User))).scalars().all()
    existing_by_name: dict[str, User] = {
        u.username.strip().lower(): u for u in existing_rows if u.username
    }

    for e in ldap_entries:
        username_raw = _attr_value(e, eff.username_attr)
        if not username_raw:
            missing_username_attr += 1
            continue
        username = username_raw.strip()
        username_key = username.lower()
        full_name = _attr_value(e, eff.display_name_attr)
        email = _attr_value(e, eff.email_attr)
        phone = _attr_value(e, "telephoneNumber") or _attr_value(e, "mobile")
        existing = existing_by_name.get(username_key)
        if existing is not None:
            # Never convert a CORAX panel account into an LDAP directory stub.
            # Same login in AD and Corax (e.g. both "admin") must skip — otherwise
            # is_ldap/role wipe panel access and the session looks like a bad token.
            if not _is_directory_user(existing):
                collision_count += 1
                collision_usernames.append(username)
                result_entries.append(
                    {
                        "username": username,
                        "created": False,
                        "one_time_password": None,
                        "skipped_reason": "local_account_collision",
                    }
                )
                continue

            if full_name and existing.full_name != full_name:
                existing.full_name = full_name
            if email and existing.email != email:
                existing.email = email
            if phone and existing.phone != phone:
                existing.phone = phone
            if not existing.is_ldap:
                existing.is_ldap = True
            if _normalized_role(existing) != "directory":
                existing.role = "directory"
            existing.is_superuser = False
            if not existing.is_active:
                existing.is_active = True
            skipped_count += 1
            result_entries.append(
                {
                    "username": username,
                    "created": False,
                    "one_time_password": None,
                    "skipped_reason": None,
                }
            )
            continue

        one_time_password = secrets.token_urlsafe(9)
        user = User(
            username=username,
            email=email,
            full_name=full_name,
            phone=phone,
            hashed_password=hash_password(one_time_password),
            is_superuser=False,
            role="directory",
            is_active=True,
            is_ldap=True,
        )
        db.add(user)
        existing_by_name[username_key] = user
        created_count += 1
        result_entries.append(
            {
                "username": username,
                "created": True,
                "one_time_password": one_time_password,
                "skipped_reason": None,
            }
        )

    await db.commit()
    # Keep backward compatible keys, add diagnostics for UI.
    return {
        "created_count": created_count,
        "skipped_count": skipped_count,
        "collision_count": collision_count,
        "collision_usernames": collision_usernames[:50],
        "entries": result_entries,
        "scanned_count": scanned_count,
        "missing_username_attr": missing_username_attr,
    }
