/** Shared API DTO types for the panel client. */

export type AssistSession = {
  id: string
  hostname: string
  admin_name: string
  status: string
}

export type WikiRagProgress = {
  stage?: string
  label?: string
  query?: string
  queries?: string[]
  title?: string
  url?: string
  index?: number
  total?: number
  found?: number
  pages?: number
  titles?: string[]
  iteration?: number
  detail?: string
}

export type WikiRagAgentStep = {
  id: string
  kind: 'goal' | 'plan' | 'tool' | 'observe' | 'critique' | 'answer' | 'thought' | string
  title: string
  detail?: string
  status?: 'running' | 'done' | 'failed' | string
  iteration?: number
}

export type RemoteAssistMode = 'all' | 'allow' | 'deny'

export type User = {
  id: number
  username: string
  email: string | null
  full_name: string | null
  avatar_data?: string | null
  is_active: boolean
  is_superuser: boolean
  is_ldap: boolean
  role: 'observer' | 'editor' | 'directory' | 'llm-operator'
  created_at: string
  linked_directory_user_id?: number | null
  linked_directory_username?: string | null
  linked_directory_full_name?: string | null
  must_change_password?: boolean
  remote_assist_mode?: RemoteAssistMode
  remote_assist_tag_ids?: number[]
  remote_assist_computer_ids?: number[]
}

export type AssistAccess = {
  allowed: boolean
  reason?: string | null
  detail?: string | null
}

export type UserDirectoryItem = {
  id: number
  username: string
  full_name: string | null
  is_ldap?: boolean
  role?: string
  linked_from_user_id?: number | null
}

export type NoteShareRow = {
  user_id: number
  username: string
  full_name?: string | null
  can_edit: boolean
}

export type NoteColor = 'blue' | 'green' | 'amber' | 'rose' | 'violet' | 'slate'
export type NoteMark = 'dot' | 'flag' | 'star'
export type CalendarMarkKind = 'weekend' | 'holiday' | 'payday'
export type CalendarMarkVisibility = 'private' | 'shared' | 'org'

export type CalendarMark = {
  id: number
  kind: CalendarMarkKind
  title: string
  color?: NoteColor | null
  start_date: string
  end_date: string
  visibility: CalendarMarkVisibility
  /** Mon=0..Sun=6; empty = continuous range */
  weekdays: number[]
  /** Day-of-month 1..31, e.g. [10, 25] */
  month_days: number[]
  exceptions: string[]
  owner_user_id: number
  owner_username?: string | null
  owner_full_name?: string | null
  mine: boolean
  can_edit: boolean
  created_at: string
  updated_at: string
}

export type NoteListItem = {
  id: number
  title: string
  owner_user_id: number
  owner_username?: string | null
  plan_start?: string | null
  plan_end?: string | null
  color?: NoteColor | null
  mark?: NoteMark | null
  updated_at: string
  can_edit: boolean
  is_owner: boolean
  is_shared_with_me: boolean
}

export type NoteRow = {
  id: number
  title: string
  body_html: string
  owner_user_id: number
  owner_username?: string | null
  owner_full_name?: string | null
  plan_start?: string | null
  plan_end?: string | null
  color?: NoteColor | null
  mark?: NoteMark | null
  created_at: string
  updated_at: string
  can_edit: boolean
  is_owner: boolean
  shares: NoteShareRow[]
}

export type Monitor = {
  id: number
  name: string
  manufacturer: string | null
  model: string | null
  serial_number: string | null
  inventory_number: string | null
  organization: string | null
  glpi_contact_raw: string | null
  assigned_user_id: number | null
  glpi_updated_at: string | null
}

export type Diagram = {
  id: number
  title: string
  source_filename: string
  created_at: string | null
  sort_order?: number
  has_visio_source?: boolean
}

export type FloorRoomRect = {
  id: string
  x: number
  y: number
  w: number
  h: number
  label: string
  fill: string
  stroke: string
}

export type FloorComputerMarker = {
  id: string
  computer_id: number
  x: number
  y: number
  label?: string | null
}

export type FloorIconKind =
  | 'pc'
  | 'server'
  | 'printer'
  | 'camera'
  | 'ap'
  | 'switch'
  | 'door'
  | 'stairs'
  | 'elevator'
  | 'text'
  | 'ethernet_outlet'
  | 'phone_outlet'

export type FloorObjectMeta = {
  title?: string | null
  computer_id?: string | null
  /** ID принтера из парка (для kind === 'printer'). */
  printer_id?: string | null
  employee_extension?: string | null
  /** Номер розетки (для значка ethernet_outlet / phone_outlet на карте). */
  outlet_number?: string | null
  /** ID маркера ПК на этом этаже — конец кабеля от розетки. */
  connected_pc_id?: string | null
  /** Номер розетки Ethernet на рабочем месте. */
  ethernet_outlet?: string | null
  /** Номер телефонной розетки на рабочем месте. */
  phone_outlet?: string | null
  os_name?: string | null
  cpu?: string | null
  ram_gb?: string | null
  manufacturer?: string | null
  model?: string | null
  ip?: string | null
  mac?: string | null
  notes?: string | null
  /** JSON-массив PlacePhoto: фото установки / места (сжатые data URL). */
  place_photos_json?: string | null
}

export type FloorIconMarker = {
  id: string
  kind: FloorIconKind
  x: number
  y: number
  label?: string | null
  rotation?: number | null
  scale?: number | null
  meta?: FloorObjectMeta | null
}

export type FloorPoint = { x: number; y: number }

export type FloorWallPolyline = {
  id: string
  points: FloorPoint[]
  stroke?: string
  stroke_width?: number
  opacity?: number
}

export type PcHoverCardField =
  | 'title'
  | 'hostname'
  | 'employee_extension'
  | 'outlets'
  | 'ip'
  | 'mac'
  | 'os'
  | 'cpu'
  | 'ram'
  | 'manufacturer'
  | 'model'
  | 'serial_number'
  | 'tags'
  | 'ping_status'

export type FloorLayoutSettings = {
  pc_hover_card?: {
    fields?: PcHoverCardField[]
  }
}

export type FloorLayout = {
  version: number
  rooms: FloorRoomRect[]
  computers: FloorComputerMarker[]
  icons?: FloorIconMarker[]
  walls?: FloorWallPolyline[]
  settings?: FloorLayoutSettings
}

export type DiagramBinding = {
  id: number
  shape_id: string
  object_type: 'tag' | 'user' | 'computer' | 'monitor' | 'request'
  object_id: number
  label: string | null
}

export type LdapSyncEntry = {
  username: string
  created: boolean
  one_time_password: string | null
  skipped_reason?: string | null
}

export type LdapSyncResult = {
  created_count: number
  skipped_count: number
  collision_count?: number
  collision_usernames?: string[]
  entries: LdapSyncEntry[]
  scanned_count?: number
  missing_username_attr?: number
}

export type Bitrix24ImportResult = {
  created: number
  updated: number
  skipped: number
  fetched: number
  items: { username: string; action: 'created' | 'updated' }[]
}

export type LdapConfig = {
  enabled: boolean
  allow_anonymous: boolean
  uri: string
  bind_dn: string
  bind_password_set: boolean
  user_search_base: string
  user_filter: string
  username_attr: string
  display_name_attr: string
  email_attr: string
  sync_limit: number
}

export type LdapTestResponse = {
  ok: boolean
  message: string
  found: number
  sample_dn: string | null
}

export type SoftwareItem = { name: string; version: string | null }

export type PeripheralItem = { kind: string; name: string }

export type DiskVolume = {
  mount: string
  label: string | null
  total_gb: number | null
  used_percent: number | null
  free_gb: number | null
}

export type TagBrief = { id: number; name: string; color: string | null }

export type RequestCategoryTreeNode = {
  id: number
  parent_id: number | null
  name: string
  path: string
  sort_order: number
  children: RequestCategoryTreeNode[]
}

export type Computer = {
  id: number
  hostname: string
  serial_number: string | null
  mac_primary: string | null
  ip_address?: string | null
  ping_status?: 'online' | 'offline' | 'unknown' | string | null
  last_ping_at?: string | null
  cpu: string | null
  ram_gb: number | null
  memory_used_percent: number | null
  gpu_name: string | null
  disks: DiskVolume[]
  os_name: string | null
  os_version: string | null
  manufacturer: string | null
  model: string | null
  motherboard_manufacturer?: string | null
  motherboard_product?: string | null
  last_report_at: string | null
  agent_version?: string | null
  location: string | null
  notes: string | null
  assigned_user_id: number | null
  software_count: number
  peripheral_count: number
  tags: TagBrief[]
}

export type ComputerDetail = Computer & {
  software: SoftwareItem[]
  peripherals: PeripheralItem[]
  agent_extended?: Record<string, unknown> | null
}

export type AssetChangeLog = {
  id: number
  created_at: string
  source: string
  kind: string
  field_key: string | null
  old_value: string | null
  new_value: string | null
  payload_json: string | null
}

export type SettingsBoardItem = {
  path: string
  state: 'ok' | 'error' | 'stale' | 'off' | 'local'
  code: string
  count: number
}

export type WolJournalItem = {
  id: number
  hostname: string
  at: string | null
  sent: number
  by: string
}

export type GlpiDepthItem = {
  id?: number | string | null
  content?: string
  author?: string
  at?: string
  name?: string
  software?: string
  seats?: number | null
}

export type WolConfig = {
  enabled: boolean
  force_disabled: boolean
  allowlist_computer_ids: number[]
  wake_user_ids?: number[]
  cooldown_seconds: number
}

export type TlsMode = 'http' | 'local_ca' | 'enterprise'

export type TlsStatus = {
  enabled: boolean
  active: boolean
  mode: TlsMode | string
  files_ready: boolean
  ca_ready: boolean
  hostnames: string[]
  not_after: string | null
  fingerprint_sha256: string | null
  generated_at: string | null
  restart_required: boolean
  dev_blocked?: boolean
  tls_dir: string
  agent_scheme: 'http' | 'https' | string
}

export type WolStatus = {
  enabled: boolean
  force_disabled: boolean
  allowlisted: boolean
  user_may_wake?: boolean
  has_mac: boolean
  cooldown_remaining_seconds: number | null
  can_wake: boolean
}

export type WolWakeResult = {
  ok: boolean
  computer_id: number
  hostname: string
  mac: string
  sent: number
  message: string
}

export type ComputerPingResult = {
  computer_id: number
  hostname: string
  ip_address: string | null
  online: boolean | null
  checked: boolean
  message: string
}

export type ComputerMapItem = {
  id: number
  hostname: string
  serial_number: string | null
  mac_primary: string | null
  cpu: string | null
  manufacturer: string | null
  model: string | null
  os_name: string | null
  ram_gb: number | null
  ip_address: string | null
  ping_status?: string | null
  last_ping_at?: string | null
  tags: TagBrief[]
}

export type ComputerListResponse = { items: Computer[]; total: number }

export type ComputerMapListResponse = { items: ComputerMapItem[]; total: number }

export type DashboardNameCount = { name: string; count: number }

export type DashboardTimePoint = {
  date: string
  count: number
  cumulative?: number
}

export type SoftwareCatalogRow = { name: string; count: number; version?: string | null }

export type CatalogKind =
  | 'software'
  | 'peripheral'
  | 'cpu'
  | 'gpu'
  | 'os'
  | 'manufacturer'
  | 'system_model'
  | 'motherboard'
  | 'ram'
  | 'physical_disk'
export type DashboardRamBucket = { label: string; count: number }

export type DashboardPeripheralKind = { kind: string; label: string; pc_count: number }

export type DashboardDiskDeviceRank = {
  hostname: string
  avg_used_percent: number
  volume_count: number
}

export type DashboardSegmentKind =
  | 'os'
  | 'manufacturer'
  | 'system_model'
  | 'motherboard'
  | 'ram'
  | 'cpu'
  | 'monitor'
  | 'physical_disk'
  | 'software'
  | 'software_family'
  | 'peripheral'
  | 'peripheral_kind'
  | 'hostname'

export type DashboardSegmentComputer = {
  id: number
  hostname: string
  os_name?: string | null
  os_version?: string | null
  os_summary?: string | null
  ram_gb?: number | null
  cpu?: string | null
  manufacturer?: string | null
  model?: string | null
  location?: string | null
  assigned_user_name?: string | null
  volumes_summary?: string | null
  physical_disks_summary?: string | null
}

export type CatalogFilterItem = { kind: CatalogKind; name: string }

export type CatalogFilterHosts = {
  filters: CatalogFilterItem[]
  total: number
  hostnames: string[]
  items: DashboardSegmentComputer[]
}

export type DashboardSegmentComputers = {
  kind: DashboardSegmentKind
  name: string
  chart_title?: string | null
  total: number
  items: DashboardSegmentComputer[]
}

export type DashboardSummary = {
  computers_total: number
  computers_online?: number
  computers_offline?: number
  computers_unknown?: number
  software_installations_total: number
  software_unique_titles: number
  tags_in_directory: number
  snmp_printers_total: number
  /** Устаревшее поле API (до разделения SNMP / парк ПК) */
  workstation_printers_total?: number
  service_requests_total: number
  service_requests_active: number
  service_requests_overdue: number
  /** 0–100, share of closed-with-plan tickets closed on or before planned date */
  service_requests_on_time_pct?: number | null
  service_requests_avg_close_hours: number | null
  service_requests_by_status: DashboardNameCount[]
  /** Auto-bucketed closed tickets over time (day / week / month). */
  service_requests_closed_granularity?: 'day' | 'week' | 'month' | string
  service_requests_closed_series?: DashboardTimePoint[]
  by_os: DashboardNameCount[]
  by_manufacturer: DashboardNameCount[]
  by_system_model: DashboardNameCount[]
  ram_buckets: DashboardRamBucket[]
  top_cpu: DashboardNameCount[]
  top_software: DashboardNameCount[]
  browsers?: DashboardNameCount[]
  office_suites?: DashboardNameCount[]
  top_monitors: DashboardNameCount[]
  peripheral_kinds: DashboardPeripheralKind[]
  top_peripherals: DashboardNameCount[]
  top_disk_devices: DashboardDiskDeviceRank[]
  physical_disks_total: number
  physical_disks_by_media: DashboardNameCount[]
  physical_disks_by_size: DashboardRamBucket[]
  physical_disks_by_variant: DashboardNameCount[]
  upcoming_notes?: DashboardUpcomingNote[]
  /** Notes the current user can access (own + shared; all for superuser). */
  notes_total?: number
}

export type DashboardNavBadges = {
  computers_total: number
  software_unique_titles: number
  service_requests_active: number
  snmp_printers_total: number
  notes_total: number
}

export type DashboardUpcomingNote = {
  id: number
  title: string
  plan_start?: string | null
  plan_end?: string | null
  owner_username?: string | null
}

export type DashboardCalendarItem = {
  id: number
  kind: 'plan' | 'request'
  title: string
  start_date: string
  end_date?: string | null
  color?: NoteColor | null
  mark?: NoteMark | null
}

export type RiskFinding = {
  id: string
  computer_id: number
  hostname: string
  category: string
  severity: 'critical' | 'high' | 'medium' | 'low'
  score: number
  title: string
  description: string
  recommendation: string
  evidence?: string | null
  status?: 'open' | 'acknowledged' | 'ignored'
  action_note?: string | null
  rule?: string
}

export type RiskComputer = {
  id: number
  hostname: string
  ip_address?: string | null
  os_name?: string | null
  last_report_at?: string | null
  risk_score: number
  level: 'critical' | 'high' | 'medium' | 'healthy'
  antivirus_status: 'protected' | 'attention' | 'unknown'
  finding_count: number
  top_findings: RiskFinding[]
}

export type RiskCategorySummary = {
  id: string
  label: string
  risk_points: number
  affected_computers: number
  finding_count: number
}

export type RiskOverview = {
  generated_at: string
  fleet_health_score: number
  average_risk_score: number
  computers_total: number
  computers_critical: number
  computers_high: number
  computers_medium: number
  computers_healthy: number
  antivirus_protected: number
  antivirus_attention: number
  antivirus_unknown: number
  findings_total: number
  findings_open?: number
  findings_acknowledged?: number
  findings_ignored?: number
  categories: RiskCategorySummary[]
  problem_groups?: RiskProblemGroup[]
  computers: RiskComputer[]
  findings: RiskFinding[]
}

export type RiskProblemComputer = {
  id: number
  hostname: string
  ip_address?: string | null
  os_name?: string | null
  evidence?: string | null
  finding_id: string
  status?: 'open' | 'acknowledged' | 'ignored'
}

export type RiskProblemGroup = {
  rule: string
  finding_id: string
  category: string
  severity: 'critical' | 'high' | 'medium' | 'low'
  score: number
  title: string
  description: string
  recommendation: string
  affected_computers: number
  finding_count: number
  status?: 'open' | 'acknowledged' | 'ignored'
  computers: RiskProblemComputer[]
}

export type RiskHistoryPoint = {
  created_at: string
  fleet_health_score: number
  average_risk_score: number
  computers_total: number
  computers_critical: number
  computers_high: number
  computers_medium: number
  computers_healthy: number
  findings_open: number
}

export type RiskHistory = {
  items: RiskHistoryPoint[]
}

export type RiskAiInsight = {
  generated_at: string
  model?: string | null
  text: string
  cached: boolean
}

export type ServiceRequestRow = {
  id: number
  ticket_no?: number | null
  glpi_id?: number | null
  title: string
  location?: string | null
  description: string | null
  status: string
  priority: string
  glpi_status?: string | null
  glpi_priority?: string | null
  glpi_updated_at?: string | null
  external_source?: string | null
  external_id?: string | null
  external_url?: string | null
  requester_name?: string | null
  category?: string | null
  ai_title_suggestion?: string | null
  ai_enriched_at?: string | null
  created_by_id: number
  created_by_username: string
  assignee_ids: number[]
  assignee_usernames: string[]
  computer_id: number | null
  computer_hostname: string | null
  created_at: string
  updated_at: string
  opened_at?: string | null
  planned_close_at?: string | null
  closed_at?: string | null
}

export type ServiceRequestListResponse = {
  items: ServiceRequestRow[]
  total: number
  active?: number
  all_total?: number
}

export type ServiceRequestTemplateRow = {
  id: number
  title: string
  description: string | null
  status: string
  priority: string
  requester_name?: string | null
  category?: string | null
  computer_id: number | null
  assignee_ids: number[]
  assignee_usernames: string[]
  opened_at: string | null
  planned_close_at: string | null
  closed_at: string | null
  created_by_id: number
  created_by_username: string
  created_at: string
  updated_at: string
}

export type ServiceRequestTemplateListResponse = { items: ServiceRequestTemplateRow[]; total: number }

export type Bitrix24Config = {
  enabled: boolean
  incoming_secret: string
  default_priority: string
  default_category: string
}

export type CoraxBotDialogNode = {
  type?: string
  text?: string
  prompt?: string
  next?: string
  fallback?: string
  buttons?: { label: string; next: string }[]
  [key: string]: unknown
}

export type CoraxBotDialogs = {
  entry?: string
  nodes?: Record<string, CoraxBotDialogNode>
}

export type CoraxBot = {
  id: number
  name: string
  purpose: string
  channel: string
  status: string
  code: string
  external_bot_id: number | null
  token_set: boolean
  dialogs: CoraxBotDialogs
  ai_enabled: boolean
  ai_model: string
  ai_system_prompt: string
  config: Record<string, unknown>
  created_at?: string | null
  updated_at?: string | null
}

export type BitrixBotSettings = {
  webhook_set: boolean
  webhook_host: string
  token_set: boolean
  bot_id: number | null
  code: string
  bot_type: string
  name: string
  last_name: string
  position: string
  email: string
  color: string
  gender: string
  public_url: string
  handler_url: string
  event_mode: string
  background_id: string
  hidden: boolean
  reactions: boolean
  openline: boolean
  bot_enabled: boolean
  greet_name: boolean
  greet_daypart: boolean
  greeting_note: string
  close_notice: boolean
  scripts: Record<string, BitrixBotPhrases>
}

export type BitrixBotPhrases = {
  greet_daypart?: boolean
  close_notice?: boolean
  greeting_note?: string
  greet_body?: string
  greet_tail?: string
  ask?: string
  cancel?: string
  accepted?: string
  closed?: string
  help?: string
  nudge?: string
  off?: string
  no_ticket?: string
  status?: string
}

export type BitrixBotCard = {
  bot_id: number
  code: string
  bot_type: string
  name: string
  last_name: string
  position: string
  email?: string
  color: string
  gender: string
  event_mode: string
  background_id: string
  hidden: boolean
  reactions: boolean
  openline: boolean
  count_message: number
  count_command: number
  count_chat: number
  count_user: number
}

export type BitrixBotSave = {
  webhook_url?: string | null
  bot_token?: string | null
  bot_id?: number | null
  code?: string | null
  bot_type?: string | null
  name?: string | null
  last_name?: string | null
  position?: string | null
  color?: string | null
  gender?: string | null
  greet_name?: boolean | null
  greet_daypart?: boolean | null
  greeting_note?: string | null
  close_notice?: boolean | null
  event_mode?: string | null
  background_id?: string | null
  hidden?: boolean | null
  reactions?: boolean | null
  openline?: boolean | null
}

export type BitrixBotProfile = {
  name: string
  last_name: string
  position: string
  email: string
  color: string
  gender: string
  avatar_base64?: string | null
  hidden?: boolean | null
  background_id?: string | null
  bot_type?: string | null
  event_mode?: string | null
  reactions?: boolean | null
  openline?: boolean | null
}

export type ZabbixConfig = {
  enabled: boolean
  base_url: string
  api_token_set: boolean
  verify_tls: boolean
  last_test_at?: string | null
  last_test_ok?: boolean | null
  last_test_message?: string
  last_version?: string
  last_hosts_total?: number | null
  last_problems_total?: number | null
}

export type ZabbixTestResult = {
  ok: boolean
  message: string
  version?: string | null
  hosts_total?: number | null
  problems_total?: number | null
  api_url?: string | null
  auth_mode?: string | null
  scheme?: string | null
  sample_hosts?: string[]
  sample_problems?: string[]
}

export type GlpiIdentity = {
  user_id?: number | null
  username?: string | null
  display_name?: string | null
  profile?: string | null
  entity?: string | null
}

export type GlpiConfig = {
  enabled: boolean
  base_url: string
  api_mode: 'v2' | 'legacy' | string
  grant_type: 'password' | 'client_credentials' | string
  client_id: string
  client_secret_set: boolean
  username: string
  password_set: boolean
  app_token_set: boolean
  user_token_set: boolean
  verify_tls: boolean
  last_test_at?: string | null
  last_test_ok?: boolean | null
  last_test_message?: string
  last_version?: string
  identity?: GlpiIdentity | null
  mirror_bot_tickets?: boolean
}

export type GlpiTestResult = {
  ok: boolean
  message: string
  version?: string | null
  api_mode?: string | null
  tickets_visible?: number | null
  identity?: GlpiIdentity | null
}

export type GlpiTestTicketResult = {
  ok: boolean
  message: string
  glpi_id?: number | null
  url?: string | null
  identity?: GlpiIdentity | null
  version?: string | null
  api_mode?: string | null
}

export type GlpiTicketCheckItem = {
  corax_id: number | null
  stored_glpi_id: number | null
  stored_state: string
  marker_glpi_id: number | null
  title_glpi_id: number | null
  suggestion: string
  remote_title: string | null
  remote_status: string | null
  url: string | null
  detail: string | null
}

export type GlpiTicketSyncResult = {
  created: number
  updated: number
  skipped: number
  failed: number
  message: string
  errors: string[]
}

export type GlpiTicketField = 'content' | 'status' | 'priority' | 'requester' | 'assignee' | 'category' | 'opened_at'

export type GlpiRemoteTicket = {
  glpi_id: number
  title: string
  content: string | null
  status: string
  priority: string
  status_label?: string | null
  priority_label?: string | null
  requester: string | null
  category: string | null
  location: string | null
  opened_at: string | null
  url: string | null
  corax_id: number | null
}

export type GlpiDeviceKind = 'monitor' | 'printer' | 'network'

export type GlpiDeviceRow = {
  id: number
  glpi_id: number | null
  name: string
  serial_number: string | null
  inventory_number: string | null
  updated_at: string | null
  kind?: string | null
  computer_id?: number | null
  computer_hostname?: string | null
  ip_address?: string | null
  assigned_user?: string | null
  location?: string | null
  group_label?: string | null
}

export type GlpiComputerRow = {
  id: number
  hostname: string
  ip_address: string | null
  serial_number: string | null
  location: string | null
}

export type ZabbixProblem = {
  eventid: string
  name: string
  severity: number
  severity_label: string
  clock: number | null
  hosts: string[]
}

export type ZabbixHostRow = {
  hostid: string
  host: string
  name: string
  status: number
  ip: string
  disabled?: boolean
}

export type ZabbixOverview = {
  enabled: boolean
  available: boolean
  message: string
  ui_url?: string
  version?: string | null
  hosts_total?: number | null
  problems_total?: number | null
  problems: ZabbixProblem[]
  severity_sample?: Record<string, number>
  cached?: boolean
}

export type ZabbixProblemsResponse = {
  enabled: boolean
  available: boolean
  message: string
  items: ZabbixProblem[]
  total?: number | null
  cached?: boolean
}

export type ZabbixHostsResponse = {
  enabled: boolean
  available: boolean
  message: string
  items: ZabbixHostRow[]
  total?: number | null
  cached?: boolean
}

export type ZabbixHostStatus = {
  enabled: boolean
  available: boolean
  matched: boolean
  message: string
  ui_url?: string
  host?: ZabbixHostRow | null
  problems_total: number
  problems: ZabbixProblem[]
  cached?: boolean
}

export type TicketHandlerPipelineStep = {
  id: string
  enabled: boolean
  label: string
  params: Record<string, unknown>
}

export type EmployeePortalTab = {
  id: string
  title: string
  kind: 'text' | 'table' | string
  body: string
  columns: string[]
  rows: string[][]
  enabled: boolean
}

export type TicketHandlerConfig = {
  enabled: boolean
  processor_mode: 'local' | 'remote' | string
  remote_base_url: string
  client_secret: string
  llm_provider: 'ollama' | 'lm_studio' | string
  llm_base_url: string
  llm_model: string
  include_corax_knowledge: boolean
  include_wiki_docs: boolean
  auto_create_ticket: boolean
  default_priority: string
  default_category: string
  default_status: string
  system_prompt: string
  pipeline: TicketHandlerPipelineStep[]
  employee_tabs?: EmployeePortalTab[]
  updated_at?: string | null
}

export type TicketHandlerRun = {
  id: number
  created_at: string
  status: string
  latency_ms: number | null
  hostname: string | null
  requester_name: string | null
  service_request_id: number | null
  error_detail: string | null
}

export type TicketHandlerStatsPoint = {
  date: string
  total: number
  created_ticket: number
  skipped_ticket: number
  error: number
  ok: number
}

export type TicketHandlerStats = {
  total: number
  created_ticket: number
  skipped_ticket: number
  error: number
  ok: number
  avg_latency_ms: number | null
  series: TicketHandlerStatsPoint[]
}

export type TicketHandlerPublicContext = {
  enabled: boolean
  hostname: string
  computer_id: number | null
  location: string | null
  requester_hint: string | null
}

export type TicketHandlerPublicTicket = {
  id: number
  ticket_no: number | null
  title: string
  status: string
  assignees: string[]
  opened_at: string | null
  updated_at: string | null
  closed_at: string | null
}

export type TicketHandlerIntakeResult = {
  ok: boolean
  answer: string
  status: string
  run_id: number | null
  request_id: number | null
  ticket_no: number | null
  latency_ms: number | null
  hostname: string | null
  requester_name: string | null
  model: string | null
  error_detail: string | null
  dry_run: boolean
}

export type Bitrix24IncomingRequest = {
  title?: string | null
  text?: string | null
  description?: string | null
  requester_name?: string | null
  location?: string | null
  category?: string | null
  priority?: string | null
  external_id?: string | null
  external_url?: string | null
}

export type DatabaseBackupStatus = {
  pg_dump_available: boolean
  pg_restore_available: boolean
  pg_dump_path: string | null
  pg_restore_path: string | null
  pg_bin_dir_configured: string | null
  engine: string
  database: string | null
  host: string | null
  port: number | null
  single_database: boolean
  counts: {
    computers: number
    service_requests: number
    users: number
  }
  schedule?: {
    enabled: boolean
    interval_hours: number
    last_run_at: string | null
    last_ok: boolean | null
    last_message: string
    due: boolean
  }
}

export type DatabaseRestoreResult = {
  ok: boolean
  database: string
  bytes: number
  warnings: boolean
  log_tail: string
  restart_recommended: boolean
}

export type SoftwareInstallHosts = {
  name: string
  hostnames: string[]
  total?: number
  items?: DashboardSegmentComputer[]
}

export type AgentTokenRow = {
  id: number
  public_id_prefix: string
  label: string | null
  allowed_hostname: string | null
  created_at: string
  revoked_at: string | null
  last_used_at: string | null
}

export type AgentTokenCreated = AgentTokenRow & { token: string }

export type AgentPairingRow = {
  id: number
  hostname: string
  status: string
  created_at: string
}

export type AgentBundleProfile = 'full' | 'custom'

export type AgentCollectPolicy = {
  mode: 'on_demand' | 'daily' | 'weekly'
  time_hhmm: string
  weekday: number
  timezone: string
  generation: number
  last_reason: string
  poll_minutes: number
  helpdesk_shortcut?: boolean
  modules?: Record<string, boolean> | null
}

export type AgentCollectPolicyUpdate = {
  mode: AgentCollectPolicy['mode']
  time_hhmm: string
  weekday: number
  timezone: string
  poll_minutes: number
  helpdesk_shortcut?: boolean
  modules?: Record<string, boolean>
}

export type AgentCollectHolds = {
  fleet: boolean
  hosts: string[]
}

export type AgentCollectHoldUpdate = {
  fleet?: boolean
  pause?: string[]
  resume?: string[]
  resume_all?: boolean
}

export type AgentBundleLanIp = {
  ip: string | null
  candidates: string[]
}

export type AgentBundleTarget = 'windows' | 'linux'

export type AgentBundleCreateBody = {
  server_url: string
  target?: AgentBundleTarget
  profile?: AgentBundleProfile
  create_token?: boolean
  token_label?: string | null
  allowed_hostname?: string | null
  existing_token?: string | null
  modules?: Partial<Record<string, boolean>>
  schedule?: {
    enabled?: boolean
    mode?: 'DAILY' | 'WEEKLY' | 'MONTHLY'
    time?: string
    weekday?: string
    task_name?: string
  }
  audit_interval_seconds?: number | null
}

export type LinuxInstallCommand = {
  command: string
  token: string
}

export type LinuxSshInstallResult = {
  ok: boolean
  exit_code: number
  output: string
  token?: string
}

export type WindowsWinrmInstallResult = {
  ok: boolean
  exit_code: number
  output: string
  token?: string
  installed?: number
  failed?: number
  stopped?: boolean
  results?: { hostname: string; host: string; ok: boolean; detail: string }[]
}

export type SearchResult = {
  entity_type: string
  entity_id: number
  title: string
  snippet: string | null
  score: number
  match_kind: 'exact' | 'prefix' | 'partial' | 'full_text' | 'fuzzy'
  metadata: Record<string, unknown>
}

export type SearchResponse = {
  query: string
  items: SearchResult[]
}

export type ServerAuditHost = {
  id: number
  hostname: string
  label: string | null
  notes: string | null
  enabled: boolean
  interval_minutes: number
  interval_seconds: number
  collect_requested: boolean
  journal_mode: 'off' | 'errors' | 'all'
  journal_lines: number
  retain_days: number
  computer_id: number | null
  ip_address: string | null
  os_summary: string | null
  latest_cpu_temp_c: number | null
  latest_gpu_temp_c: number | null
  latest_cpu_percent: number | null
  latest_mem_percent: number | null
  latest_disk_percent: number | null
  latest_load_1: number | null
  last_sample_at: string | null
  created_at: string | null
}

export type ServerAuditPoint = {
  collected_at: string
  cpu_temp_c: number | null
  gpu_temp_c: number | null
  cpu_used_percent: number | null
  load_1: number | null
  mem_used_percent: number | null
  swap_used_percent: number | null
  disk_used_percent: number | null
  net_rx_bps: number | null
  net_tx_bps: number | null
  uptime_sec: number | null
}

export type ServerAuditDetail = ServerAuditHost & {
  payload: Record<string, unknown>
  points: ServerAuditPoint[]
  payload_in_range: boolean
}

export type ServerAuditJobAction =
  | 'status'
  | 'test'
  | 'read'
  | 'restart'
  | 'write'
  | 'units'
  | 'show'
  | 'list'
  | 'docker'
  | 'playbook'

export type ServerAuditJob = {
  id: number
  action: ServerAuditJobAction | string
  target: string
  status: 'pending' | 'leased' | 'done' | 'failed' | 'expired' | string
  exit_code: number | null
  output: string | null
  requested_by: string | null
  created_at: string | null
  finished_at: string | null
}

export type ServerAuditActionCatalog = {
  tests: string[]
  restart: string[]
  read: string[]
  write_prefixes: string[]
  llm_units?: string[]
  model_roots?: string[]
  list_prefixes?: string[]
  compose_prefixes?: string[]
}

export type LlmGpu = {
  index: number
  name: string
  util_percent: number | null
  mem_used_mb: number | null
  mem_total_mb: number | null
  temp_c: number | null
  power_w: number | null
  collected_at: string | null
}

export type LlmRpc = {
  unit: string | null
  port: number | null
  listening: boolean | null
  active: boolean | null
  vram_total_mb: number | null
  vram_used_mb: number | null
}

export type LlmLayers = {
  local_layers: number | null
  remote_layers: number | null
  total_layers: number | null
  source: 'journal' | 'config' | 'unknown' | string
  detail?: string
}

export type LlmNode = {
  id: number
  host_id: number
  hostname: string
  label: string | null
  ip_address: string | null
  role: 'central' | 'worker' | string
  online: boolean
  sample_age_sec: number | null
  metrics_url: string | null
  chat_base_url: string | null
  rpc_ports: number[]
  model_dir: string
  model: string | null
  metrics_configured: boolean
  metrics_ok: boolean
  metrics_age_sec: number | null
  speeds: {
    prompt_tokens_seconds: number | null
    predicted_tokens_seconds: number | null
    tokens_predicted_total: number | null
    prompt_tokens_total: number | null
  }
  layers: LlmLayers
  gpus: LlmGpu[]
  rpc: LlmRpc[]
  models: Array<{ path: string; size?: number; name?: string }>
  gpu_series?: LlmCluster['gpu_series']
}

export type LlmCluster = {
  nodes: LlmNode[]
  aggregate: {
    vram_used_mb: number
    vram_total_mb: number
    nodes_online: number
    nodes_total: number
    model: string | null
    status: 'ok' | 'degraded' | 'down' | string
    predicted_tokens_seconds: number | null
    prompt_tokens_seconds: number | null
  }
  series: Array<{ t: string | null; prompt_tokens_seconds: number | null; predicted_tokens_seconds: number | null }>
  gpu_series: Array<{ t: string | null; index: number; util_percent: number | null; mem_used_mb: number | null; temp_c: number | null; power_w: number | null }>
  health: {
    status: string
    checked_at: string
    llama: {
      configured: boolean
      reachable: boolean
      metrics_age_sec: number | null
      model: string | null
      detail: string | null
    }
    rpc: Array<LlmRpc & { hostname?: string | null; role?: string | null }>
  }
}

export type LlmAuditRow = {
  id: number
  username: string
  host_id: number | null
  node_id: number | null
  action: string
  target: string
  params: Record<string, unknown>
  job_id: number | null
  created_at: string | null
}

export type LlmAuditHostOption = {
  id: number
  hostname: string
  label: string | null
  enabled: boolean
  ip_address: string | null
  last_sample_at: string | null
}

export type FleetEventRow = {
  id: number
  created_at: string
  kind: string
  subject: string
  summary: string
}

export type LlmServerSetting = {
  id: string
  label: string
  base_url: string
}

export type AiPurpose = 'chat' | 'embed' | 'tickets' | 'bitrix_bot'

export type AiEndpointRow = {
  id: string
  key: string
  label: string
  base_url: string
  enabled: boolean
  notes: string | null
}

export type AiRoleRow = {
  purpose: AiPurpose | string
  endpoint_key: string
  model: string
  system_prompt: string
  enabled: boolean
  resolved?: {
    base_url: string
    model: string
    endpoint_key: string
    endpoint_label: string
    inherited_from: string | null
  }
}

export type AiAgentsBundle = {
  purposes: AiPurpose[]
  endpoints: AiEndpointRow[]
  roles: AiRoleRow[]
}

export type WikiRagIndexSettings = {
  auto_index: boolean
  embed_model: string
  embed_base_url: string
  llm_servers: LlmServerSetting[]
  llm_servers_configured: boolean
  lm_context_tokens: number
  effective_lm_context_tokens: number
  system_prompt: string
  system_prompt_default: string
}

export type WikiRagIndexStatus = {
  pending: number
  ready: number
  error: number
  total: number
  queue_size: number
  active_id: number | null
  indexing: boolean
  pending_ids: number[]
}

export type WikiRagMapNode = {
  id: string
  parent: string | null
  kind: 'root' | 'folder' | 'document' | string
  label: string
  path: string
  document_id: number | null
  index_status: string | null
  chunk_count: number
  docs: number
  ready: number
  pending: number
  error: number
  sections?: string[]
}

export type WikiRagMapLink = {
  source: string
  target: string
}

export type WikiRagMap = {
  truncated: boolean
  nodes: WikiRagMapNode[]
  links?: WikiRagMapLink[]
}

export type WikiRagSketchBlock = {
  id: string
  title: string
  kind: string
  lane: string
  detail: string
}

export type WikiRagSketchLink = {
  source: string
  target: string
  label: string
}

export type WikiRagBoardCard = {
  id: string
  title: string
  kind: string
  section: string
  status: string
  tier: number
  detail: string
  fields?: Record<string, string>
  doc_id?: number | null
  last_change?: string
}

export type WikiRagBoard = {
  built_at?: string | null
  counts: { entities?: number; active?: number; changed?: number; conflicts?: number; sources?: number }
  mermaid?: string
  map?: { id: string; title: string; nodes: { id: string; title: string; status: string; kind: string }[] }[]
  columns: { id: string; cards: WikiRagBoardCard[] }[]
}

export type WikiRagAtlasNode = {
  id: string
  title: string
  kind: string
  section: string
  group: string
  status: string
  detail: string
  doc_id?: number | null
  fields?: Record<string, string>
  last_change?: string
}

export type WikiRagAtlas = WikiRagBoard & {
  markdown?: string
  documents?: { id: number; filename: string; index_status?: string; chunk_count?: number; group?: string }[]
  graph?: {
    nodes: WikiRagAtlasNode[]
    edges: { source: string; target: string; label?: string }[]
  }
}

export type WikiRagSketch = {
  title: string
  note: string
  blocks: WikiRagSketchBlock[]
  links: WikiRagSketchLink[]
  updated_at?: string | null
  checked_at?: string | null
  warning?: string
}

export type WikiRagDocumentRow = {
  id: number
  original_filename: string
  mime_type: string | null
  size_bytes: number
  comment: string | null
  uploaded_by_id: number
  uploaded_by_username: string
  created_at: string
  updated_at: string
  indexed_at?: string | null
  index_status?: string
  index_error?: string | null
  chunk_count?: number
}

export type WikiRagDocContent = {
  id: number
  original_filename: string
  kind: string
  editable: boolean
  content: string | null
  preview_url: string | null
  truncated: boolean
  hint: string | null
}

export type WikiRagPassage = {
  chunk_index: number
  section: string
  content: string
}

export type WikiRagPassages = {
  document_id: number
  truncated: boolean
  passages: WikiRagPassage[]
}

export type WikiRagLmStudioStatus = {
  ok: boolean
  models: string[]
  detail?: string | null
  selected_model?: string | null
  base_url?: string | null
  provider?: string | null
  proxy_bypass?: boolean | null
}

export type WikiRagCoraxImportResult = {
  document: WikiRagDocumentRow
  documents?: WikiRagDocumentRow[]
  computers: number
  requests: number
  tags: number
  chars: number
  files?: number
  created: boolean
}

export type WikiRagChatParsed = {
  answer?: string
  confidence?: 'low' | 'medium' | 'high' | string
  sources?: {
    document_id: number
    filename: string
    excerpt: string
    kind?: string
    label?: string
    chunk_index?: number
    hostname?: string
    computer_id?: number
    source_table?: string
    score?: number
  }[]
  follow_up_questions?: string[]
  suggested_actions?: { type: string; label: string; detail: string }[]
}

export type WikiRagChatResponse = {
  ok: boolean
  raw?: string | null
  parsed?: WikiRagChatParsed | null
  model?: string | null
  error?: string | null
  meta?: {
    mode?: string
    total_chars?: number
    documents?: { id: number; filename: string; chars: number }[]
    corax?: { computers?: number; requests?: number; tags?: number; chars?: number }
    sources?: WikiRagChatParsed['sources']
    lm_base_url?: string
    proxy_bypass?: boolean
    provider?: string
    model?: string | null
    chat_mode?: 'ask' | 'agent' | string
    llm?: {
      provider?: string
      completion_tokens?: number
      tokens_per_second?: number
      finish_reason?: string | null
    } | null
    goal?: {
      text?: string
      focus?: string
      ticket_id?: string | null
      hostname?: string | null
      intent?: string
      playbook?: string
      prohibitions?: string[]
    } | string
    acceptance?: {
      predicate_id?: string
      passed?: boolean
      evidence?: {
        ticket_id?: string | null
        hostname?: string | null
        intent?: string
        playbook?: string
        missing?: { tool: string; filter?: string }[]
        prohibitions?: string[]
        blocked_reason?: string
      }
    } | null
    complete?: boolean
    file?: { name?: string; mime?: string; base64?: string } | null
    draft?: {
      ticket_id?: string | null
      summary?: string
      draft_hash?: string
      steps?: { text?: string; manual?: boolean; check?: { tool?: string; expect?: string } | null }[]
      proposed_transition?: { from?: string; to?: string; actor?: string } | null
      operator_must_confirm?: boolean
    } | null
    session?: {
      last_ticket_id?: string
      last_hostname?: string
      last_playbook?: string
    } | null
    trace?: WikiRagAgentStep[]
  } | null
}

export type WikiRagChatPreview = {
  mode: string
  documents: { id: number; filename: string; chars: number }[]
  messages: { role: string; content: string }[]
  total_chars: number
  hint?: string | null
}

export type WarehousePreset = {
  key: string
  name: string
  group: 'components' | 'network' | 'other' | string
  default_tracking: 'unit' | 'lot' | string
}

export type WarehouseRoom = {
  id: number
  title: string
  sort_order: number
  notes: string | null
  item_count: number
  created_at: string | null
  updated_at: string | null
}

export type WarehouseStockItem = {
  id: number
  room_id: number
  preset_key: string
  preset_name: string | null
  name: string
  tracking_mode: 'unit' | 'lot' | string
  quantity: number
  quantity_available: number
  internal_code: string | null
  status: string
  condition: 'new' | 'used' | 'defective' | string
  manufacturer: string | null
  external_id: string | null
  serial_number: string | null
  batch_label: string | null
  attributes_json: string | null
  notes: string | null
  created_by_id: number | null
  created_at: string | null
  updated_at: string | null
}

export type WarehouseStockItemCreate = {
  room_id: number
  preset_key?: string
  name: string
  tracking_mode?: 'unit' | 'lot'
  quantity?: number
  internal_code?: string | null
  condition?: 'new' | 'used' | 'defective'
  manufacturer?: string | null
  serial_number?: string | null
  batch_label?: string | null
  attributes_json?: string | null
  notes?: string | null
  auto_code?: boolean
}

export type WarehouseMovement = {
  id: number
  item_id: number
  item_name: string | null
  item_code: string | null
  manufacturer: string | null
  tracking_mode: string | null
  movement_kind: string
  quantity: number
  from_room_id: number | null
  to_room_id: number | null
  from_room_title: string | null
  to_room_title: string | null
  service_request_id: number | null
  computer_id: number | null
  comment: string | null
  created_by_id: number | null
  created_by_name: string | null
  created_at: string | null
}

export type PrinterSupply = {
  name: string
  level_percent: number | null
  level_raw: number | null
  max_capacity: number | null
}

export type NetworkPrinter = {
  id: number
  name: string
  driver_name: string | null
  port_name: string | null
  ip_address: string | null
  is_network: boolean
  is_shared: boolean
  is_default: boolean
  agent_status: string | null
  work_offline: boolean | null
  poll_status: string | null
  computer_id: number | null
  computer_hostname: string | null
  location: string | null
  notes: string | null
  source: string
  snmp_model: string | null
  printer_kind?: string | null
  serial_number?: string | null
  snmp_sys_name?: string | null
  page_count: number | null
  supplies: PrinterSupply[]
  toner_min_percent?: number | null
  last_seen_at: string | null
  last_poll_at: string | null
  last_snmp_at: string | null
  snmp_status: string | null
  snmp_error: string | null
  created_at: string | null
  updated_at: string | null
}

export type NetworkPrinterCreate = {
  name: string
  ip_address: string
  location?: string | null
  notes?: string | null
}

export type PrinterPollResult = {
  polled: number
  online: number
  offline: number
  skipped: number
  snmp_ok: number
  snmp_error: number
  duration_ms: number
  triggered_by: string
  total_in_db: number
  with_ip: number
  without_ip: number
  discovered: number
  discovery_created: number
  discovery_updated: number
  message: string
}

export type PrinterSnmpDiscoveryResult = {
  scanned: number
  found: number
  created: number
  updated: number
  errors: number
  duration_ms: number
  networks: string[]
  message: string
}

export type PrinterCleanupResult = {
  deleted_noise: number
  deleted_no_ip: number
  deleted_duplicates: number
  keys_fixed: number
  remaining: number
}

export type PrinterPollConfig = {
  poll_enabled: boolean
  poll_interval_minutes: number
  snmp_enabled: boolean
  snmp_community: string
  snmp_community_set: boolean
  snmp_timeout_seconds: number
  ping_timeout_ms: number
  poll_concurrency: number
  last_run_at: string | null
}

export type PrinterPollConfigUpdate = {
  poll_enabled?: boolean
  poll_interval_minutes?: number
  snmp_enabled?: boolean
  snmp_community?: string
  snmp_timeout_seconds?: number
  ping_timeout_ms?: number
  poll_concurrency?: number
}

export type PrinterSchedulerStatus = {
  scheduler_active: boolean
  running_now: boolean
  poll_enabled: boolean
  poll_interval_minutes: number
  next_run_at: string | null
  last_run_at: string | null
  last_run_summary: PrinterPollResult | null
}

export type NetworkDeviceInterface = {
  if_index: string
  name: string | null
  descr: string | null
  if_type: number | null
  oper_status: string | null
  admin_status?: string | null
  speed: number | null
  mac: string | null
  alias?: string | null
}

export type NetworkDeviceNeighbor = {
  protocol: string
  remote_name: string | null
  remote_port: string | null
  remote_descr: string | null
  remote_ip: string | null
  local_if_index: string | null
  local_port: string | null
  remote_chassis?: string | null
}

export type NetworkDeviceFdb = {
  mac: string
  port: string | null
  if_index: string | null
  vlan?: number | null
}

export type NetworkDevice = {
  id: number
  ip_address: string
  hostname: string | null
  sys_name: string | null
  sys_descr: string | null
  sys_object_id: string | null
  device_type: string
  /** UI role: gateway | dns | infra | switch | router | … */
  role: string
  vendor: string | null
  location: string | null
  snmp_status: string | null
  snmp_error: string | null
  last_snmp_at: string | null
  last_seen_at: string | null
  interfaces: NetworkDeviceInterface[]
  neighbors: NetworkDeviceNeighbor[]
  fdb: NetworkDeviceFdb[]
  extras: Record<string, unknown>
  source: string
  notes: string | null
  network_name?: string | null
  agent_installed?: boolean
  computer_id?: number | null
  computer_hostname?: string | null
  panel_status?: string | null
  zabbix?: { hostid: string; name?: string | null; status?: number | null; ip?: string | null } | null
  port_count?: number | null
  neighbor_count?: number
  created_at: string | null
  updated_at: string | null
}

export type NetworkJobStatus = {
  running: boolean
  kind: string
  phase: string
  progress: number
  message: string
  started_at: string | null
  finished_at: string | null
  last_result: Record<string, unknown>
  error: string | null
}

export type ServiceRequestImportStatus = {
  running: boolean
  kind: 'glpi_csv' | 'corax_json' | null
  phase: 'idle' | 'parsing' | 'importing' | 'done' | 'error'
  progress: number
  message: string
  filename: string | null
  rows_total: number
  processed: number
  created: number
  updated: number
  skipped: number
  errors_count: number
  errors_sample: string[]
  started_at: string | null
  finished_at: string | null
  error: string | null
}

export type NetworkDeviceCreate = {
  ip_address: string
  hostname?: string | null
  device_type?: string | null
  location?: string | null
  notes?: string | null
}

export type NetworkDiscoveryResult = {
  scanned: number
  found: number
  created: number
  updated: number
  skipped: number
  errors: number
  duration_ms: number
  networks: string[]
  message: string
}

export type NetworkPollResult = {
  polled: number
  online: number
  offline: number
  snmp_ok: number
  snmp_error: number
  duration_ms: number
  discovered: number
  discovery_created: number
  discovery_updated: number
  links_devices: number
  links_computers: number
  message: string
  networks: string[]
}

export type NetworkPollConfig = {
  poll_enabled: boolean
  poll_interval_minutes: number
  snmp_community: string
  snmp_community_set: boolean
  snmp_timeout_seconds: number
  poll_concurrency: number
  cidr_list: string[]
  ping_cidr_list: string[]
  ping_prefix: number
  ping_timeout_ms: number
  ping_gap_ms: number
  last_run_at: string | null
}

export type NetworkPollConfigUpdate = {
  poll_enabled?: boolean
  poll_interval_minutes?: number
  snmp_community?: string
  snmp_timeout_seconds?: number
  poll_concurrency?: number
  cidr_list?: string[]
  ping_cidr_list?: string[]
  ping_prefix?: number
  ping_timeout_ms?: number
  ping_gap_ms?: number
}

export type NetworkTopologyNode = {
  id: string
  kind: string
  ref_id: number
  label: string
  device_type: string | null
  ip_address: string | null
  vendor: string | null
  snmp_status: string | null
  role?: string | null
  ip_addresses?: string[]
  ip_forwarding?: boolean | null
}

export type NetworkTopologyEdge = {
  id: string
  source: string
  target: string
  link_type: string
  local_port: string | null
  remote_port: string | null
  confidence: number
}

export type NetworkTopology = {
  nodes: NetworkTopologyNode[]
  edges: NetworkTopologyEdge[]
}

export type NetworkMapScenePayload = {
  version: 1
  groups: Array<{
    id: string
    title: string
    kind: 'room' | 'rack' | 'subnet'
    x: number
    y: number
    width: number
    height: number
    collapsed?: boolean
    cidr?: string | null
  }>
    nodes: Array<{
    id: string
    stencil: string
    x: number
    y: number
    parentGroupId?: string | null
    bind?: { type: string; id: number } | null
    label?: string | null
    imageSrc?: string | null
    width?: number | null
    height?: number | null
  }>
  edges: Array<{
    id: string
    source: string
    target: string
    local_port?: string | null
    remote_port?: string | null
    link_type?: string | null
  }>
  hiddenNodeIds: string[]
  viewport?: { x: number; y: number; zoom: number } | null
}

export type NetworkMapSceneDto = {
  id: number
  title: string
  scene: NetworkMapScenePayload
  updated_at: string | null
  updated_by: number | null
  node_count?: number
  edge_count?: number
}

export type NetworkMapSceneMeta = {
  id: number
  title: string
  updated_at: string | null
  node_count: number
  edge_count: number
}

export type NetworkMapLiveItem = {
  type: string
  id: number
  label: string | null
  ip: string | null
  vendor: string | null
  status: string | null
  missing: boolean
  port_count?: number | null
  ports?: Array<{ id: string; name: string; up?: boolean | null }>
}

export type NetworkMapLiveOut = {
  items: NetworkMapLiveItem[]
}

export type NetworkLinkDto = {
  id: number
  from_type: string
  from_id: number
  to_type: string
  to_id: number
  link_type: string
  local_port: string | null
  remote_port: string | null
  confidence: number
}
