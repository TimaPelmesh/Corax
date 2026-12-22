from datetime import date, datetime

from sqlalchemy import Boolean, Date, DateTime, Float, ForeignKey, Integer, String, Table, Text, Column, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base, DiagramsBase

computer_tags = Table(
    "computer_tags",
    Base.metadata,
    Column("computer_id", Integer, ForeignKey("computers.id", ondelete="CASCADE"), primary_key=True),
    Column("tag_id", Integer, ForeignKey("tags.id", ondelete="CASCADE"), primary_key=True),
)


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    username: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    hashed_password: Mapped[str] = mapped_column(String(255))
    full_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    phone: Mapped[str | None] = mapped_column(String(64), nullable=True)
    avatar_emoji: Mapped[str | None] = mapped_column(String(32), nullable=True)
    avatar_bg: Mapped[str | None] = mapped_column(String(16), nullable=True)
    avatar_data: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    is_superuser: Mapped[bool] = mapped_column(Boolean, default=False)
    role: Mapped[str] = mapped_column(String(16), default="observer")
    is_ldap: Mapped[bool] = mapped_column(Boolean, default=False)
    # Bootstrap / lab password: panel is locked until the user sets their own.
    must_change_password: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    # Incremented on logout / password change so stolen JWTs stop working.
    token_version: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    # Локальная учётка CORAX → человек из справочника (LDAP/импорт) для заявок и уведомлений.
    linked_directory_user_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    # Corax Assist scope for editors: all | allow | deny (+ tag/computer id lists).
    remote_assist_mode: Mapped[str] = mapped_column(String(16), default="all", server_default="all")
    remote_assist_tag_ids_json: Mapped[str] = mapped_column(Text, default="[]", server_default="[]")
    remote_assist_computer_ids_json: Mapped[str] = mapped_column(Text, default="[]", server_default="[]")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Computer(Base):
    __tablename__ = "computers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    hostname: Mapped[str] = mapped_column(String(255), index=True)
    serial_number: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    mac_primary: Mapped[str | None] = mapped_column(String(32), nullable=True)
    ip_address: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    # Cached ICMP reachability: online | offline | unknown
    ping_status: Mapped[str | None] = mapped_column(String(16), nullable=True, index=True)
    last_ping_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    cpu: Mapped[str | None] = mapped_column(String(512), nullable=True)
    ram_gb: Mapped[float | None] = mapped_column(nullable=True)
    os_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    os_version: Mapped[str | None] = mapped_column(String(255), nullable=True)
    manufacturer: Mapped[str | None] = mapped_column(String(255), nullable=True)
    model: Mapped[str | None] = mapped_column(String(255), nullable=True)
    location: Mapped[str | None] = mapped_column(String(255), nullable=True)
    gpu_name: Mapped[str | None] = mapped_column(String(512), nullable=True)
    memory_used_percent: Mapped[int | None] = mapped_column(Integer, nullable=True)
    motherboard_manufacturer: Mapped[str | None] = mapped_column(String(255), nullable=True)
    motherboard_product: Mapped[str | None] = mapped_column(String(255), nullable=True)
    disks_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_report_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    agent_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    raw_payload: Mapped[str | None] = mapped_column(Text, nullable=True)
    glpi_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)

    assigned_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    assigned_user: Mapped["User | None"] = relationship("User", foreign_keys=[assigned_user_id])

    software: Mapped[list["InstalledSoftware"]] = relationship(
        "InstalledSoftware", back_populates="computer", cascade="all, delete-orphan"
    )
    peripherals: Mapped[list["Peripheral"]] = relationship(
        "Peripheral", back_populates="computer", cascade="all, delete-orphan"
    )
    tags: Mapped[list["Tag"]] = relationship(
        "Tag", secondary=computer_tags, back_populates="computers"
    )


class InstalledSoftware(Base):
    __tablename__ = "installed_software"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    computer_id: Mapped[int] = mapped_column(ForeignKey("computers.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(512))
    version: Mapped[str | None] = mapped_column(String(255), nullable=True)

    computer: Mapped["Computer"] = relationship("Computer", back_populates="software")


class Peripheral(Base):
    __tablename__ = "peripherals"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    computer_id: Mapped[int] = mapped_column(ForeignKey("computers.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(32))
    name: Mapped[str] = mapped_column(String(512))

    computer: Mapped["Computer"] = relationship("Computer", back_populates="peripherals")


class Monitor(Base):
    __tablename__ = "monitors"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(255), index=True)
    manufacturer: Mapped[str | None] = mapped_column(String(255), nullable=True)
    model: Mapped[str | None] = mapped_column(String(255), nullable=True)
    serial_number: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    inventory_number: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    organization: Mapped[str | None] = mapped_column(String(255), nullable=True)
    glpi_contact_raw: Mapped[str | None] = mapped_column(String(255), nullable=True)
    glpi_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    glpi_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    assigned_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True, index=True)
    assigned_user: Mapped["User | None"] = relationship("User", foreign_keys=[assigned_user_id])


class Printer(Base):
    __tablename__ = "printers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    dedupe_key: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(512), index=True)
    driver_name: Mapped[str | None] = mapped_column(String(512), nullable=True)
    port_name: Mapped[str | None] = mapped_column(String(512), nullable=True)
    ip_address: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    is_network: Mapped[bool] = mapped_column(Boolean, default=False)
    is_shared: Mapped[bool] = mapped_column(Boolean, default=False)
    is_default: Mapped[bool] = mapped_column(Boolean, default=False)
    agent_status: Mapped[str | None] = mapped_column(String(64), nullable=True)
    work_offline: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    poll_status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    computer_id: Mapped[int | None] = mapped_column(ForeignKey("computers.id", ondelete="SET NULL"), nullable=True, index=True)
    location: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # Пользователь сам задал или стёр локацию — SNMP её больше не пишет.
    location_manual: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    source: Mapped[str] = mapped_column(String(16), default="agent")
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_poll_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    snmp_model: Mapped[str | None] = mapped_column(String(512), nullable=True)
    # laser | inkjet | label | mfp | unknown — классификация по SNMP
    printer_kind: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    serial_number: Mapped[str | None] = mapped_column(String(128), nullable=True)
    inventory_number: Mapped[str | None] = mapped_column(String(128), nullable=True)
    manufacturer: Mapped[str | None] = mapped_column(String(255), nullable=True)
    glpi_model: Mapped[str | None] = mapped_column(String(255), nullable=True)
    glpi_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    glpi_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    snmp_sys_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    page_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    supplies_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_snmp_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    snmp_status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    snmp_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class Diagram(DiagramsBase):
    __tablename__ = "diagrams"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    title: Mapped[str] = mapped_column(String(255), default="Схема", index=True)
    source_filename: Mapped[str] = mapped_column(String(255), default="")
    source_mime: Mapped[str] = mapped_column(String(128), default="")
    source_bytes: Mapped[bytes] = mapped_column(nullable=False)
    svg_text: Mapped[str] = mapped_column(Text, default="")
    # Порядок этажей в селекторе; планировка (кабинеты + ПК) в координатах SVG (как viewBox импорта).
    sort_order: Mapped[int] = mapped_column(Integer, default=0, index=True)
    floor_layout_json: Mapped[str] = mapped_column(Text, default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    bindings: Mapped[list["DiagramBinding"]] = relationship(
        "DiagramBinding", back_populates="diagram", cascade="all, delete-orphan"
    )


class DiagramBinding(DiagramsBase):
    __tablename__ = "diagram_bindings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    diagram_id: Mapped[int] = mapped_column(ForeignKey("diagrams.id", ondelete="CASCADE"), index=True)
    shape_id: Mapped[str] = mapped_column(String(255), index=True)
    object_type: Mapped[str] = mapped_column(String(32), index=True)  # tag|user|computer|monitor|request
    object_id: Mapped[int] = mapped_column(Integer, index=True)
    label: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    diagram: Mapped["Diagram"] = relationship("Diagram", back_populates="bindings")


class DiskVolume(Base):
    __tablename__ = "disk_volumes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    computer_id: Mapped[int] = mapped_column(ForeignKey("computers.id", ondelete="CASCADE"), index=True)
    mount: Mapped[str] = mapped_column(String(32))
    label: Mapped[str | None] = mapped_column(String(255), nullable=True)
    total_gb: Mapped[float | None] = mapped_column(nullable=True)
    used_percent: Mapped[int | None] = mapped_column(Integer, nullable=True)
    free_gb: Mapped[float | None] = mapped_column(nullable=True)


class ServiceRequest(Base):
    __tablename__ = "service_requests"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ticket_no: Mapped[int | None] = mapped_column(Integer, nullable=True, unique=True, index=True)
    glpi_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    title: Mapped[str] = mapped_column(String(255))
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="open", index=True)
    priority: Mapped[str] = mapped_column(String(32), default="normal")
    glpi_status: Mapped[str | None] = mapped_column(String(64), nullable=True)
    glpi_priority: Mapped[str | None] = mapped_column(String(64), nullable=True)
    glpi_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    external_source: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    external_id: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    external_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    external_payload_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    requester_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    category: Mapped[str | None] = mapped_column(String(255), nullable=True)
    location: Mapped[str | None] = mapped_column(String(255), nullable=True)
    ai_title_suggestion: Mapped[str | None] = mapped_column(String(255), nullable=True)
    ai_enriched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    computer_id: Mapped[int | None] = mapped_column(ForeignKey("computers.id"), nullable=True)
    opened_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    planned_close_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class AssetChangeLog(Base):
    __tablename__ = "asset_change_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    computer_id: Mapped[int] = mapped_column(ForeignKey("computers.id", ondelete="CASCADE"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    source: Mapped[str] = mapped_column(String(32), default="agent")
    kind: Mapped[str] = mapped_column(String(64))
    field_key: Mapped[str | None] = mapped_column(String(64), nullable=True)
    old_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    new_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    payload_json: Mapped[str | None] = mapped_column(Text, nullable=True)


class FleetEvent(Base):
    """One short line. Capped in fleet_events.note_event so the table stays small."""

    __tablename__ = "fleet_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)
    kind: Mapped[str] = mapped_column(String(16), index=True)
    subject: Mapped[str] = mapped_column(String(160))
    summary: Mapped[str] = mapped_column(String(240))


class ServiceRequestNote(Base):
    """Operator-gated note. Never a status change and never a new ticket."""

    __tablename__ = "service_request_notes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    request_id: Mapped[int] = mapped_column(ForeignKey("service_requests.id", ondelete="CASCADE"), index=True)
    body: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AgentRun(Base):
    """Journal of an agent pass. Tool names and the verdict only, no document bodies."""

    __tablename__ = "agent_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)
    actor: Mapped[str] = mapped_column(String(64), default="operator")
    playbook: Mapped[str] = mapped_column(String(32), index=True)
    tools: Mapped[str] = mapped_column(String(500), default="")
    acceptance_passed: Mapped[bool] = mapped_column(Boolean, default=False)
    draft_hash: Mapped[str] = mapped_column(String(64), default="")
    as_of: Mapped[str] = mapped_column(String(64), default="")


service_request_assignees = Table(
    "service_request_assignees",
    Base.metadata,
    Column("request_id", Integer, ForeignKey("service_requests.id", ondelete="CASCADE"), primary_key=True),
    Column("user_id", Integer, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
)


service_request_template_assignees = Table(
    "service_request_template_assignees",
    Base.metadata,
    Column(
        "template_id",
        Integer,
        ForeignKey("service_request_templates.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column("user_id", Integer, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
)


class ServiceRequestTemplate(Base):
    __tablename__ = "service_request_templates"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    title: Mapped[str] = mapped_column(String(255))
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="open")
    priority: Mapped[str] = mapped_column(String(32), default="normal")
    requester_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    category: Mapped[str | None] = mapped_column(String(255), nullable=True)
    computer_id: Mapped[int | None] = mapped_column(ForeignKey("computers.id"), nullable=True)
    opened_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    planned_close_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class AgentToken(Base):
    __tablename__ = "agent_tokens"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    public_id_prefix: Mapped[str] = mapped_column(String(32), index=True)
    token_hash: Mapped[str] = mapped_column(String(255))
    label: Mapped[str | None] = mapped_column(String(255), nullable=True)
    allowed_hostname: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AgentCollectPolicy(Base):
    """Fleet collection: on demand, or at a clock time stored on the server."""

    __tablename__ = "agent_collect_policy"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    mode: Mapped[str] = mapped_column(String(16), default="on_demand")
    time_hhmm: Mapped[str] = mapped_column(String(8), default="09:00")
    weekday: Mapped[int] = mapped_column(Integer, default=0)  # Monday=0
    timezone: Mapped[str] = mapped_column(String(64), default="Europe/Moscow")
    generation: Mapped[int] = mapped_column(Integer, default=0)
    last_slot: Mapped[str] = mapped_column(String(64), default="")
    last_reason: Mapped[str] = mapped_column(String(32), default="idle")
    poll_minutes: Mapped[int] = mapped_column(Integer, default=5)
    helpdesk_shortcut: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    modules_json: Mapped[str | None] = mapped_column(Text, nullable=True)


class AgentCollectRequest(Base):
    """One-shot collect for a single hostname. Cleared when that PC reports."""

    __tablename__ = "agent_collect_requests"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    hostname: Mapped[str] = mapped_column(String(255), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AgentCollectHold(Base):
    """Inventory pause. hostname '*' stops every tray; any other value is one PC."""

    __tablename__ = "agent_collect_holds"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    hostname: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Tag(Base):
    __tablename__ = "tags"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    color: Mapped[str | None] = mapped_column(String(16), nullable=True)

    computers: Mapped[list["Computer"]] = relationship(
        "Computer", secondary=computer_tags, back_populates="tags"
    )


class ServiceRequestCategory(Base):
    """Дерево категорий заявок: группа → подгруппы (полный путь собирается при отдаче API)."""

    __tablename__ = "service_request_categories"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    parent_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("service_request_categories.id", ondelete="CASCADE"), nullable=True, index=True
    )
    name: Mapped[str] = mapped_column(String(128), index=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)

    parent: Mapped["ServiceRequestCategory | None"] = relationship(
        "ServiceRequestCategory", remote_side="ServiceRequestCategory.id", back_populates="children"
    )
    children: Mapped[list["ServiceRequestCategory"]] = relationship(
        "ServiceRequestCategory", back_populates="parent", cascade="all, delete-orphan"
    )


class LdapConfig(Base):
    __tablename__ = "ldap_config"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    allow_anonymous: Mapped[bool] = mapped_column(Boolean, default=False)
    uri: Mapped[str] = mapped_column(String(512), default="")
    bind_dn: Mapped[str] = mapped_column(String(512), default="")
    bind_password: Mapped[str] = mapped_column(String(512), default="")
    user_search_base: Mapped[str] = mapped_column(String(512), default="")
    user_filter: Mapped[str] = mapped_column(
        String(512),
        default="(&(objectClass=user)(objectCategory=person))",
    )
    username_attr: Mapped[str] = mapped_column(String(128), default="sAMAccountName")
    display_name_attr: Mapped[str] = mapped_column(String(128), default="displayName")
    email_attr: Mapped[str] = mapped_column(String(128), default="mail")
    sync_limit: Mapped[int] = mapped_column(Integer, default=500)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class WikiRagDocument(Base):
    __tablename__ = "wiki_rag_documents"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    original_filename: Mapped[str] = mapped_column(String(512))
    stored_filename: Mapped[str] = mapped_column(String(512), unique=True, index=True)
    mime_type: Mapped[str | None] = mapped_column(String(128), nullable=True)
    size_bytes: Mapped[int] = mapped_column(Integer, default=0)
    comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    uploaded_by_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
    indexed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    index_status: Mapped[str] = mapped_column(String(16), default="pending")
    index_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    chunk_count: Mapped[int] = mapped_column(Integer, default=0)
    outline_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    content_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    embed_fingerprint: Mapped[str | None] = mapped_column(String(160), nullable=True)

    uploaded_by: Mapped["User"] = relationship("User", foreign_keys=[uploaded_by_id])
    chunks: Mapped[list["WikiRagChunk"]] = relationship(
        "WikiRagChunk",
        back_populates="document",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class WikiRagChunk(Base):
    __tablename__ = "wiki_rag_chunks"
    __table_args__ = (UniqueConstraint("document_id", "chunk_index", name="uq_wiki_rag_chunks_doc_idx"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    document_id: Mapped[int] = mapped_column(
        ForeignKey("wiki_rag_documents.id", ondelete="CASCADE"), index=True
    )
    chunk_index: Mapped[int] = mapped_column(Integer, default=0)
    content: Mapped[str] = mapped_column(Text)
    embedding: Mapped[str | None] = mapped_column(Text, nullable=True)
    embedding_model: Mapped[str | None] = mapped_column(String(128), nullable=True)
    char_start: Mapped[int] = mapped_column(Integer, default=0)
    char_end: Mapped[int] = mapped_column(Integer, default=0)
    # Rich RAG metadata (CORAX rows / wiki sections).
    source_kind: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    source_table: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    hostname: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    computer_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    snapshot_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    meta_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    document: Mapped["WikiRagDocument"] = relationship("WikiRagDocument", back_populates="chunks")


class WikiRagBoardEntity(Base):
    """Canonical fact row for the knowledge board. The model does not edit this table."""

    __tablename__ = "wiki_rag_board_entities"
    __table_args__ = (UniqueConstraint("canon_id", name="uq_wiki_rag_board_canon"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    canon_id: Mapped[str] = mapped_column(String(160), index=True)
    kind: Mapped[str] = mapped_column(String(32), index=True)
    section: Mapped[str] = mapped_column(String(32), index=True)
    title: Mapped[str] = mapped_column(String(255))
    status: Mapped[str] = mapped_column(String(16), default="active", index=True)
    source_tier: Mapped[int] = mapped_column(Integer, default=3)
    fields_json: Mapped[str] = mapped_column(Text, default="{}")
    history_json: Mapped[str] = mapped_column(Text, default="[]")
    doc_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class WikiRagBoardConflict(Base):
    __tablename__ = "wiki_rag_board_conflicts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    canon_id: Mapped[str] = mapped_column(String(160), index=True)
    field: Mapped[str] = mapped_column(String(64))
    variants_json: Mapped[str] = mapped_column(Text, default="[]")
    status: Mapped[str] = mapped_column(String(16), default="open", index=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class WikiRagBoardChange(Base):
    __tablename__ = "wiki_rag_board_changes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    canon_id: Mapped[str] = mapped_column(String(160), index=True)
    field: Mapped[str] = mapped_column(String(64))
    before: Mapped[str] = mapped_column(Text, default="")
    after: Mapped[str] = mapped_column(Text, default="")
    doc_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class WikiRagBoardSource(Base):
    __tablename__ = "wiki_rag_board_sources"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    doc_id: Mapped[int] = mapped_column(Integer, unique=True, index=True)
    filename: Mapped[str] = mapped_column(String(512), default="")
    sha256: Mapped[str] = mapped_column(String(64), default="", index=True)
    source_tier: Mapped[int] = mapped_column(Integer, default=3)
    facts_accepted: Mapped[int] = mapped_column(Integer, default=0)
    uploaded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class WikiRagSketch(Base):
    """One block diagram the assistant keeps on the knowledge map."""

    __tablename__ = "wiki_rag_sketch"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    title: Mapped[str] = mapped_column(String(160), default="Инфраструктура")
    note: Mapped[str] = mapped_column(Text, default="")
    blocks_json: Mapped[str] = mapped_column(Text, default="[]")
    links_json: Mapped[str] = mapped_column(Text, default="[]")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
    checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class PrinterPollConfig(Base):
    __tablename__ = "printer_poll_config"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    poll_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    poll_interval_minutes: Mapped[int] = mapped_column(Integer, default=60)
    snmp_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    snmp_community: Mapped[str] = mapped_column(String(128), default="public")
    snmp_timeout_seconds: Mapped[float] = mapped_column(Float, default=3.5)
    ping_timeout_ms: Mapped[int] = mapped_column(Integer, default=1200)
    poll_concurrency: Mapped[int] = mapped_column(Integer, default=10)
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_run_summary_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class NetworkDevice(Base):
    __tablename__ = "network_devices"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    dedupe_key: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    ip_address: Mapped[str] = mapped_column(String(64), index=True)
    hostname: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    sys_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    sys_descr: Mapped[str | None] = mapped_column(Text, nullable=True)
    sys_object_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    device_type: Mapped[str] = mapped_column(String(32), default="unknown", index=True)
    vendor: Mapped[str | None] = mapped_column(String(128), nullable=True)
    location: Mapped[str | None] = mapped_column(String(255), nullable=True)
    snmp_status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    snmp_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_snmp_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    interfaces_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    neighbors_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    fdb_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    extras_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    source: Mapped[str] = mapped_column(String(16), default="snmp")
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    glpi_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    glpi_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class NetworkLink(Base):
    __tablename__ = "network_links"
    __table_args__ = (
        UniqueConstraint(
            "from_type",
            "from_id",
            "to_type",
            "to_id",
            "link_type",
            name="uq_network_links_pair_type",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    from_type: Mapped[str] = mapped_column(String(32), index=True)
    from_id: Mapped[int] = mapped_column(Integer, index=True)
    to_type: Mapped[str] = mapped_column(String(32), index=True)
    to_id: Mapped[int] = mapped_column(Integer, index=True)
    link_type: Mapped[str] = mapped_column(String(32), default="lldp", index=True)
    local_port: Mapped[str | None] = mapped_column(String(128), nullable=True)
    remote_port: Mapped[str | None] = mapped_column(String(128), nullable=True)
    confidence: Mapped[float] = mapped_column(Float, default=1.0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class NetworkMapScene(Base):
    __tablename__ = "network_map_scenes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    title: Mapped[str] = mapped_column(String(255), default="Карта сети")
    scene_json: Mapped[str] = mapped_column(Text, default="{}")
    updated_by: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class NetworkPollConfig(Base):
    __tablename__ = "network_poll_config"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    poll_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    poll_interval_minutes: Mapped[int] = mapped_column(Integer, default=120)
    snmp_community: Mapped[str] = mapped_column(String(128), default="public")
    snmp_timeout_seconds: Mapped[float] = mapped_column(Float, default=3.5)
    poll_concurrency: Mapped[int] = mapped_column(Integer, default=8)
    cidr_list_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    ping_cidr_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    ping_prefix: Mapped[int] = mapped_column(Integer, default=24)
    ping_timeout_ms: Mapped[int] = mapped_column(Integer, default=1000)
    ping_gap_ms: Mapped[float] = mapped_column(Float, default=1.0)
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_run_summary_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class Bitrix24Config(Base):
    __tablename__ = "bitrix24_config"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    incoming_secret: Mapped[str] = mapped_column(String(255), default="")
    default_priority: Mapped[str] = mapped_column(String(32), default="normal")
    default_category: Mapped[str] = mapped_column(String(255), default="bitrix24")
    bot_webhook_url: Mapped[str] = mapped_column(Text, default="")
    bot_token: Mapped[str] = mapped_column(String(64), default="")
    bot_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    bot_code: Mapped[str] = mapped_column(String(64), default="")
    bot_type: Mapped[str] = mapped_column(String(16), default="bot")
    bot_name: Mapped[str] = mapped_column(String(128), default="")
    bot_last_name: Mapped[str] = mapped_column(String(128), default="")
    bot_position: Mapped[str] = mapped_column(String(128), default="")
    bot_email: Mapped[str] = mapped_column(String(255), default="")
    bot_color: Mapped[str] = mapped_column(String(32), default="GREEN")
    bot_gender: Mapped[str] = mapped_column(String(1), default="")
    bot_public_url: Mapped[str] = mapped_column(String(512), default="")
    bot_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    bot_paused: Mapped[bool] = mapped_column(Boolean, default=False)
    bot_event_offset: Mapped[int | None] = mapped_column(Integer, nullable=True)
    bot_greet_name: Mapped[bool] = mapped_column(Boolean, default=True)
    bot_greet_daypart: Mapped[bool] = mapped_column(Boolean, default=True)
    bot_greeting_note: Mapped[str] = mapped_column(String(400), default="")
    bot_close_notice: Mapped[bool] = mapped_column(Boolean, default=True)
    bot_scripts_json: Mapped[str] = mapped_column(Text, default="")
    bot_token_vault: Mapped[str] = mapped_column(Text, default="")
    bot_event_mode: Mapped[str] = mapped_column(String(16), default="fetch")
    bot_background: Mapped[str] = mapped_column(String(32), default="")
    bot_hidden: Mapped[bool] = mapped_column(Boolean, default=False)
    bot_reactions: Mapped[bool] = mapped_column(Boolean, default=True)
    bot_openline: Mapped[bool] = mapped_column(Boolean, default=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class BitrixBotDialog(Base):
    """Per-chat step: idle, or waiting for the ticket text after the button."""

    __tablename__ = "bitrix_bot_dialogs"

    dialog_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    phase: Mapped[str] = mapped_column(String(16), default="idle")
    keyboard_message_id: Mapped[str] = mapped_column(String(32), default="")
    keyboard_sig: Mapped[str] = mapped_column(String(128), default="")
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class CoraxBot(Base):
    """Bot blueprint from the constructor: dialogs, purpose, optional Bitrix/AI binding."""

    __tablename__ = "corax_bots"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(128), default="")
    purpose: Mapped[str] = mapped_column(String(512), default="")
    channel: Mapped[str] = mapped_column(String(32), default="bitrix24")
    status: Mapped[str] = mapped_column(String(16), default="draft")
    code: Mapped[str] = mapped_column(String(64), default="")
    external_bot_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    bot_token: Mapped[str] = mapped_column(String(64), default="")
    dialogs_json: Mapped[str] = mapped_column(Text, default="")
    ai_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    ai_model: Mapped[str] = mapped_column(String(128), default="")
    ai_system_prompt: Mapped[str] = mapped_column(Text, default="")
    config_json: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class ZabbixConfig(Base):
    """Singleton read-only Zabbix API connection (scope A)."""

    __tablename__ = "zabbix_config"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    base_url: Mapped[str] = mapped_column(String(512), default="")
    api_token: Mapped[str] = mapped_column(String(512), default="")
    verify_tls: Mapped[bool] = mapped_column(Boolean, default=True)
    last_test_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_test_ok: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    last_test_message: Mapped[str] = mapped_column(String(512), default="")
    last_version: Mapped[str] = mapped_column(String(64), default="")
    last_hosts_total: Mapped[int | None] = mapped_column(Integer, nullable=True)
    last_problems_total: Mapped[int | None] = mapped_column(Integer, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class GlpiConfig(Base):
    """Singleton GLPI API connection. Secrets stay on the server."""

    __tablename__ = "glpi_config"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    base_url: Mapped[str] = mapped_column(String(512), default="")
    # v2 = GLPI 11 high-level API (OAuth). legacy = apirest.php App-Token + User-Token.
    api_mode: Mapped[str] = mapped_column(String(16), default="v2")
    grant_type: Mapped[str] = mapped_column(String(32), default="password")
    client_id: Mapped[str] = mapped_column(String(255), default="")
    client_secret: Mapped[str] = mapped_column(String(512), default="")
    username: Mapped[str] = mapped_column(String(255), default="")
    password: Mapped[str] = mapped_column(String(255), default="")
    app_token: Mapped[str] = mapped_column(String(255), default="")
    user_token: Mapped[str] = mapped_column(String(255), default="")
    verify_tls: Mapped[bool] = mapped_column(Boolean, default=True)
    last_test_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_test_ok: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    last_test_message: Mapped[str] = mapped_column(String(512), default="")
    last_version: Mapped[str] = mapped_column(String(64), default="")
    # JSON: user_id, username, display_name, profile, entity — без секретов.
    last_identity_json: Mapped[str] = mapped_column(Text, default="{}")
    # Bitrix bot tickets are created in GLPI under the requester's name.
    mirror_bot_tickets: Mapped[bool] = mapped_column(Boolean, default=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class WakeOnLanConfig(Base):
    """Panel WoL: off by default; only allowlisted computer IDs can be woken."""

    __tablename__ = "wake_on_lan_config"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    # JSON list of computer ids, e.g. [1, 5]. Empty = nobody (even if enabled).
    allowlist_computer_ids_json: Mapped[str] = mapped_column(Text, default="[]")
    # JSON list of user ids allowed to wake (superuser always may). Empty = only superuser.
    wake_user_ids_json: Mapped[str] = mapped_column(Text, default="[]")
    cooldown_seconds: Mapped[int] = mapped_column(Integer, default=0)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class BackupSchedule(Base):
    """One row: when to take a dump and whether the last archive header opened."""

    __tablename__ = "backup_schedule"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    interval_hours: Mapped[int] = mapped_column(Integer, default=24)
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_ok: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    last_message: Mapped[str] = mapped_column(String(255), default="")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class Note(Base):
    """Shared project notes / plans for panel users."""

    __tablename__ = "notes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    title: Mapped[str] = mapped_column(String(255), default="")
    body_html: Mapped[str] = mapped_column(Text, default="")
    owner_user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    plan_start: Mapped[date | None] = mapped_column(Date, nullable=True, index=True)
    plan_end: Mapped[date | None] = mapped_column(Date, nullable=True, index=True)
    # Preset token for calendar day tint: blue|green|amber|rose|violet|slate
    color: Mapped[str | None] = mapped_column(String(16), nullable=True)
    # Optional day mark under the date: dot|flag|star
    mark: Mapped[str | None] = mapped_column(String(16), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class NoteShare(Base):
    __tablename__ = "note_shares"
    __table_args__ = (UniqueConstraint("note_id", "user_id", name="uq_note_shares_note_user"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    note_id: Mapped[int] = mapped_column(ForeignKey("notes.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    can_edit: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class CalendarDayMark(Base):
    """Personal or org calendar ranges/rules: weekends, holidays, paydays."""

    __tablename__ = "calendar_day_marks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    # weekend | holiday | payday
    kind: Mapped[str] = mapped_column(String(16), index=True)
    title: Mapped[str] = mapped_column(String(255), default="")
    # blue | green | amber | rose | violet | slate; null = default by kind
    color: Mapped[str | None] = mapped_column(String(16), nullable=True)
    start_date: Mapped[date] = mapped_column(Date, index=True)
    end_date: Mapped[date] = mapped_column(Date, index=True)
    # private = owner only; shared = visible to all panel users; org = admin-wide
    visibility: Mapped[str] = mapped_column(String(16), default="private", index=True)
    # Empty = every day in [start, end]. Else Mon=0..Sun=6 comma list, e.g. "5,6".
    weekdays: Mapped[str] = mapped_column(String(32), default="", server_default="")
    # Day-of-month 1..31 comma list, e.g. "10,25" for paydays. Takes precedence over weekdays when set.
    month_days: Mapped[str] = mapped_column(String(96), default="", server_default="")
    # JSON list of YYYY-MM-DD excluded from a rule.
    exceptions_json: Mapped[str] = mapped_column(Text, default="[]", server_default="[]")
    owner_user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class TicketHandlerConfig(Base):
    """Singleton admin config for AI ticket handler pipeline."""

    __tablename__ = "ticket_handler_config"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    processor_mode: Mapped[str] = mapped_column(String(16), default="local")  # local | remote
    remote_base_url: Mapped[str] = mapped_column(String(512), default="")
    client_secret: Mapped[str] = mapped_column(String(255), default="")
    llm_provider: Mapped[str] = mapped_column(String(32), default="ollama")  # ollama | lm_studio
    llm_base_url: Mapped[str] = mapped_column(String(512), default="http://127.0.0.1:11434/v1")
    llm_model: Mapped[str] = mapped_column(String(255), default="")
    include_corax_knowledge: Mapped[bool] = mapped_column(Boolean, default=True)
    include_wiki_docs: Mapped[bool] = mapped_column(Boolean, default=True)
    auto_create_ticket: Mapped[bool] = mapped_column(Boolean, default=True)
    default_priority: Mapped[str] = mapped_column(String(32), default="normal")
    default_category: Mapped[str] = mapped_column(String(255), default="")
    default_status: Mapped[str] = mapped_column(String(64), default="new")
    system_prompt: Mapped[str] = mapped_column(Text, default="")
    pipeline_json: Mapped[str] = mapped_column(Text, default="[]")
    employee_tabs_json: Mapped[str] = mapped_column(Text, default="[]")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class TicketHandlerRun(Base):
    """Journal of ticket-handler pipeline executions (for admin charts)."""

    __tablename__ = "ticket_handler_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)
    status: Mapped[str] = mapped_column(String(32), default="ok", index=True)
    latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    hostname: Mapped[str | None] = mapped_column(String(255), nullable=True)
    requester_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    service_request_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("service_requests.id", ondelete="SET NULL"), nullable=True, index=True
    )
    error_detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    meta_json: Mapped[str | None] = mapped_column(Text, nullable=True)


class RiskSnapshot(Base):
    """Periodic fleet-health snapshot for Risk Center history."""

    __tablename__ = "risk_snapshots"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)
    fleet_health_score: Mapped[int] = mapped_column(Integer)
    average_risk_score: Mapped[float] = mapped_column(Float, default=0)
    computers_total: Mapped[int] = mapped_column(Integer, default=0)
    computers_critical: Mapped[int] = mapped_column(Integer, default=0)
    computers_high: Mapped[int] = mapped_column(Integer, default=0)
    computers_medium: Mapped[int] = mapped_column(Integer, default=0)
    computers_healthy: Mapped[int] = mapped_column(Integer, default=0)
    findings_open: Mapped[int] = mapped_column(Integer, default=0)


class AgentPairing(Base):
    """LAN installer identity. A token is issued only after an admin approves the PC."""

    __tablename__ = "agent_pairings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    public_id: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    hostname: Mapped[str] = mapped_column(String(255), default="")
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)
    token_once: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class ServerAuditHost(Base):
    """Linux host enrolled for live server audit (temperature, load, charts)."""

    __tablename__ = "server_audit_hosts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    hostname: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    label: Mapped[str | None] = mapped_column(String(255), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    interval_minutes: Mapped[int] = mapped_column(Integer, default=15, server_default="15")
    interval_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    collect_requested: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    journal_mode: Mapped[str] = mapped_column(String(16), default="errors", server_default="errors")
    journal_lines: Mapped[int] = mapped_column(Integer, default=20, server_default="20")
    retain_days: Mapped[int] = mapped_column(Integer, default=14, server_default="14")
    computer_id: Mapped[int | None] = mapped_column(
        ForeignKey("computers.id", ondelete="SET NULL"), nullable=True, index=True
    )
    os_summary: Mapped[str | None] = mapped_column(String(255), nullable=True)
    latest_cpu_temp_c: Mapped[float | None] = mapped_column(Float, nullable=True)
    latest_gpu_temp_c: Mapped[float | None] = mapped_column(Float, nullable=True)
    latest_cpu_percent: Mapped[float | None] = mapped_column(Float, nullable=True)
    latest_mem_percent: Mapped[float | None] = mapped_column(Float, nullable=True)
    latest_disk_percent: Mapped[float | None] = mapped_column(Float, nullable=True)
    latest_load_1: Mapped[float | None] = mapped_column(Float, nullable=True)
    last_sample_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    samples: Mapped[list["ServerAuditSample"]] = relationship(
        "ServerAuditSample", back_populates="host", cascade="all, delete-orphan"
    )


class ServerAuditSample(Base):
    """One telemetry point from the Linux agent."""

    __tablename__ = "server_audit_samples"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    host_id: Mapped[int] = mapped_column(
        ForeignKey("server_audit_hosts.id", ondelete="CASCADE"), index=True
    )
    collected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    cpu_temp_c: Mapped[float | None] = mapped_column(Float, nullable=True)
    gpu_temp_c: Mapped[float | None] = mapped_column(Float, nullable=True)
    cpu_used_percent: Mapped[float | None] = mapped_column(Float, nullable=True)
    load_1: Mapped[float | None] = mapped_column(Float, nullable=True)
    mem_used_percent: Mapped[float | None] = mapped_column(Float, nullable=True)
    swap_used_percent: Mapped[float | None] = mapped_column(Float, nullable=True)
    disk_used_percent: Mapped[float | None] = mapped_column(Float, nullable=True)
    net_rx_bps: Mapped[float | None] = mapped_column(Float, nullable=True)
    net_tx_bps: Mapped[float | None] = mapped_column(Float, nullable=True)
    uptime_sec: Mapped[int | None] = mapped_column(Integer, nullable=True)
    payload_json: Mapped[str | None] = mapped_column(Text, nullable=True)

    host: Mapped["ServerAuditHost"] = relationship("ServerAuditHost", back_populates="samples")


class ServerAuditJob(Base):
    """One allowlisted action for a Linux host. The agent pulls it; nothing is a shell."""

    __tablename__ = "server_audit_jobs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    host_id: Mapped[int] = mapped_column(
        ForeignKey("server_audit_hosts.id", ondelete="CASCADE"), index=True
    )
    requested_by_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    action: Mapped[str] = mapped_column(String(16))
    target: Mapped[str] = mapped_column(String(255))
    body: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)
    exit_code: Mapped[int | None] = mapped_column(Integer, nullable=True)
    output: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    leased_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class LlmClusterNode(Base):
    """One audit host that participates in llama.cpp inference."""

    __tablename__ = "llm_cluster_nodes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    host_id: Mapped[int] = mapped_column(
        ForeignKey("server_audit_hosts.id", ondelete="CASCADE"), unique=True, index=True
    )
    role: Mapped[str] = mapped_column(String(16), default="worker")
    metrics_url: Mapped[str | None] = mapped_column(String(300), nullable=True)
    chat_base_url: Mapped[str | None] = mapped_column(String(300), nullable=True)
    rpc_ports: Mapped[str] = mapped_column(String(128), default="50052,50053")
    model_dir: Mapped[str] = mapped_column(String(255), default="/models")
    latest_model: Mapped[str | None] = mapped_column(String(512), nullable=True)
    latest_layers_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    latest_rpc_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    agent_llm_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    latest_models_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    latest_apply_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    latest_metrics_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    latest_metrics_ok: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class LlmMetricSample(Base):
    """One scrape of llama-server Prometheus metrics."""

    __tablename__ = "llm_metric_samples"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    node_id: Mapped[int] = mapped_column(
        ForeignKey("llm_cluster_nodes.id", ondelete="CASCADE"), index=True
    )
    collected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    prompt_tokens_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    predicted_tokens_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    tokens_predicted_total: Mapped[float | None] = mapped_column(Float, nullable=True)
    prompt_tokens_total: Mapped[float | None] = mapped_column(Float, nullable=True)


class LlmGpuSample(Base):
    """One GPU on one audit host. Collected by the agent, stored by the API."""

    __tablename__ = "llm_gpu_samples"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    host_id: Mapped[int] = mapped_column(
        ForeignKey("server_audit_hosts.id", ondelete="CASCADE"), index=True
    )
    collected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    gpu_index: Mapped[int] = mapped_column(Integer, default=0)
    name: Mapped[str] = mapped_column(String(80), default="")
    util_percent: Mapped[float | None] = mapped_column(Float, nullable=True)
    mem_used_mb: Mapped[float | None] = mapped_column(Float, nullable=True)
    mem_total_mb: Mapped[float | None] = mapped_column(Float, nullable=True)
    temp_c: Mapped[float | None] = mapped_column(Float, nullable=True)
    power_w: Mapped[float | None] = mapped_column(Float, nullable=True)


class LlmControlAudit(Base):
    """Who started or stopped llama-server / rpc-server, and with which parameters."""

    __tablename__ = "llm_control_audit"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    username: Mapped[str] = mapped_column(String(64), default="")
    host_id: Mapped[int | None] = mapped_column(
        ForeignKey("server_audit_hosts.id", ondelete="SET NULL"), nullable=True, index=True
    )
    node_id: Mapped[int | None] = mapped_column(
        ForeignKey("llm_cluster_nodes.id", ondelete="SET NULL"), nullable=True, index=True
    )
    action: Mapped[str] = mapped_column(String(32))
    target: Mapped[str] = mapped_column(String(255), default="")
    params_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    job_id: Mapped[int | None] = mapped_column(
        ForeignKey("server_audit_jobs.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AiEndpoint(Base):
    """Named OpenAI-compatible AI server (Ollama / LM Studio / remote API)."""

    __tablename__ = "ai_endpoints"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    key: Mapped[str] = mapped_column(String(16), unique=True, index=True)
    label: Mapped[str] = mapped_column(String(64), default="", server_default="")
    base_url: Mapped[str] = mapped_column(String(512), nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class AiRole(Base):
    """Per-purpose AI binding: chat, embed, tickets, bitrix_bot."""

    __tablename__ = "ai_roles"

    purpose: Mapped[str] = mapped_column(String(32), primary_key=True)
    endpoint_key: Mapped[str] = mapped_column(String(16), default="", server_default="")
    model: Mapped[str] = mapped_column(String(255), default="", server_default="")
    system_prompt: Mapped[str] = mapped_column(Text, default="", server_default="")
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    extras_json: Mapped[str] = mapped_column(Text, default="{}", server_default="{}")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class RiskFindingAck(Base):
    """Operator acknowledgement or ignore for a deterministic finding id."""

    __tablename__ = "risk_finding_acks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    finding_id: Mapped[str] = mapped_column(String(128), unique=True, index=True)
    computer_id: Mapped[int | None] = mapped_column(
        ForeignKey("computers.id", ondelete="CASCADE"), nullable=True, index=True
    )
    status: Mapped[str] = mapped_column(String(16), default="acknowledged")
    note: Mapped[str | None] = mapped_column(String(500), nullable=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
