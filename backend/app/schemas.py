from datetime import date, datetime, timezone

import re

from typing import Any, Literal

from pydantic import BaseModel, Field, field_serializer, field_validator, model_validator

from app.text_sanitize import deep_strip_nul


class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"


_AVATAR_DATA_RE = re.compile(
    r"^data:image/(jpeg|jpg|png|webp);base64,[A-Za-z0-9+/=\s]+$",
    re.IGNORECASE,
)
_AVATAR_DATA_MAX_LEN = 350_000


class UserBase(BaseModel):
    username: str = Field(min_length=2, max_length=64)
    email: str | None = None
    full_name: str | None = None
    avatar_data: str | None = None


class UserProfilePatch(BaseModel):
    username: str | None = Field(default=None, min_length=2, max_length=64)
    full_name: str | None = None
    email: str | None = None
    avatar_data: str | None = None

    @field_validator("avatar_data")
    @classmethod
    def _avatar_data(cls, v: str | None) -> str | None:
        if v is None:
            return None
        s = v.strip()
        if not s:
            return None
        if len(s) > _AVATAR_DATA_MAX_LEN:
            raise ValueError("avatar_data too large")
        compact = re.sub(r"\s+", "", s)
        if not _AVATAR_DATA_RE.match(compact):
            raise ValueError("avatar_data must be a JPEG/PNG/WebP data URL")
        return compact


class UserServiceAccountPatch(UserProfilePatch):
    password: str | None = Field(default=None, min_length=6, max_length=128)
    linked_directory_user_id: int | None = None
    remote_assist_mode: str | None = Field(default=None, pattern="^(all|allow|deny)$")
    remote_assist_tag_ids: list[int] | None = None
    remote_assist_computer_ids: list[int] | None = None


class UserCreate(UserBase):
    password: str = Field(min_length=6, max_length=128)
    is_superuser: bool = False
    role: str = Field(default="observer", pattern="^(observer|editor|llm-operator)$")
    linked_directory_user_id: int | None = None


class UserOut(UserBase):
    id: int
    is_active: bool
    is_superuser: bool
    is_ldap: bool
    role: str
    created_at: datetime
    linked_directory_user_id: int | None = None
    linked_directory_username: str | None = None
    linked_directory_full_name: str | None = None
    must_change_password: bool = False
    remote_assist_mode: str = "all"
    remote_assist_tag_ids: list[int] = Field(default_factory=list)
    remote_assist_computer_ids: list[int] = Field(default_factory=list)

    model_config = {"from_attributes": True}


class UserDirectoryItem(BaseModel):
    id: int
    username: str
    full_name: str | None = None
    is_ldap: bool = False
    role: str = "directory"
    linked_from_user_id: int | None = None


_TAG_COLOR_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")


def normalize_tag_color(v: str | None) -> str | None:
    if v is None or (isinstance(v, str) and not v.strip()):
        return None
    s = v.strip()
    if not _TAG_COLOR_RE.match(s):
        raise ValueError("Цвет: формат #RRGGBB")
    return s.lower()


class TagBrief(BaseModel):
    id: int
    name: str
    color: str | None = None

    model_config = {"from_attributes": True}


class TagCreate(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    color: str | None = Field(None, description="#RRGGBB")

    @field_validator("color", mode="before")
    @classmethod
    def _color(cls, v):
        if v is None or v == "":
            return None
        return normalize_tag_color(str(v))


class TagUpdate(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=64)
    color: str | None = Field(None, description="#RRGGBB; null в JSON сбрасывает цвет")

    @field_validator("color", mode="before")
    @classmethod
    def _color_patch(cls, v):
        if v is None:
            return None
        if isinstance(v, str) and not v.strip():
            return None
        return normalize_tag_color(str(v))


class TagOut(TagBrief):
    pass


class RequestCategoryTreeNodeOut(BaseModel):
    id: int
    parent_id: int | None = None
    name: str
    path: str
    sort_order: int = 0
    children: list["RequestCategoryTreeNodeOut"] = Field(default_factory=list)


class RequestCategoryCreate(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    parent_id: int | None = None


class RequestCategoryUpdate(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=128)
    parent_id: int | None = None
    sort_order: int | None = None


class SoftwareItem(BaseModel):
    name: str
    version: str | None = None


class PeripheralItem(BaseModel):
    """Устройства из PnP (классы Keyboard, Mouse, Monitor и т.д.)."""

    kind: str = Field(max_length=32)
    name: str = Field(max_length=512)


class AgentPrinterItem(BaseModel):
    """Очереди печати Windows (Win32_Printer)."""

    name: str = Field(max_length=512)
    driver_name: str | None = Field(default=None, max_length=512)
    port_name: str | None = Field(default=None, max_length=512)
    shared: bool = False
    is_default: bool = False
    is_network: bool | None = None
    ip_address: str | None = Field(default=None, max_length=64)
    status_code: int | None = None
    status_label: str | None = Field(default=None, max_length=64)
    work_offline: bool | None = None


class AgentInventoryReport(BaseModel):
    hostname: str
    serial_number: str | None = None
    mac_primary: str | None = None
    cpu: str | None = None
    ram_gb: float | None = None
    os_name: str | None = None
    os_version: str | None = None
    manufacturer: str | None = None
    model: str | None = None
    location: str | None = None
    gpu_name: str | None = None
    memory_used_percent: int | None = None
    motherboard_manufacturer: str | None = None
    motherboard_product: str | None = None
    disks: list["DiskVolume"] = []
    software: list[SoftwareItem] = []
    peripherals: list[PeripheralItem] = []
    printers: list[AgentPrinterItem] = []
    extended: dict[str, Any] | None = None
    agent_version: str | None = Field(default=None, max_length=32)

    @model_validator(mode="before")
    @classmethod
    def strip_nul_bytes(cls, data: Any) -> Any:
        return deep_strip_nul(data)


class DiskVolume(BaseModel):
    mount: str
    label: str | None = None
    total_gb: float | None = None
    used_percent: int | None = None
    free_gb: float | None = None


class ComputerOut(BaseModel):
    id: int
    hostname: str
    serial_number: str | None
    mac_primary: str | None
    ip_address: str | None = None
    ping_status: str | None = None  # online | offline | unknown
    last_ping_at: datetime | None = None
    cpu: str | None
    ram_gb: float | None
    os_name: str | None
    os_version: str | None
    manufacturer: str | None
    model: str | None
    location: str | None = None
    gpu_name: str | None = None
    memory_used_percent: int | None = None
    motherboard_manufacturer: str | None = None
    motherboard_product: str | None = None
    disks: list[DiskVolume] = []
    last_report_at: datetime | None
    agent_version: str | None = None
    notes: str | None
    assigned_user_id: int | None
    software_count: int = 0
    peripheral_count: int = 0
    tags: list[TagBrief] = []

    model_config = {"from_attributes": True}

    @field_serializer("last_report_at", "last_ping_at")
    def _ser_computer_dt(self, v: datetime | None):
        # SQLite often drops tzinfo even with timezone=True.
        # Treat naive timestamps as UTC to prevent a visible shift in UI.
        if v is None:
            return None
        if v.tzinfo is None:
            v = v.replace(tzinfo=timezone.utc)
        iso = v.isoformat()
        return iso.replace("+00:00", "Z")


class ComputerMapItem(BaseModel):
    """Lean row for building map / bind pickers (no raw payload or counts)."""

    id: int
    hostname: str
    serial_number: str | None = None
    mac_primary: str | None = None
    cpu: str | None = None
    manufacturer: str | None = None
    model: str | None = None
    os_name: str | None = None
    ram_gb: float | None = None
    ip_address: str | None = None
    ping_status: str | None = None
    last_ping_at: datetime | None = None
    tags: list[TagBrief] = []

    @field_serializer("last_ping_at")
    def _ser_map_dt(self, v: datetime | None):
        if v is None:
            return None
        if v.tzinfo is None:
            v = v.replace(tzinfo=timezone.utc)
        return v.isoformat().replace("+00:00", "Z")


class ComputerDetail(ComputerOut):
    software: list[SoftwareItem] = []
    peripherals: list[PeripheralItem] = []
    agent_extended: dict[str, Any] | None = None


class ComputerUpdate(BaseModel):
    notes: str | None = None
    location: str | None = None
    assigned_user_id: int | None = None
    tag_ids: list[int] | None = None


class DashboardNameCount(BaseModel):
    name: str
    count: int


class DashboardRamBucket(BaseModel):
    label: str
    count: int


class DashboardPeripheralKind(BaseModel):
    kind: str
    label: str
    pc_count: int


class DashboardTimePoint(BaseModel):
    """Bucket on the closed-tickets timeline (ISO date = period start)."""

    date: str
    count: int
    cumulative: int = 0


class DashboardNavBadges(BaseModel):
    """Lightweight sidebar counts — not the full dashboard summary."""

    computers_total: int
    software_unique_titles: int
    service_requests_active: int = 0
    snmp_printers_total: int = 0
    notes_total: int = 0


class DashboardSummary(BaseModel):
    computers_total: int
    computers_online: int = 0
    computers_offline: int = 0
    computers_unknown: int = 0
    software_installations_total: int
    software_unique_titles: int
    tags_in_directory: int
    snmp_printers_total: int = 0
    service_requests_total: int = 0
    service_requests_active: int = 0
    service_requests_overdue: int = 0
    # Share of closed-with-plan tickets where closed_at <= planned_close_at (0–100).
    service_requests_on_time_pct: int | None = None
    service_requests_avg_close_hours: float | None = None
    service_requests_by_status: list[DashboardNameCount] = []
    # Closed tickets over time (auto day/week/month buckets).
    service_requests_closed_granularity: str = "day"
    service_requests_closed_series: list[DashboardTimePoint] = []
    by_os: list[DashboardNameCount]
    by_manufacturer: list[DashboardNameCount]
    by_system_model: list[DashboardNameCount]
    ram_buckets: list[DashboardRamBucket]
    top_cpu: list[DashboardNameCount]
    top_software: list[DashboardNameCount]
    browsers: list[DashboardNameCount] = []
    office_suites: list[DashboardNameCount] = []
    top_monitors: list[DashboardNameCount] = []
    peripheral_kinds: list[DashboardPeripheralKind]
    top_peripherals: list[DashboardNameCount]
    top_disk_devices: list["DashboardDiskDeviceRank"] = []
    physical_disks_total: int = 0
    physical_disks_by_media: list[DashboardNameCount] = []
    physical_disks_by_size: list[DashboardRamBucket] = []
    physical_disks_by_variant: list[DashboardNameCount] = []
    upcoming_notes: list["DashboardUpcomingNote"] = []
    notes_total: int = 0


class DashboardUpcomingNote(BaseModel):
    id: int
    title: str
    plan_start: date | None = None
    plan_end: date | None = None
    owner_username: str | None = None


NoteColor = Literal["blue", "green", "amber", "rose", "violet", "slate"]
NoteMark = Literal["dot", "flag", "star"]


class DashboardCalendarItem(BaseModel):
    id: int
    kind: Literal["plan", "request"]
    title: str
    start_date: date
    end_date: date | None = None
    color: NoteColor | None = None
    mark: NoteMark | None = None


class DashboardDiskDeviceRank(BaseModel):
    hostname: str
    avg_used_percent: float
    volume_count: int


class DashboardSegmentComputer(BaseModel):
    id: int
    hostname: str
    os_name: str | None = None
    os_version: str | None = None
    os_summary: str | None = None
    ram_gb: float | None = None
    cpu: str | None = None
    manufacturer: str | None = None
    model: str | None = None
    location: str | None = None
    assigned_user_name: str | None = None
    volumes_summary: str | None = None
    physical_disks_summary: str | None = None


class DashboardSegmentComputers(BaseModel):
    kind: str
    name: str
    chart_title: str | None = None
    total: int
    items: list[DashboardSegmentComputer]


class SoftwareInstallHosts(BaseModel):
    name: str
    hostnames: list[str]
    total: int = 0
    items: list[DashboardSegmentComputer] = []


class CatalogFilterItem(BaseModel):
    kind: str
    name: str = Field(..., min_length=1, max_length=512)


class CatalogFilterHostsRequest(BaseModel):
    filters: list[CatalogFilterItem] = Field(..., min_length=1, max_length=12)
    limit: int = Field(500, ge=1, le=1000)


class CatalogFilterHostsResponse(BaseModel):
    filters: list[CatalogFilterItem]
    total: int
    hostnames: list[str]
    items: list[DashboardSegmentComputer] = []


class ServiceRequestCreate(BaseModel):
    title: str = Field(min_length=1, max_length=255)
    description: str | None = None
    status: str = "open"
    priority: str = "normal"
    requester_name: str | None = None
    category: str | None = None
    location: str | None = None
    computer_id: int | None = None
    assignee_ids: list[int] = []
    opened_at: datetime | None = None
    planned_close_at: datetime | None = None
    closed_at: datetime | None = None


class ServiceRequestPatch(BaseModel):
    title: str | None = None
    description: str | None = None
    status: str | None = None
    priority: str | None = None
    requester_name: str | None = None
    category: str | None = None
    location: str | None = None
    computer_id: int | None = None
    assignee_ids: list[int] | None = None
    opened_at: datetime | None = None
    planned_close_at: datetime | None = None
    closed_at: datetime | None = None


class ServiceRequestOut(BaseModel):
    id: int
    ticket_no: int | None = None
    glpi_id: int | None = None
    title: str
    description: str | None
    status: str
    priority: str
    glpi_status: str | None = None
    glpi_priority: str | None = None
    glpi_updated_at: datetime | None = None
    external_source: str | None = None
    external_id: str | None = None
    external_url: str | None = None
    requester_name: str | None = None
    category: str | None = None
    location: str | None = None
    ai_title_suggestion: str | None = None
    ai_enriched_at: datetime | None = None
    created_by_id: int
    created_by_username: str
    assignee_ids: list[int] = []
    assignee_usernames: list[str] = []
    computer_id: int | None = None
    computer_hostname: str | None = None
    created_at: datetime
    updated_at: datetime
    opened_at: datetime | None = None
    planned_close_at: datetime | None = None
    closed_at: datetime | None = None

    @field_serializer(
        "created_at",
        "updated_at",
        "glpi_updated_at",
        "opened_at",
        "planned_close_at",
        "closed_at",
        "ai_enriched_at",
    )
    def _ser_dt(self, v: datetime | None):
        # SQLite may return naive datetimes even for timezone-aware columns.
        # Treat naive values as UTC so UI does not show shifted hours.
        if v is None:
            return None
        if v.tzinfo is None:
            v = v.replace(tzinfo=timezone.utc)
        return v.isoformat().replace("+00:00", "Z")


class ServiceRequestListResponse(BaseModel):
    items: list[ServiceRequestOut]
    total: int
    # Unfiltered counters for the create form. The list itself stays on `total`.
    active: int = 0
    all_total: int = 0


class ServiceRequestTemplateCreate(BaseModel):
    title: str = Field(min_length=1, max_length=255)
    description: str | None = None
    status: str = "open"
    priority: str = "normal"
    requester_name: str | None = None
    category: str | None = None
    computer_id: int | None = None
    assignee_ids: list[int] = []
    opened_at: datetime | None = None
    planned_close_at: datetime | None = None
    closed_at: datetime | None = None


class ServiceRequestTemplatePatch(BaseModel):
    title: str | None = None
    description: str | None = None
    status: str | None = None
    priority: str | None = None
    requester_name: str | None = None
    category: str | None = None
    computer_id: int | None = None
    assignee_ids: list[int] | None = None
    opened_at: datetime | None = None
    planned_close_at: datetime | None = None
    closed_at: datetime | None = None


class ServiceRequestTemplateOut(BaseModel):
    id: int
    title: str
    description: str | None
    status: str
    priority: str
    requester_name: str | None = None
    category: str | None = None
    computer_id: int | None = None
    assignee_ids: list[int] = []
    assignee_usernames: list[str] = []
    opened_at: datetime | None = None
    planned_close_at: datetime | None = None
    closed_at: datetime | None = None
    created_by_id: int
    created_by_username: str
    created_at: datetime
    updated_at: datetime

    @field_serializer(
        "created_at",
        "updated_at",
        "opened_at",
        "planned_close_at",
        "closed_at",
    )
    def _ser_dt(self, v: datetime | None):
        if v is None:
            return None
        if v.tzinfo is None:
            v = v.replace(tzinfo=timezone.utc)
        return v.isoformat().replace("+00:00", "Z")


class ServiceRequestTemplateListResponse(BaseModel):
    items: list[ServiceRequestTemplateOut]
    total: int


class AgentTokenOut(BaseModel):
    id: int
    public_id_prefix: str
    label: str | None
    allowed_hostname: str | None
    created_at: datetime
    revoked_at: datetime | None
    last_used_at: datetime | None

    model_config = {"from_attributes": True}


class AgentTokenCreate(BaseModel):
    label: str | None = None
    allowed_hostname: str | None = None


class AgentTokenCreated(AgentTokenOut):
    token: str


class AgentBundleModules(BaseModel):
    patches: bool = True
    network: bool = True
    domain_sessions: bool = True
    bitlocker: bool = True
    tpm_secureboot: bool = True
    antivirus: bool = True
    startup: bool = True
    services: bool = True
    storage_health: bool = True
    battery: bool = True
    windows_features: bool = True
    office: bool = True
    usb_history: bool = True
    docker_wsl: bool = True
    server_audit: bool = True


class AgentCollectModules(BaseModel):
    patches: bool = True
    network: bool = True
    domain_sessions: bool = True
    bitlocker: bool = True
    tpm_secureboot: bool = True
    antivirus: bool = True
    startup: bool = True
    services: bool = True
    storage_health: bool = True
    battery: bool = True
    windows_features: bool = False
    office: bool = True
    usb_history: bool = True
    docker_wsl: bool = True


class AgentCollectPolicyOut(BaseModel):
    mode: str
    time_hhmm: str
    weekday: int
    timezone: str
    generation: int
    last_reason: str
    poll_minutes: int
    helpdesk_shortcut: bool = False
    modules: dict[str, bool] | None = None


class AgentCollectPolicyUpdate(BaseModel):
    mode: str = Field(default="on_demand", pattern="^(on_demand|daily|weekly)$")
    time_hhmm: str = Field(default="09:00", max_length=8)
    weekday: int = Field(default=0, ge=0, le=6)
    timezone: str = Field(default="Europe/Moscow", max_length=64)
    poll_minutes: int = Field(default=5, ge=1, le=60)
    helpdesk_shortcut: bool = False
    modules: AgentCollectModules | None = None


class AgentCollectNowIn(BaseModel):
    hostname: str | None = Field(default=None, max_length=255)


class AgentCollectHoldOut(BaseModel):
    fleet: bool = False
    hosts: list[str] = Field(default_factory=list)


class AgentCollectHoldUpdate(BaseModel):
    fleet: bool | None = None
    pause: list[str] = Field(default_factory=list, max_length=100)
    resume: list[str] = Field(default_factory=list, max_length=100)
    resume_all: bool = False


class AgentBundleSchedule(BaseModel):
    enabled: bool = False
    mode: str = Field(default="WEEKLY", pattern="^(DAILY|WEEKLY|MONTHLY)$")
    time: str = Field(default="09:00", max_length=8)
    weekday: str = Field(default="MON", pattern="^(MON|TUE|WED|THU|FRI|SAT|SUN)$")
    task_name: str = Field(default="CORAX-Agent-v3", max_length=128)


class AgentBundleLanIpOut(BaseModel):
    ip: str | None = None
    candidates: list[str] = []


class AgentBundleCreate(BaseModel):
    server_url: str = Field(default="", max_length=512)
    target: str = Field(default="windows", pattern="^(windows|linux|cpp|win10)$")
    profile: str = Field(default="full", pattern="^(full|custom|basic|standard)$")
    modules: AgentBundleModules | None = None
    create_token: bool = False
    token_label: str | None = Field(default=None, max_length=128)
    allowed_hostname: str | None = Field(default=None, max_length=128)
    existing_token: str | None = Field(default=None, max_length=512)
    schedule: AgentBundleSchedule | None = None
    audit_interval_seconds: int | None = None

    @field_validator("audit_interval_seconds")
    @classmethod
    def _audit_interval(cls, value: int | None) -> int | None:
        if value is None:
            return None
        allowed = {0, 15, 30, 60, 300, 900, 1800, 3600, 10800, 21600, 43200, 86400}
        if int(value) not in allowed:
            raise ValueError("Недопустимый интервал аудита")
        return int(value)

    @model_validator(mode="after")
    def server_url_required(self):
        if len((self.server_url or "").strip()) < 8:
            raise ValueError("Укажите server_url")
        return self


class LinuxSshInstallIn(AgentBundleCreate):
    ssh_host: str = Field(min_length=1, max_length=255)
    ssh_port: int = Field(default=22, ge=1, le=65535)
    ssh_user: str = Field(default="root", min_length=1, max_length=32)
    ssh_password: str = Field(min_length=1, max_length=256)


class WindowsWinrmInstallIn(AgentBundleCreate):
    method: str = Field(default="winrm", pattern="^(winrm|smb)$")
    scope: str = Field(default="one", pattern="^(one|selected|all)$")
    computer_ids: list[int] = Field(default_factory=list, max_length=15)
    winrm_host: str = Field(default="", max_length=255)
    winrm_port: int = Field(default=5985, ge=1, le=65535)
    winrm_user: str = Field(min_length=1, max_length=128)
    winrm_password: str = Field(min_length=1, max_length=256)

    @model_validator(mode="after")
    def install_scope(self):
        if self.scope == "one":
            if not (self.winrm_host or "").strip():
                raise ValueError("Нужен адрес компьютера")
            if self.computer_ids:
                raise ValueError("Список компьютеров только для выбранных")
        elif self.scope == "selected":
            if not self.computer_ids:
                raise ValueError("Выберите компьютеры")
        elif self.computer_ids:
            raise ValueError("Список компьютеров только для выбранных")
        return self


class LdapConfigOut(BaseModel):
    enabled: bool
    allow_anonymous: bool
    uri: str
    bind_dn: str
    bind_password_set: bool
    user_search_base: str
    user_filter: str
    username_attr: str
    display_name_attr: str
    email_attr: str
    sync_limit: int


class LdapConfigUpdate(BaseModel):
    enabled: bool | None = None
    allow_anonymous: bool | None = None
    uri: str | None = None
    bind_dn: str | None = None
    bind_password: str | None = Field(
        default=None,
        description="Если null — не менять. Если пустая строка — сбросить пароль.",
    )
    user_search_base: str | None = None
    user_filter: str | None = None
    username_attr: str | None = None
    display_name_attr: str | None = None
    email_attr: str | None = None
    sync_limit: int | None = None


class Bitrix24ConfigOut(BaseModel):
    enabled: bool
    incoming_secret: str
    default_priority: str
    default_category: str


class Bitrix24ConfigUpdate(BaseModel):
    enabled: bool | None = None
    incoming_secret: str | None = None
    default_priority: str | None = None
    default_category: str | None = None


class ZabbixConfigOut(BaseModel):
    enabled: bool
    base_url: str
    api_token_set: bool
    verify_tls: bool
    last_test_at: datetime | None = None
    last_test_ok: bool | None = None
    last_test_message: str = ""
    last_version: str = ""
    last_hosts_total: int | None = None
    last_problems_total: int | None = None


class ZabbixConfigUpdate(BaseModel):
    enabled: bool | None = None
    base_url: str | None = Field(default=None, max_length=512)
    api_token: str | None = Field(default=None, max_length=512)
    verify_tls: bool | None = None


class ZabbixTestResponse(BaseModel):
    ok: bool
    message: str
    version: str | None = None
    hosts_total: int | None = None
    problems_total: int | None = None
    api_url: str | None = None
    auth_mode: str | None = None
    scheme: str | None = None
    sample_hosts: list[str] = []
    sample_problems: list[str] = []


class GlpiIdentityOut(BaseModel):
    user_id: int | None = None
    username: str | None = None
    display_name: str | None = None
    profile: str | None = None
    entity: str | None = None


class GlpiConfigOut(BaseModel):
    enabled: bool
    base_url: str
    api_mode: str
    grant_type: str
    client_id: str
    client_secret_set: bool
    username: str
    password_set: bool
    app_token_set: bool
    user_token_set: bool
    verify_tls: bool
    last_test_at: datetime | None = None
    last_test_ok: bool | None = None
    last_test_message: str = ""
    last_version: str = ""
    identity: GlpiIdentityOut | None = None
    mirror_bot_tickets: bool = False


class GlpiConfigUpdate(BaseModel):
    enabled: bool | None = None
    base_url: str | None = Field(default=None, max_length=512)
    api_mode: str | None = Field(default=None, max_length=16)
    grant_type: str | None = Field(default=None, max_length=32)
    client_id: str | None = Field(default=None, max_length=255)
    client_secret: str | None = Field(default=None, max_length=512)
    username: str | None = Field(default=None, max_length=255)
    password: str | None = Field(default=None, max_length=255)
    app_token: str | None = Field(default=None, max_length=255)
    user_token: str | None = Field(default=None, max_length=255)
    verify_tls: bool | None = None
    mirror_bot_tickets: bool | None = None


class GlpiTestResponse(BaseModel):
    ok: bool
    message: str
    version: str | None = None
    api_mode: str | None = None
    tickets_visible: int | None = None
    identity: GlpiIdentityOut | None = None


class GlpiTestTicketIn(BaseModel):
    title: str = Field(default="CORAX — тестовая заявка", max_length=255)
    content: str = Field(
        default="Тестовая заявка из панели CORAX. Можно закрыть или удалить в GLPI.",
        max_length=8000,
    )


class GlpiTestTicketOut(BaseModel):
    ok: bool
    message: str
    glpi_id: int | None = None
    url: str | None = None
    identity: GlpiIdentityOut | None = None
    version: str | None = None
    api_mode: str | None = None


class GlpiTicketSyncIn(BaseModel):
    limit: int = Field(default=200, ge=1, le=2000)
    request_ids: list[int] | None = Field(default=None, max_length=2000)
    # recent = последние N; new_only = без glpi_id (только CREATE);
    # linked_only = уже связанные (только UPDATE); selected = явный список id CORAX (CREATE);
    # selected_update = явный список id CORAX (UPDATE по glpi_id или CORAX#id в названии);
    # test_one = одна свежая заявка без связи (безопасная проверка выгрузки).
    mode: str = Field(
        default="force_create",
        pattern="^(recent|new_only|linked_only|selected|selected_update|test_one|force_create)$",
    )
    # None — все поля. Пустой список — только тема.
    # content, status, priority, requester, assignee, category, opened_at.
    fields: list[str] | None = None
    glpi_ids: list[int] | None = Field(default=None, max_length=2000)

    @field_validator("fields")
    @classmethod
    def _known_ticket_fields(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        allowed = {"content", "status", "priority", "requester", "assignee", "category", "opened_at"}
        cleaned: list[str] = []
        for item in value:
            name = (item or "").strip()
            if name not in allowed:
                raise ValueError(f"Неизвестное поле переноса: {name}")
            if name not in cleaned:
                cleaned.append(name)
        return cleaned


class GlpiTicketSyncOut(BaseModel):
    created: int = 0
    updated: int = 0
    skipped: int = 0
    failed: int = 0
    message: str = ""
    errors: list[str] = Field(default_factory=list)


class GlpiRemoteTicketOut(BaseModel):
    """Заявка GLPI до записи в CORAX — чтобы выбрать, что забирать."""

    glpi_id: int
    title: str
    content: str | None = None
    status: str
    priority: str
    status_label: str | None = None
    priority_label: str | None = None
    requester: str | None = None
    category: str | None = None
    location: str | None = None
    opened_at: datetime | None = None
    url: str | None = None
    corax_id: int | None = None


class GlpiRemoteTicketsOut(BaseModel):
    items: list[GlpiRemoteTicketOut] = Field(default_factory=list)


class GlpiTicketCheckIn(BaseModel):
    """Проверка без записи: id заявок CORAX и/или id заявок в GLPI."""

    request_ids: list[int] | None = Field(default=None, max_length=50)
    glpi_ids: list[int] | None = Field(default=None, max_length=50)


class GlpiTicketCheckItem(BaseModel):
    corax_id: int | None = None
    stored_glpi_id: int | None = None
    stored_state: str = "none"
    marker_glpi_id: int | None = None
    title_glpi_id: int | None = None
    suggestion: str
    remote_title: str | None = None
    remote_status: str | None = None
    url: str | None = None
    detail: str | None = None


class GlpiTicketCheckOut(BaseModel):
    items: list[GlpiTicketCheckItem] = Field(default_factory=list)


class GlpiTicketLinkItem(BaseModel):
    """Переписать связь заявки CORAX ↔ id заявки в GLPI.

    glpi_id=null снимает связь (следующая выгрузка пойдёт как CREATE).
    glpi_id=число подставляет другой id (если такой есть в GLPI — будет UPDATE).
    """

    request_id: int = Field(ge=1)
    glpi_id: int | None = Field(default=None, ge=1)


class GlpiTicketLinksIn(BaseModel):
    items: list[GlpiTicketLinkItem] = Field(min_length=1, max_length=2000)


class GlpiTicketLinksOut(BaseModel):
    updated: int = 0
    cleared: int = 0
    skipped: int = 0
    message: str = ""
    errors: list[str] = Field(default_factory=list)


class GlpiAssetSyncIn(BaseModel):
    limit: int = Field(default=200, ge=1, le=2000)
    # all = ПК в пределах лимита; selected = явный список id CORAX.
    mode: str = Field(default="all", pattern="^(all|selected)$")
    computer_ids: list[int] | None = Field(default=None, max_length=2000)
    # ПО часто валит GLPI HTTP 500 — по умолчанию можно выключить.
    skip_software: bool = False


class GlpiComputerRowOut(BaseModel):
    id: int
    hostname: str
    ip_address: str | None = None
    serial_number: str | None = None
    location: str | None = None


class GlpiDeviceSyncIn(BaseModel):
    kind: Literal["monitor", "printer", "network"]
    limit: int = Field(default=200, ge=1, le=2000)
    ids: list[int] | None = Field(default=None, max_length=2000)


class GlpiDeviceRowOut(BaseModel):
    id: int
    glpi_id: int | None = None
    name: str
    serial_number: str | None = None
    inventory_number: str | None = None
    updated_at: datetime | None = None
    # Для наглядной связки: принтер → ПК, монитор → пользователь, IP принтера.
    kind: str | None = None
    computer_id: int | None = None
    computer_hostname: str | None = None
    ip_address: str | None = None
    assigned_user: str | None = None
    location: str | None = None
    group_label: str | None = None


class Bitrix24IncomingRequest(BaseModel):
    """Нормализованный payload для вебхука (можно слать из Битрикс-бота)."""

    title: str | None = None
    text: str | None = None
    description: str | None = None
    requester_name: str | None = None
    location: str | None = None
    category: str | None = None
    priority: str | None = None
    external_id: str | None = None
    external_url: str | None = None


class LdapTestRequest(BaseModel):
    """Проверка без сохранения: если поле не задано — берём из сохранённой конфигурации."""

    allow_anonymous: bool | None = None
    uri: str | None = None
    bind_dn: str | None = None
    bind_password: str | None = None
    user_search_base: str | None = None
    user_filter: str | None = None
    username_attr: str | None = None
    display_name_attr: str | None = None
    email_attr: str | None = None
    probe_username: str | None = Field(default=None, description="Опционально: проверить поиск конкретного логина")


class LdapTestResponse(BaseModel):
    ok: bool
    message: str
    found: int = 0
    sample_dn: str | None = None


class SearchResultOut(BaseModel):
    entity_type: str
    entity_id: int
    title: str
    snippet: str | None = None
    score: float
    match_kind: str
    metadata: dict[str, Any] = Field(default_factory=dict)


class SearchResponse(BaseModel):
    query: str
    items: list[SearchResultOut] = Field(default_factory=list)


class SearchReindexResponse(BaseModel):
    ok: bool = True
    indexed: dict[str, int] = Field(default_factory=dict)


class SelfServiceContextOut(BaseModel):
    hostname: str
    computer_id: int
    location: str | None = None
    categories: list[str] = Field(default_factory=list)


class SelfServiceRequestCreate(BaseModel):
    hostname: str = Field(min_length=1, max_length=255)
    title: str = Field(min_length=3, max_length=255)
    description: str | None = Field(default=None, max_length=10_000)
    category: str | None = Field(default=None, max_length=255)
    planned_close_at: datetime | None = None


class SelfServiceRequestOut(BaseModel):
    ok: bool = True
    request_id: int
    ticket_no: int | None = None


class WikiRagFolderCreate(BaseModel):
    path: str = Field(min_length=1, max_length=400)


class WikiRagFolderRename(BaseModel):
    from_path: str = Field(min_length=1, max_length=400)
    to_path: str = Field(min_length=1, max_length=400)


class WikiRagFolderDelete(BaseModel):
    path: str = Field(min_length=1, max_length=400)
    recursive: bool = True


class WikiRagFolderOut(BaseModel):
    path: str
    ok: bool = True
    deleted_documents: int = 0


class WikiRagFoldersListOut(BaseModel):
    folders: list[str] = Field(default_factory=list)


class WikiRagDocumentOut(BaseModel):
    id: int
    original_filename: str
    mime_type: str | None
    size_bytes: int
    comment: str | None
    uploaded_by_id: int
    uploaded_by_username: str
    created_at: datetime
    updated_at: datetime
    indexed_at: datetime | None = None
    index_status: str = "pending"
    index_error: str | None = None
    chunk_count: int = 0

    model_config = {"from_attributes": True}


class WikiRagMapNode(BaseModel):
    id: str
    parent: str | None = None
    kind: str
    label: str
    path: str = ""
    document_id: int | None = None
    index_status: str | None = None
    chunk_count: int = 0
    docs: int = 0
    ready: int = 0
    pending: int = 0
    error: int = 0
    sections: list[str] = Field(default_factory=list)


class WikiRagMapLink(BaseModel):
    source: str
    target: str


class WikiRagMapOut(BaseModel):
    truncated: bool = False
    nodes: list[WikiRagMapNode] = Field(default_factory=list)
    links: list[WikiRagMapLink] = Field(default_factory=list)


class WikiRagSketchBlock(BaseModel):
    id: str
    title: str
    kind: str = "service"
    lane: str = "services"
    detail: str = ""


class WikiRagSketchLink(BaseModel):
    source: str
    target: str
    label: str = ""


class WikiRagSketchOut(BaseModel):
    title: str = "Инфраструктура"
    note: str = ""
    blocks: list[WikiRagSketchBlock] = Field(default_factory=list)
    links: list[WikiRagSketchLink] = Field(default_factory=list)
    updated_at: str | None = None
    checked_at: str | None = None
    warning: str = ""


class WikiRagSketchBuild(BaseModel):
    lm_base_url: str | None = None
    lm_model: str | None = None


class WikiRagBoardCard(BaseModel):
    id: str
    title: str
    kind: str = ""
    section: str = ""
    status: str = "active"
    tier: int = 0
    detail: str = ""
    fields: dict[str, str] = Field(default_factory=dict)
    doc_id: int | None = None
    last_change: str = ""


class WikiRagBoardColumn(BaseModel):
    id: str
    cards: list[WikiRagBoardCard] = Field(default_factory=list)


class WikiRagBoardNode(BaseModel):
    id: str
    title: str
    status: str = "active"
    kind: str = ""


class WikiRagBoardGroup(BaseModel):
    id: str
    title: str
    nodes: list[WikiRagBoardNode] = Field(default_factory=list)


class WikiRagBoardOut(BaseModel):
    built_at: str | None = None
    counts: dict[str, int] = Field(default_factory=dict)
    mermaid: str = ""
    map: list[WikiRagBoardGroup] = Field(default_factory=list)
    columns: list[WikiRagBoardColumn] = Field(default_factory=list)


class WikiRagAtlasNode(BaseModel):
    id: str
    title: str
    kind: str = ""
    section: str = ""
    group: str = ""
    status: str = ""
    detail: str = ""
    doc_id: int | None = None
    fields: dict[str, str] = Field(default_factory=dict)
    last_change: str = ""


class WikiRagAtlasEdge(BaseModel):
    source: str
    target: str
    label: str = ""


class WikiRagAtlasOut(WikiRagBoardOut):
    markdown: str = ""
    documents: list[dict[str, Any]] = Field(default_factory=list)
    graph: dict[str, Any] = Field(default_factory=dict)


class WikiRagReindexOut(BaseModel):
    ok: bool = True
    document_id: int | None = None
    indexed: int = 0
    failed: int = 0
    total: int = 0
    index_status: str | None = None
    detail: str | None = None


class WikiRagDocumentUpdate(BaseModel):
    comment: str | None = Field(default=None, max_length=4000)
    original_filename: str | None = Field(default=None, max_length=512)


class WikiRagIndexImportOut(BaseModel):
    ok: bool = True
    documents: int = 0
    chunks: int = 0
    skipped: int = 0
    warnings: list[str] = Field(default_factory=list)
    detail: str | None = None


class LlmServerSetting(BaseModel):
    id: str = Field(min_length=4, max_length=16, pattern=r"^[a-z0-9]+$")
    label: str = Field(default="", max_length=64)
    base_url: str = Field(min_length=8, max_length=512)


class WikiRagIndexSettingsOut(BaseModel):
    auto_index: bool = False
    embed_model: str = "bge-m3"
    embed_base_url: str = ""
    llm_servers: list[LlmServerSetting] = Field(default_factory=list)
    llm_servers_configured: bool = False
    # 0 = авто (макс. модели). Ручной override из веб-морды / .env.
    lm_context_tokens: int = 0
    effective_lm_context_tokens: int = 16384
    system_prompt: str = ""
    system_prompt_default: str = ""


class WikiRagIndexSettingsUpdate(BaseModel):
    auto_index: bool | None = None
    embed_model: str | None = Field(default=None, max_length=256)
    embed_base_url: str | None = Field(default=None, max_length=512)
    llm_servers: list[LlmServerSetting] | None = Field(default=None, max_length=12)
    lm_context_tokens: int | None = Field(default=None, ge=0, le=32768)
    system_prompt: str | None = Field(default=None, max_length=8000)


class WikiRagIndexStatusOut(BaseModel):
    pending: int = 0
    ready: int = 0
    error: int = 0
    total: int = 0
    queue_size: int = 0
    active_id: int | None = None
    indexing: bool = False
    pending_ids: list[int] = Field(default_factory=list)


class WikiRagDocumentContentOut(BaseModel):
    id: int
    original_filename: str
    kind: str
    editable: bool
    content: str | None = None
    preview_url: str | None = None
    truncated: bool = False
    hint: str | None = None


class WikiRagPassageOut(BaseModel):
    chunk_index: int
    section: str = ""
    content: str


class WikiRagPassagesOut(BaseModel):
    document_id: int
    truncated: bool = False
    passages: list[WikiRagPassageOut] = Field(default_factory=list)


class WikiRagDocumentContentUpdate(BaseModel):
    content: str = Field(max_length=2_000_000)


class WikiRagChatMessage(BaseModel):
    role: str = Field(pattern="^(user|assistant)$")
    content: str = Field(max_length=12_000)


class WikiRagAgentState(BaseModel):
    """Three slots from the last agent run. Not a clipped transcript."""

    last_ticket_id: str = ""
    last_hostname: str = ""
    last_playbook: str = ""


class WikiRagChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=8000)
    document_ids: list[int] | None = None
    history: list[WikiRagChatMessage] = Field(default_factory=list)
    lm_base_url: str | None = Field(default=None, max_length=512)
    lm_model: str | None = Field(default=None, max_length=256)
    include_corax: bool = True
    response_mode: str = Field(default="detailed", pattern="^(fast|detailed)$")
    chat_mode: str = Field(default="ask", pattern="^(ask|agent)$")
    allow_writes: bool = False
    agent_state: WikiRagAgentState | None = None
    continue_answer: bool = False
    continue_from: str = Field(default="", max_length=32000)


class WikiRagResearchRequest(BaseModel):
    """Публичный поиск инструкций. Полей базы CORAX здесь нет."""

    message: str = Field(min_length=1, max_length=2000)
    history: list[WikiRagChatMessage] = Field(default_factory=list, max_length=8)
    lm_base_url: str | None = Field(default=None, max_length=512)
    lm_model: str | None = Field(default=None, max_length=256)


class WikiRagChatResponse(BaseModel):
    ok: bool
    raw: str | None = None
    parsed: dict | None = None
    model: str | None = None
    error: str | None = None
    meta: dict | None = None


class WikiRagChatPreviewOut(BaseModel):
    mode: str
    documents: list[dict[str, str | int]]
    messages: list[dict[str, str]]
    total_chars: int
    hint: str | None = None


class WikiRagLmStudioStatus(BaseModel):
    ok: bool
    models: list[str] = Field(default_factory=list)
    detail: str | None = None
    selected_model: str | None = None
    base_url: str | None = None
    provider: str | None = None
    proxy_bypass: bool | None = None


class WikiRagCoraxImportOut(BaseModel):
    document: WikiRagDocumentOut
    documents: list[WikiRagDocumentOut] = Field(default_factory=list)
    computers: int
    requests: int
    tags: int
    chars: int
    files: int = 0
    created: bool


class NoteShareOut(BaseModel):
    user_id: int
    username: str
    full_name: str | None = None
    can_edit: bool = False


class NoteSharePut(BaseModel):
    user_id: int
    can_edit: bool = False


class NoteCreate(BaseModel):
    title: str = Field(default="", max_length=255)
    body_html: str = Field(default="", max_length=500_000)
    plan_start: date | None = None
    plan_end: date | None = None
    color: NoteColor | None = None
    mark: NoteMark | None = None


class NoteUpdate(BaseModel):
    title: str | None = Field(default=None, max_length=255)
    body_html: str | None = Field(default=None, max_length=500_000)
    plan_start: date | None = None
    plan_end: date | None = None
    color: NoteColor | None = None
    mark: NoteMark | None = None


class NoteSharesReplace(BaseModel):
    shares: list[NoteSharePut] = Field(default_factory=list)


class NoteOut(BaseModel):
    id: int
    title: str
    body_html: str
    owner_user_id: int
    owner_username: str | None = None
    owner_full_name: str | None = None
    plan_start: date | None = None
    plan_end: date | None = None
    color: NoteColor | None = None
    mark: NoteMark | None = None
    created_at: datetime
    updated_at: datetime
    can_edit: bool = False
    is_owner: bool = False
    shares: list[NoteShareOut] = Field(default_factory=list)

    model_config = {"from_attributes": True}


class NoteListItem(BaseModel):
    id: int
    title: str
    owner_user_id: int
    owner_username: str | None = None
    plan_start: date | None = None
    plan_end: date | None = None
    color: NoteColor | None = None
    mark: NoteMark | None = None
    updated_at: datetime
    can_edit: bool = False
    is_owner: bool = False
    is_shared_with_me: bool = False


CalendarMarkKind = Literal["weekend", "holiday", "payday"]
CalendarMarkVisibility = Literal["private", "shared", "org"]


_CALENDAR_COLORS = frozenset({"blue", "green", "amber", "rose", "violet", "slate"})


def _normalize_calendar_color(value: str | None) -> str | None:
    if value is None:
        return None
    key = str(value).strip().lower()
    if not key:
        return None
    if key not in _CALENDAR_COLORS:
        raise ValueError("invalid calendar color")
    return key


class CalendarMarkCreate(BaseModel):
    kind: CalendarMarkKind
    title: str = Field(default="", max_length=255)
    color: NoteColor | None = None
    start_date: date
    end_date: date
    visibility: CalendarMarkVisibility = "private"
    # Mon=0..Sun=6; empty = continuous range (unless month_days set)
    weekdays: list[int] = Field(default_factory=list)
    # Day-of-month 1..31, e.g. [10, 25]
    month_days: list[int] = Field(default_factory=list)
    exceptions: list[date] = Field(default_factory=list)

    @field_validator("color", mode="before")
    @classmethod
    def _color(cls, v):
        return _normalize_calendar_color(v)


class CalendarMarkUpdate(BaseModel):
    kind: CalendarMarkKind | None = None
    title: str | None = Field(default=None, max_length=255)
    color: NoteColor | None = None
    start_date: date | None = None
    end_date: date | None = None
    visibility: CalendarMarkVisibility | None = None
    weekdays: list[int] | None = None
    month_days: list[int] | None = None
    exceptions: list[date] | None = None

    @field_validator("color", mode="before")
    @classmethod
    def _color_patch(cls, v):
        # Explicit null clears the color back to kind default.
        if v is None:
            return None
        return _normalize_calendar_color(v)


class CalendarMarkOut(BaseModel):
    id: int
    kind: CalendarMarkKind
    title: str
    color: NoteColor | None = None
    start_date: date
    end_date: date
    visibility: CalendarMarkVisibility
    weekdays: list[int] = Field(default_factory=list)
    month_days: list[int] = Field(default_factory=list)
    exceptions: list[date] = Field(default_factory=list)
    owner_user_id: int
    owner_username: str | None = None
    owner_full_name: str | None = None
    mine: bool = False
    can_edit: bool = False
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class TicketHandlerPipelineStep(BaseModel):
    id: str
    enabled: bool = True
    label: str = ""
    params: dict = Field(default_factory=dict)


class EmployeePortalTab(BaseModel):
    id: str = ""
    title: str
    kind: str = "text"
    body: str = ""
    columns: list[str] = Field(default_factory=list)
    rows: list[list[str]] = Field(default_factory=list)
    enabled: bool = True


class TicketHandlerConfigOut(BaseModel):
    enabled: bool
    processor_mode: str
    remote_base_url: str
    client_secret: str
    llm_provider: str
    llm_base_url: str
    llm_model: str
    include_corax_knowledge: bool
    include_wiki_docs: bool
    auto_create_ticket: bool
    default_priority: str
    default_category: str
    default_status: str
    system_prompt: str
    pipeline: list[TicketHandlerPipelineStep]
    employee_tabs: list[EmployeePortalTab] = Field(default_factory=list)
    updated_at: datetime | None = None


class TicketHandlerConfigUpdate(BaseModel):
    enabled: bool | None = None
    processor_mode: str | None = None
    remote_base_url: str | None = None
    client_secret: str | None = None
    llm_provider: str | None = None
    llm_base_url: str | None = None
    llm_model: str | None = None
    include_corax_knowledge: bool | None = None
    include_wiki_docs: bool | None = None
    auto_create_ticket: bool | None = None
    default_priority: str | None = None
    default_category: str | None = None
    default_status: str | None = None
    system_prompt: str | None = None
    pipeline: list[TicketHandlerPipelineStep] | None = None
    employee_tabs: list[EmployeePortalTab] | None = None


class TicketHandlerRunOut(BaseModel):
    id: int
    created_at: datetime
    status: str
    latency_ms: int | None = None
    hostname: str | None = None
    requester_name: str | None = None
    service_request_id: int | None = None
    error_detail: str | None = None

    model_config = {"from_attributes": True}


class TicketHandlerStatsPoint(BaseModel):
    date: str
    total: int = 0
    created_ticket: int = 0
    skipped_ticket: int = 0
    error: int = 0
    ok: int = 0


class TicketHandlerStatsOut(BaseModel):
    total: int = 0
    created_ticket: int = 0
    skipped_ticket: int = 0
    error: int = 0
    ok: int = 0
    avg_latency_ms: float | None = None
    series: list[TicketHandlerStatsPoint] = Field(default_factory=list)


class TicketHandlerPublicContextOut(BaseModel):
    enabled: bool
    hostname: str = ""
    computer_id: int | None = None
    location: str | None = None
    requester_hint: str | None = None


class TicketHandlerPublicTicketOut(BaseModel):
    id: int
    ticket_no: int | None = None
    title: str
    status: str
    assignees: list[str] = Field(default_factory=list)
    opened_at: datetime | None = None
    updated_at: datetime | None = None
    closed_at: datetime | None = None


class TicketHandlerPublicTicketsOut(BaseModel):
    items: list[TicketHandlerPublicTicketOut] = Field(default_factory=list)


class TicketHandlerDirectoryItem(BaseModel):
    full_name: str | None = None
    username: str
    email: str | None = None
    phone: str | None = None


class TicketHandlerDirectoryOut(BaseModel):
    items: list[TicketHandlerDirectoryItem] = Field(default_factory=list)


class TicketHandlerPublicTabsOut(BaseModel):
    items: list[EmployeePortalTab] = Field(default_factory=list)


class TicketHandlerIntakeRequest(BaseModel):
    hostname: str = Field(default="", max_length=255)
    title: str = Field(min_length=3, max_length=255)
    description: str | None = Field(default=None, max_length=10_000)
    secret: str | None = Field(default=None, max_length=255)
    dry_run: bool = False


class TicketHandlerIntakeResponse(BaseModel):
    ok: bool
    answer: str
    status: str
    run_id: int | None = None
    request_id: int | None = None
    ticket_no: int | None = None
    latency_ms: int | None = None
    hostname: str | None = None
    requester_name: str | None = None
    model: str | None = None
    error_detail: str | None = None
    dry_run: bool = False


class ServiceRequestAiSuggestOut(BaseModel):
    ok: bool
    category: str | None = None
    title_suggestion: str | None = None
    model: str | None = None
    error_detail: str | None = None


class ServiceRequestAiInsightsRequest(BaseModel):
    base_url: str | None = Field(default=None, max_length=512)
    model: str | None = Field(default=None, max_length=255)
    response_mode: str = Field(default="fast", pattern="^(fast|detailed)$")
    force: bool = False
    summary: dict[str, Any] = Field(default_factory=dict)


class ServiceRequestAiInsight(BaseModel):
    generated_at: datetime
    model: str | None = None
    text: str
    cached: bool = False


def _utc_iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.isoformat().replace("+00:00", "Z")


class ServerAuditHostCreate(BaseModel):
    hostname: str = Field(min_length=1, max_length=255)
    label: str | None = Field(default=None, max_length=255)
    notes: str | None = Field(default=None, max_length=4000)
    interval_minutes: int | None = None
    interval_seconds: int | None = None
    enabled: bool = True


class ServerAuditHostUpdate(BaseModel):
    hostname: str | None = Field(default=None, max_length=255)
    label: str | None = Field(default=None, max_length=255)
    notes: str | None = Field(default=None, max_length=4000)
    interval_minutes: int | None = None
    interval_seconds: int | None = None
    enabled: bool | None = None
    journal_mode: str | None = None
    journal_lines: int | None = None
    retain_days: int | None = None


class ServerAuditPoint(BaseModel):
    collected_at: datetime
    cpu_temp_c: float | None = None
    gpu_temp_c: float | None = None
    cpu_used_percent: float | None = None
    load_1: float | None = None
    mem_used_percent: float | None = None
    swap_used_percent: float | None = None
    disk_used_percent: float | None = None
    net_rx_bps: float | None = None
    net_tx_bps: float | None = None
    uptime_sec: int | None = None

    @field_serializer("collected_at")
    def _ser_at(self, value: datetime):
        return _utc_iso(value)


class ServerAuditHostOut(BaseModel):
    id: int
    hostname: str
    label: str | None = None
    notes: str | None = None
    enabled: bool
    interval_minutes: int
    interval_seconds: int = 900
    collect_requested: bool
    computer_id: int | None = None
    ip_address: str | None = None
    os_summary: str | None = None
    latest_cpu_temp_c: float | None = None
    latest_gpu_temp_c: float | None = None
    latest_cpu_percent: float | None = None
    latest_mem_percent: float | None = None
    latest_disk_percent: float | None = None
    latest_load_1: float | None = None
    last_sample_at: datetime | None = None
    created_at: datetime | None = None

    @field_serializer("last_sample_at", "created_at")
    def _ser_host_dt(self, value: datetime | None):
        return _utc_iso(value)


class ServerAuditDetail(ServerAuditHostOut):
    payload: dict[str, Any] = Field(default_factory=dict)
    points: list[ServerAuditPoint] = Field(default_factory=list)


class AgentAuditReport(BaseModel):
    hostname: str = Field(min_length=1, max_length=255)
    collected_at: str | None = None
    agent_version: str | None = None
    summary: dict[str, Any] = Field(default_factory=dict)

    model_config = {"extra": "allow"}

    @model_validator(mode="before")
    @classmethod
    def strip_nul_bytes(cls, data: Any) -> Any:
        return deep_strip_nul(data)


def _iso_z(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.isoformat().replace("+00:00", "Z")


class ServerAuditHostCreate(BaseModel):
    hostname: str = Field(min_length=1, max_length=255)
    label: str | None = Field(default=None, max_length=255)
    notes: str | None = Field(default=None, max_length=4000)
    interval_minutes: int | None = None
    interval_seconds: int | None = None
    enabled: bool = True


class ServerAuditHostUpdate(BaseModel):
    hostname: str | None = Field(default=None, max_length=255)
    label: str | None = Field(default=None, max_length=255)
    notes: str | None = Field(default=None, max_length=4000)
    interval_minutes: int | None = None
    interval_seconds: int | None = None
    enabled: bool | None = None
    journal_mode: str | None = None
    journal_lines: int | None = None
    retain_days: int | None = None


class ServerAuditPoint(BaseModel):
    collected_at: datetime
    cpu_temp_c: float | None = None
    gpu_temp_c: float | None = None
    cpu_used_percent: float | None = None
    load_1: float | None = None
    mem_used_percent: float | None = None
    swap_used_percent: float | None = None
    disk_used_percent: float | None = None
    net_rx_bps: float | None = None
    net_tx_bps: float | None = None
    uptime_sec: int | None = None

    @field_serializer("collected_at")
    def _ser_point(self, value: datetime | None):
        return _iso_z(value)


class ServerAuditHostOut(BaseModel):
    id: int
    hostname: str
    label: str | None = None
    notes: str | None = None
    enabled: bool
    interval_minutes: int
    interval_seconds: int = 900
    collect_requested: bool
    journal_mode: str = "errors"
    journal_lines: int = 20
    retain_days: int = 14
    computer_id: int | None = None
    ip_address: str | None = None
    os_summary: str | None = None
    latest_cpu_temp_c: float | None = None
    latest_gpu_temp_c: float | None = None
    latest_cpu_percent: float | None = None
    latest_mem_percent: float | None = None
    latest_disk_percent: float | None = None
    latest_load_1: float | None = None
    last_sample_at: datetime | None = None
    created_at: datetime | None = None

    @field_serializer("last_sample_at", "created_at")
    def _ser_host(self, value: datetime | None):
        return _iso_z(value)


class ServerAuditDetail(ServerAuditHostOut):
    payload: dict[str, Any] = Field(default_factory=dict)
    points: list[ServerAuditPoint] = Field(default_factory=list)
    payload_in_range: bool = True


class AgentAuditReport(BaseModel):
    hostname: str = Field(min_length=1, max_length=255)
    collected_at: str | None = None
    agent_version: str | None = None
    summary: dict[str, Any] = Field(default_factory=dict)

    model_config = {"extra": "allow"}

    @model_validator(mode="before")
    @classmethod
    def strip_nul_bytes(cls, data: Any) -> Any:
        return deep_strip_nul(data)


class ServerAuditSshIn(BaseModel):
    ssh_port: int = Field(default=22, ge=1, le=65535)
    ssh_user: str = Field(default="root", min_length=1, max_length=32)
    ssh_password: str = Field(min_length=1, max_length=256)
    action: Literal["logs", "status", "start", "stop", "restart", "gpu", "update-scripts"]
    target: str = Field(default="", max_length=80)
    lines: int = Field(default=120, ge=20, le=400)


class ServerAuditJobCreate(BaseModel):
    action: Literal["status", "test", "read", "restart", "write"]
    target: str = Field(min_length=1, max_length=255)
    body: str | None = Field(default=None, max_length=32768)


class ServerAuditJobOut(BaseModel):
    id: int
    action: str
    target: str
    status: str
    exit_code: int | None = None
    output: str | None = None
    requested_by: str | None = None
    created_at: datetime | None = None
    finished_at: datetime | None = None

    @field_serializer("created_at", "finished_at")
    def _ser_job(self, value: datetime | None):
        return _iso_z(value)


class AgentAuditJobResult(BaseModel):
    id: int
    hostname: str = Field(min_length=1, max_length=255)
    exit_code: int = 0
    output: str = ""

    @model_validator(mode="before")
    @classmethod
    def strip_job_nul(cls, data: Any) -> Any:
        return deep_strip_nul(data)


class CoraxBotOut(BaseModel):
    id: int
    name: str
    purpose: str = ""
    channel: str = "bitrix24"
    status: str = "draft"
    code: str = ""
    external_bot_id: int | None = None
    token_set: bool = False
    dialogs: dict[str, Any] = Field(default_factory=dict)
    ai_enabled: bool = False
    ai_model: str = ""
    ai_system_prompt: str = ""
    config: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime | None = None
    updated_at: datetime | None = None

    @field_serializer("created_at", "updated_at")
    def _ser_bot_ts(self, value: datetime | None):
        return _iso_z(value)


class CoraxBotCreate(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    purpose: str = Field(default="", max_length=512)
    channel: str = Field(default="bitrix24", max_length=32)


class CoraxBotUpdate(BaseModel):
    name: str | None = Field(default=None, max_length=128)
    purpose: str | None = Field(default=None, max_length=512)
    channel: str | None = Field(default=None, max_length=32)
    status: str | None = Field(default=None, max_length=16)
    dialogs: dict[str, Any] | None = None
    ai_enabled: bool | None = None
    ai_model: str | None = Field(default=None, max_length=128)
    ai_system_prompt: str | None = Field(default=None, max_length=8000)
    config: dict[str, Any] | None = None
