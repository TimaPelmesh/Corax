import {
  API_BASE,
  API_PREFIX,
  WIKIRAG_IMPORT_TIMEOUT_MS,
  WIKIRAG_LM_TIMEOUT_MS,
  apiUrl,
  getCookie,
  request,
  requestTimeoutMessage,
} from './api/client'

function liveWebSocketUrl(path: string): string {
  if (API_BASE) {
    const base = API_BASE.startsWith('http') ? API_BASE : `http://${API_BASE}`
    const u = new URL(base)
    u.protocol = u.protocol === 'https:' ? 'wss:' : 'ws:'
    const root = u.pathname.replace(/\/$/, '')
    u.pathname = `${root}${path}`
    u.search = ''
    u.hash = ''
    return u.toString()
  }
  const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
  return `${proto}//${window.location.host}${path}`
}

/** WebSocket для онлайн-присутствия и уведомлений об изменениях карты этажа. */
export function diagramLiveWebSocketUrl(diagramId: number): string {
  return liveWebSocketUrl(`${API_PREFIX}/diagrams/${diagramId}/live`)
}

/** WebSocket совместного редактирования карты сети. Отдельный канал, не этажи здания. */
export function networkMapLiveWebSocketUrl(sceneId: number): string {
  return liveWebSocketUrl(`${API_PREFIX}/network/map-scenes/${sceneId}/live`)
}

export function llmLiveWebSocketUrl(): string {
  return liveWebSocketUrl(`${API_PREFIX}/llm/live`)
}

export type AssistSession = {
  id: string
  hostname: string
  admin_name: string
  status: string
}

export function assistLiveWebSocketUrl(sessionId: string): string {
  return liveWebSocketUrl(`${API_PREFIX}/assist/sessions/${sessionId}/live`)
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
  kind: 'goal' | 'plan' | 'tool' | 'observe' | 'critique' | 'answer' | string
  title: string
  detail?: string
  status?: 'running' | 'done' | 'failed' | string
  iteration?: number
}

async function streamWikiRagSse(
  path: string,
  body: object,
  callbacks: {
    onMeta?: (meta: WikiRagChatResponse['meta']) => void
    onProgress?: (progress: WikiRagProgress) => void
    onStep?: (step: WikiRagAgentStep) => void
    onDelta: (text: string) => void
    onDone: (response: WikiRagChatResponse) => void
  },
): Promise<void> {
  const headers = new Headers({ 'Content-Type': 'application/json', Accept: 'text/event-stream' })
  const csrf = getCookie('csrf_token')
  if (csrf) headers.set('X-CSRF-Token', csrf)
  const ctrl = new AbortController()
  const tid = window.setTimeout(() => ctrl.abort(), WIKIRAG_LM_TIMEOUT_MS)
  try {
    const res = await fetch(apiUrl(`${API_PREFIX}${path}`), {
      method: 'POST',
      credentials: 'include',
      headers,
      body: JSON.stringify(body),
      signal: ctrl.signal,
    })
    if (!res.ok || !res.body) {
      const detail = await res.text().catch(() => res.statusText)
      throw new Error(detail || res.statusText)
    }
    const reader = res.body.getReader()
    const decoder = new TextDecoder()
    let buffer = ''
    const dispatch = (packet: string) => {
      const event = /^event:\s*(.+)$/m.exec(packet)?.[1]?.trim()
      const dataLine = /^data:\s*(.+)$/m.exec(packet)?.[1]
      if (!event || !dataLine) return
      let data: Record<string, unknown>
      try {
        data = JSON.parse(dataLine) as Record<string, unknown>
      } catch {
        return
      }
      if (event === 'meta') callbacks.onMeta?.((data as { meta?: WikiRagChatResponse['meta'] }).meta ?? (data as WikiRagChatResponse['meta']))
      if (event === 'progress') callbacks.onProgress?.(data as WikiRagProgress)
      if (event === 'step') callbacks.onStep?.(data as WikiRagAgentStep)
      if (event === 'delta' && typeof data.text === 'string') callbacks.onDelta(data.text)
      if (event === 'done') callbacks.onDone(data as WikiRagChatResponse)
      if (event === 'error') throw new Error(typeof data.error === 'string' ? data.error : 'Ошибка потока модели')
    }
    while (true) {
      const { done, value } = await reader.read()
      buffer += decoder.decode(value ?? new Uint8Array(), { stream: !done })
      let end = buffer.indexOf('\n\n')
      while (end >= 0) {
        dispatch(buffer.slice(0, end))
        buffer = buffer.slice(end + 2)
        end = buffer.indexOf('\n\n')
      }
      if (done) break
    }
  } catch (e) {
    if (e instanceof Error && e.name === 'AbortError') throw new Error(requestTimeoutMessage(path))
    throw e
  } finally {
    window.clearTimeout(tid)
  }
}

export function streamWikiRagChat(
  body: {
    message: string
    document_ids?: number[] | null
    history?: { role: 'user' | 'assistant'; content: string }[]
    lm_base_url?: string | null
    lm_model?: string | null
    include_corax?: boolean
    response_mode?: 'fast' | 'detailed'
    chat_mode?: 'ask' | 'agent'
    allow_writes?: boolean
    agent_state?: {
      last_ticket_id?: string
      last_hostname?: string
      last_playbook?: string
    } | null
  },
  callbacks: {
    onMeta?: (meta: WikiRagChatResponse['meta']) => void
    onProgress?: (progress: WikiRagProgress) => void
    onStep?: (step: WikiRagAgentStep) => void
    onDelta: (text: string) => void
    onDone: (response: WikiRagChatResponse) => void
  },
): Promise<void> {
  return streamWikiRagSse('/wiki-rag/chat/stream', body, callbacks)
}

/** Публичный поиск инструкций. В теле нет документов и флага include_corax. */
export function streamWikiRagResearch(
  body: {
    message: string
    history?: { role: 'user' | 'assistant'; content: string }[]
    lm_base_url?: string | null
    lm_model?: string | null
  },
  callbacks: {
    onMeta?: (meta: WikiRagChatResponse['meta']) => void
    onProgress?: (progress: WikiRagProgress) => void
    onStep?: (step: WikiRagAgentStep) => void
    onDelta: (text: string) => void
    onDone: (response: WikiRagChatResponse) => void
  },
): Promise<void> {
  return streamWikiRagSse('/wiki-rag/research/stream', body, callbacks)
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

/** Защита от устаревшего/обрезанного JSON: без этого React падает с белым экраном при undefined[].map */
export function normalizeDashboardSummary(raw: DashboardSummary): DashboardSummary {
  const total = raw.computers_total ?? 0
  const online = raw.computers_online ?? 0
  const offline = raw.computers_offline ?? 0
  return {
    computers_total: total,
    computers_online: online,
    computers_offline: offline,
    computers_unknown: raw.computers_unknown ?? Math.max(0, total - online - offline),
    software_installations_total: raw.software_installations_total ?? 0,
    software_unique_titles: raw.software_unique_titles ?? 0,
    tags_in_directory: raw.tags_in_directory ?? 0,
    snmp_printers_total: raw.snmp_printers_total ?? raw.workstation_printers_total ?? 0,
    service_requests_total: raw.service_requests_total ?? 0,
    service_requests_active: raw.service_requests_active ?? 0,
    service_requests_overdue: raw.service_requests_overdue ?? 0,
    service_requests_on_time_pct:
      raw.service_requests_on_time_pct == null || Number.isNaN(Number(raw.service_requests_on_time_pct))
        ? null
        : Math.max(0, Math.min(100, Math.round(Number(raw.service_requests_on_time_pct)))),
    service_requests_avg_close_hours:
      raw.service_requests_avg_close_hours == null || Number.isNaN(Number(raw.service_requests_avg_close_hours))
        ? null
        : Number(raw.service_requests_avg_close_hours),
    service_requests_by_status: raw.service_requests_by_status ?? [],
    service_requests_closed_granularity: raw.service_requests_closed_granularity || 'day',
    service_requests_closed_series: Array.isArray(raw.service_requests_closed_series)
      ? raw.service_requests_closed_series.map((p) => ({
          date: String(p.date),
          count: Number(p.count) || 0,
          cumulative: Number(p.cumulative) || 0,
        }))
      : [],
    by_os: raw.by_os ?? [],
    by_manufacturer: raw.by_manufacturer ?? [],
    by_system_model: raw.by_system_model ?? [],
    ram_buckets: raw.ram_buckets ?? [],
    top_cpu: raw.top_cpu ?? [],
    top_software: raw.top_software ?? [],
    browsers: raw.browsers ?? [],
    office_suites: raw.office_suites ?? [],
    top_monitors: raw.top_monitors ?? [],
    peripheral_kinds: raw.peripheral_kinds ?? [],
    top_peripherals: raw.top_peripherals ?? [],
    top_disk_devices: Array.isArray(raw.top_disk_devices) ? raw.top_disk_devices : [],
    physical_disks_total: raw.physical_disks_total ?? 0,
    physical_disks_by_media: raw.physical_disks_by_media ?? [],
    physical_disks_by_size: raw.physical_disks_by_size ?? [],
    physical_disks_by_variant: raw.physical_disks_by_variant ?? [],
    upcoming_notes: Array.isArray(raw.upcoming_notes) ? raw.upcoming_notes : [],
    notes_total: raw.notes_total ?? 0,
  }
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
}

export type AgentCollectPolicyUpdate = {
  mode: AgentCollectPolicy['mode']
  time_hhmm: string
  weekday: number
  timezone: string
  poll_minutes: number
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

export const api = {
  health: () => request<{ status: string; api: string }>(`${API_PREFIX}/health`),

  login: async (username: string, password: string) => {
    const call = () =>
      request<{ ok: boolean; access_token: string | null }>(`${API_PREFIX}/auth/login/json`, {
        method: 'POST',
        json: { username, password, return_token: false },
      })
    try {
      return await call()
    } catch (error) {
      const message = error instanceof Error ? error.message : ''
      if (!message.includes('временно') && !message.includes('не завершил операцию')) throw error
      await new Promise((resolve) => window.setTimeout(resolve, 700))
      return call()
    }
  },

  logout: () => request<{ ok: boolean }>(`${API_PREFIX}/auth/logout`, { method: 'POST' }),

  me: () => request<User>(`${API_PREFIX}/auth/me`),

  myAvatar: () => request<{ avatar_data: string | null }>(`${API_PREFIX}/auth/avatar`),

  searchCatalog: (q: string, opts?: { types?: string[]; limit?: number; signal?: AbortSignal }) => {
    const p = new URLSearchParams({ q })
    for (const type of opts?.types ?? []) p.append('types', type)
    if (opts?.limit != null) p.set('limit', String(opts.limit))
    p.set('headline', 'false')
    return request<SearchResponse>(`${API_PREFIX}/search?${p}`, { signal: opts?.signal })
  },

  reindexCatalog: () =>
    request<{ ok: boolean; indexed: Record<string, number> }>(`${API_PREFIX}/search/reindex`, {
      method: 'POST',
    }),

  dashboardSummary: async () =>
    normalizeDashboardSummary(await request<DashboardSummary>(`${API_PREFIX}/dashboard/summary`)),

  fleetEvents: (kind?: string) => {
    const q = kind && kind !== 'all' ? `?kind=${encodeURIComponent(kind)}` : ''
    return request<FleetEventRow[]>(`${API_PREFIX}/events${q}`)
  },

  settingsBoard: () => request<{ items: SettingsBoardItem[] }>(`${API_PREFIX}/settings/board`),

  dashboardNavBadges: () => request<DashboardNavBadges>(`${API_PREFIX}/dashboard/nav-badges`),

  dashboardCalendar: (month: string) =>
    request<DashboardCalendarItem[]>(`${API_PREFIX}/dashboard/calendar?month=${encodeURIComponent(month)}`),

  riskOverview: () => request<RiskOverview>(`${API_PREFIX}/risks/overview`),

  riskHistory: (limit?: number) => {
    const p = new URLSearchParams()
    if (limit != null) p.set('limit', String(limit))
    const qs = p.toString()
    return request<RiskHistory>(`${API_PREFIX}/risks/history${qs ? `?${qs}` : ''}`)
  },

  riskFindingAction: (body: {
    finding_id: string
    status: 'open' | 'acknowledged' | 'ignored'
    note?: string | null
  }) =>
    request<{ ok: boolean; finding_id: string; status: string }>(`${API_PREFIX}/risks/findings/actions`, {
      method: 'POST',
      json: body,
    }),

  riskAiInsights: (body: {
    base_url?: string
    model?: string
    response_mode?: 'fast' | 'detailed'
    force?: boolean
  }) =>
    request<RiskAiInsight>(`${API_PREFIX}/risks/ai-insights`, {
      method: 'POST',
      json: body,
      timeout_ms: WIKIRAG_LM_TIMEOUT_MS,
    }),

  softwareCatalog: (q?: string, limit?: number) => {
    const p = new URLSearchParams()
    if (q !== undefined && q !== '') p.set('q', q)
    if (limit != null) p.set('limit', String(limit))
    const qs = p.toString()
    return request<SoftwareCatalogRow[]>(
      `${API_PREFIX}/dashboard/software-catalog${qs ? `?${qs}` : ''}`,
    )
  },

  softwareHosts: (name: string) => {
    const p = new URLSearchParams()
    p.set('name', name)
    return request<SoftwareInstallHosts>(`${API_PREFIX}/dashboard/software-hosts?${p}`)
  },

  catalog: (kind: CatalogKind, q?: string, limit?: number) => {
    const p = new URLSearchParams()
    p.set('kind', kind)
    if (q !== undefined && q !== '') p.set('q', q)
    if (limit != null) p.set('limit', String(limit))
    return request<SoftwareCatalogRow[]>(`${API_PREFIX}/dashboard/catalog?${p}`)
  },

  catalogHosts: (kind: CatalogKind, name: string) => {
    const p = new URLSearchParams()
    p.set('kind', kind)
    p.set('name', name)
    return request<SoftwareInstallHosts>(`${API_PREFIX}/dashboard/catalog-hosts?${p}`)
  },

  catalogFilterHosts: (filters: CatalogFilterItem[], limit?: number) =>
    request<CatalogFilterHosts>(`${API_PREFIX}/dashboard/catalog-filter-hosts`, {
      method: 'POST',
      json: { filters, limit: limit ?? 500 },
    }),

  dashboardSegmentComputers: (kind: DashboardSegmentKind, name: string, chartTitle?: string) => {
    const p = new URLSearchParams()
    p.set('kind', kind)
    p.set('name', name)
    if (chartTitle) p.set('chart_title', chartTitle)
    return request<DashboardSegmentComputers>(`${API_PREFIX}/dashboard/segment-computers?${p}`)
  },

  computers: async <V extends 'list' | 'map' | 'full' = 'list'>(
    opts?: {
      skip?: number
      limit?: number
      q?: string
      tag_ids?: number[]
      view?: V
      ping_status?: 'online' | 'offline' | 'unknown'
      sort?: 'last' | 'host' | 'ram' | 'periph'
      sort_dir?: 'asc' | 'desc'
      platform?: 'linux' | 'windows'
    },
  ): Promise<V extends 'map' ? ComputerMapListResponse : ComputerListResponse> => {
    const p = new URLSearchParams()
    if (opts?.skip != null) p.set('skip', String(opts.skip))
    if (opts?.limit != null) p.set('limit', String(opts.limit))
    if (opts?.q) p.set('q', opts.q)
    for (const id of opts?.tag_ids ?? []) p.append('tag_ids', String(id))
    if (opts?.view) p.set('view', opts.view)
    if (opts?.ping_status) p.set('ping_status', opts.ping_status)
    if (opts?.sort) p.set('sort', opts.sort)
    if (opts?.sort_dir) p.set('sort_dir', opts.sort_dir)
    if (opts?.platform) p.set('platform', opts.platform)
    const qs = p.toString()
    if (opts?.view === 'map') {
      return (await request<ComputerMapListResponse>(
        `${API_PREFIX}/computers${qs ? `?${qs}` : ''}`,
      )) as V extends 'map' ? ComputerMapListResponse : ComputerListResponse
    }
    return (await request<ComputerListResponse>(
      `${API_PREFIX}/computers${qs ? `?${qs}` : ''}`,
    )) as V extends 'map' ? ComputerMapListResponse : ComputerListResponse
  },

  computer: (id: number, opts?: { includeSoftware?: boolean }) => {
    const p = new URLSearchParams()
    if (opts?.includeSoftware === false) p.set('include_software', 'false')
    const qs = p.toString()
    return request<ComputerDetail>(`${API_PREFIX}/computers/${id}${qs ? `?${qs}` : ''}`)
  },

  computerSoftware: (id: number) =>
    request<SoftwareItem[]>(`${API_PREFIX}/computers/${id}/software`),

  computerHistory: (id: number, limit?: number) => {
    const p = new URLSearchParams()
    if (limit != null) p.set('limit', String(limit))
    const qs = p.toString()
    return request<AssetChangeLog[]>(`${API_PREFIX}/computers/${id}/history${qs ? `?${qs}` : ''}`)
  },

  wolConfig: () => request<WolConfig>(`${API_PREFIX}/computers/wol/config`),

  wolJournal: () => request<{ items: WolJournalItem[] }>(`${API_PREFIX}/computers/wol/journal`),

  updateWolConfig: (body: {
    enabled?: boolean
    allowlist_computer_ids?: number[]
    wake_user_ids?: number[]
    cooldown_seconds?: number
  }) => request<WolConfig>(`${API_PREFIX}/computers/wol/config`, { method: 'PUT', json: body }),

  tlsStatus: () => request<TlsStatus>(`${API_PREFIX}/settings/tls`),
  tlsGenerate: (body: { hostnames: string[]; days?: number; rotate_ca?: boolean }) =>
    request<TlsStatus>(`${API_PREFIX}/settings/tls/generate`, { method: 'POST', json: body }),
  tlsImport: (body: { cert_pem: string; key_pem: string }) =>
    request<TlsStatus>(`${API_PREFIX}/settings/tls/import`, { method: 'POST', json: body }),
  tlsSetMode: (mode: TlsMode | string) =>
    request<TlsStatus>(`${API_PREFIX}/settings/tls/mode`, { method: 'POST', json: { mode } }),
  tlsEnable: (enabled: boolean) =>
    request<TlsStatus>(`${API_PREFIX}/settings/tls/enable`, { method: 'POST', json: { enabled } }),
  downloadTlsCa: async (): Promise<void> => {
    const headers = new Headers()
    const csrf = getCookie('csrf_token')
    if (csrf) headers.set('X-CSRF-Token', csrf)
    const res = await fetch(apiUrl(`${API_PREFIX}/settings/tls/ca.crt`), {
      credentials: 'include',
      headers,
    })
    if (!res.ok) {
      const err = await res.json().catch(() => ({}))
      const detail = (err as { detail?: string }).detail ?? res.statusText
      throw new Error(typeof detail === 'string' ? detail : JSON.stringify(detail))
    }
    const blob = await res.blob()
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = 'corax-local-ca.crt'
    a.click()
    URL.revokeObjectURL(url)
  },

  computerWolStatus: (id: number) =>
    request<WolStatus>(`${API_PREFIX}/computers/${id}/wol-status`),

  setComputerWolAllow: (id: number, allowed: boolean) =>
    request<WolStatus>(`${API_PREFIX}/computers/${id}/wol-allow`, {
      method: 'PUT',
      json: { allowed },
    }),

  pingComputer: (id: number) =>
    request<ComputerPingResult>(`${API_PREFIX}/computers/${id}/ping`, { method: 'POST' }),

  computersPingStatus: (kick = false) =>
    request<{
      items: Array<{
        id: number
        ping_status: string | null
        last_ping_at: string | null
        ip_address: string | null
      }>
      sweep: { started?: boolean; reason?: string; mode?: string } | null
    }>(`${API_PREFIX}/computers/ping-status${kick ? '?kick=true' : ''}`),

  computersPingSweep: () =>
    request<{ started: boolean; reason: string; mode: string }>(`${API_PREFIX}/computers/ping-sweep`, {
      method: 'POST',
    }),

  wakeComputer: (id: number) =>
    request<WolWakeResult>(`${API_PREFIX}/computers/${id}/wake`, { method: 'POST' }),

  updateComputer: (
    id: number,
    body: {
      notes?: string | null
      location?: string | null
      assigned_user_id?: number | null
      tag_ids?: number[] | null
    },
  ) => request<Computer>(`${API_PREFIX}/computers/${id}`, { method: 'PATCH', json: body }),

  exportComputersCsv: async (opts?: { q?: string; tag_ids?: number[] }) => {
    const p = new URLSearchParams()
    if (opts?.q) p.set('q', opts.q)
    for (const id of opts?.tag_ids ?? []) p.append('tag_ids', String(id))
    const qs = p.toString()
    const headers = new Headers()
    const csrf = getCookie('csrf_token')
    if (csrf) headers.set('X-CSRF-Token', csrf)
    const res = await fetch(`${API_BASE}${API_PREFIX}/computers/export.csv${qs ? `?${qs}` : ''}`, {
      credentials: 'include',
      headers,
    })
    if (!res.ok) {
      const err = await res.json().catch(() => ({}))
      const detail = (err as { detail?: string }).detail ?? res.statusText
      throw new Error(typeof detail === 'string' ? detail : JSON.stringify(detail))
    }
    const blob = await res.blob()
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `computers_export_${new Date().toISOString().slice(0, 10)}.csv`
    a.click()
    URL.revokeObjectURL(url)
  },

  exportGlpiPcsCsv: async () => {
    const headers = new Headers()
    const csrf = getCookie('csrf_token')
    if (csrf) headers.set('X-CSRF-Token', csrf)
    const res = await fetch(apiUrl(`${API_PREFIX}/computers/export-glpi-pcs.csv`), { credentials: 'include', headers })
    if (!res.ok) {
      const err = await res.json().catch(() => ({}))
      const detail = (err as { detail?: string }).detail ?? res.statusText
      throw new Error(typeof detail === 'string' ? detail : JSON.stringify(detail))
    }
    const blob = await res.blob()
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = 'glpi_pcs_export.csv'
    a.click()
    URL.revokeObjectURL(url)
  },

  importGlpiPcsCsv: async (file: File) => {
    const fd = new FormData()
    fd.set('file', file)
    const headers = new Headers()
    const csrf = getCookie('csrf_token')
    if (csrf) headers.set('X-CSRF-Token', csrf)
    const res = await fetch(apiUrl(`${API_PREFIX}/computers/import-glpi-pcs-csv`), {
      method: 'POST',
      credentials: 'include',
      headers,
      body: fd,
    })
    if (!res.ok) {
      const err = await res.json().catch(() => ({}))
      const detail = (err as { detail?: string }).detail ?? res.statusText
      throw new Error(typeof detail === 'string' ? detail : JSON.stringify(detail))
    }
    return (await res.json()) as {
      filename: string
      saved_as: string
      rows_total: number
      unique_names: number
      created: number
      updated: number
      skipped: number
    }
  },

  monitors: (opts?: { assigned_user_id?: number; limit?: number }) => {
    const p = new URLSearchParams()
    if (opts?.assigned_user_id != null) p.set('assigned_user_id', String(opts.assigned_user_id))
    if (opts?.limit != null) p.set('limit', String(opts.limit))
    const qs = p.toString()
    return request<Monitor[]>(`${API_PREFIX}/monitors${qs ? `?${qs}` : ''}`)
  },

  importGlpiMonitorsCsv: async (file: File) => {
    const fd = new FormData()
    fd.set('file', file)
    const headers = new Headers()
    const csrf = getCookie('csrf_token')
    if (csrf) headers.set('X-CSRF-Token', csrf)
    const res = await fetch(apiUrl(`${API_PREFIX}/monitors/import-glpi-csv`), {
      method: 'POST',
      credentials: 'include',
      headers,
      body: fd,
    })
    if (!res.ok) {
      const err = await res.json().catch(() => ({}))
      const detail = (err as { detail?: string }).detail ?? res.statusText
      throw new Error(typeof detail === 'string' ? detail : JSON.stringify(detail))
    }
    return (await res.json()) as {
      ok: boolean
      filename: string
      rows_total: number
      created: number
      updated: number
      skipped: number
      linked_users: number
      unlinked_rows: number
    }
  },

  diagrams: () => request<Diagram[]>(`${API_PREFIX}/diagrams`),

  diagramSvgUrl: (id: number) => apiUrl(`${API_PREFIX}/diagrams/${id}/svg`),

  diagramPngUrl: (id: number) => apiUrl(`${API_PREFIX}/diagrams/${id}/png`),

  diagramExportSvgUrl: (id: number, opts?: { include_labels?: boolean }) =>
    apiUrl(
      `${API_PREFIX}/diagrams/${id}/export.svg${
        opts?.include_labels === false ? '?include_labels=false' : ''
      }`,
    ),

  diagramExportPngUrl: (id: number, opts?: { include_labels?: boolean }) =>
    apiUrl(
      `${API_PREFIX}/diagrams/${id}/export.png${
        opts?.include_labels === false ? '?include_labels=false' : ''
      }`,
    ),

  diagramExportPdfUrl: (id: number, opts?: { include_labels?: boolean }) =>
    apiUrl(
      `${API_PREFIX}/diagrams/${id}/export.pdf${
        opts?.include_labels === false ? '?include_labels=false' : ''
      }`,
    ),

  diagramExportJson: (id: number) =>
    request<{ diagram_id: number; title: string; viewBox: string | null; layout: FloorLayout }>(
      `${API_PREFIX}/diagrams/${id}/export.json`,
    ),

  exportFloorsJson: () => request<{ version: number; floors: unknown[] }>(`${API_PREFIX}/diagrams/export-floors.json`),

  importFloorsJson: async (file: File) => {
    const fd = new FormData()
    fd.set('file', file)
    const headers = new Headers()
    const csrf = getCookie('csrf_token')
    if (csrf) headers.set('X-CSRF-Token', csrf)
    const res = await fetch(apiUrl(`${API_PREFIX}/diagrams/import-floors-json`), {
      method: 'POST',
      credentials: 'include',
      headers,
      body: fd,
    })
    if (!res.ok) {
      const err = await res.json().catch(() => ({}))
      const detail = (err as { detail?: string }).detail ?? res.statusText
      throw new Error(typeof detail === 'string' ? detail : JSON.stringify(detail))
    }
    return (await res.json()) as { ok: boolean; created: number }
  },

  diagramBindings: (id: number) => request<DiagramBinding[]>(`${API_PREFIX}/diagrams/${id}/bindings`),

  replaceDiagramBindings: (id: number, bindings: Array<Omit<DiagramBinding, 'id'>>) =>
    request<{ ok: boolean; count: number }>(`${API_PREFIX}/diagrams/${id}/bindings`, {
      method: 'PUT',
      json: bindings.map((b) => ({
        shape_id: b.shape_id,
        object_type: b.object_type,
        object_id: b.object_id,
        label: b.label,
      })),
    }),

  importVisioDiagram: async (file: File) => {
    const fd = new FormData()
    fd.set('file', file)
    const headers = new Headers()
    const csrf = getCookie('csrf_token')
    if (csrf) headers.set('X-CSRF-Token', csrf)
    const res = await fetch(apiUrl(`${API_PREFIX}/diagrams/import-visio`), {
      method: 'POST',
      credentials: 'include',
      headers,
      body: fd,
    })
    if (!res.ok) {
      const err = await res.json().catch(() => ({}))
      const detail = (err as { detail?: string }).detail ?? res.statusText
      throw new Error(typeof detail === 'string' ? detail : JSON.stringify(detail))
    }
    return (await res.json()) as { ok: boolean; diagram_id: number; title: string }
  },

  importDiagramBackgroundPng: async (file: File) => {
    const fd = new FormData()
    fd.set('file', file)
    const headers = new Headers()
    const csrf = getCookie('csrf_token')
    if (csrf) headers.set('X-CSRF-Token', csrf)
    const res = await fetch(apiUrl(`${API_PREFIX}/diagrams/import-background-png`), {
      method: 'POST',
      credentials: 'include',
      headers,
      body: fd,
    })
    if (!res.ok) {
      const err = await res.json().catch(() => ({}))
      const detail = (err as { detail?: string }).detail ?? res.statusText
      throw new Error(typeof detail === 'string' ? detail : JSON.stringify(detail))
    }
    return (await res.json()) as Diagram
  },

  replaceDiagramBackgroundPng: async (id: number, file: File) => {
    const fd = new FormData()
    fd.set('file', file)
    const headers = new Headers()
    const csrf = getCookie('csrf_token')
    if (csrf) headers.set('X-CSRF-Token', csrf)
    const res = await fetch(apiUrl(`${API_PREFIX}/diagrams/${id}/background-png`), {
      method: 'PUT',
      credentials: 'include',
      headers,
      body: fd,
    })
    if (!res.ok) {
      const err = await res.json().catch(() => ({}))
      const detail = (err as { detail?: string }).detail ?? res.statusText
      throw new Error(typeof detail === 'string' ? detail : JSON.stringify(detail))
    }
    return (await res.json()) as Diagram
  },

  deleteDiagram: (id: number) => request<{ ok: boolean }>(`${API_PREFIX}/diagrams/${id}`, { method: 'DELETE' }),

  createBlankFloor: (body?: { title?: string | null; sort_order?: number | null }) =>
    request<Diagram>(`${API_PREFIX}/diagrams/floor-blank`, { method: 'POST', json: body ?? {} }),

  diagramLayout: (id: number) => request<FloorLayout>(`${API_PREFIX}/diagrams/${id}/layout`),

  saveDiagramLayout: (id: number, layout: FloorLayout) =>
    request<{ ok: boolean }>(`${API_PREFIX}/diagrams/${id}/layout`, { method: 'PUT', json: layout }),

  patchDiagramLayout: (
    id: number,
    patch: {
      rooms?: FloorRoomRect[]
      computers?: FloorComputerMarker[]
      icons?: FloorIconMarker[]
      walls?: FloorWallPolyline[]
      settings?: FloorLayoutSettings
    },
  ) => request<{ ok: boolean }>(`${API_PREFIX}/diagrams/${id}/layout`, { method: 'PATCH', json: patch }),

  patchDiagram: (id: number, body: { title?: string; sort_order?: number }) =>
    request<Diagram>(`${API_PREFIX}/diagrams/${id}`, { method: 'PATCH', json: body }),

  tags: () => request<TagBrief[]>(`${API_PREFIX}/tags`),

  createTag: (body: { name: string; color?: string | null }) =>
    request<TagBrief>(`${API_PREFIX}/tags`, { method: 'POST', json: body }),

  updateTag: (id: number, body: { name?: string; color?: string | null }) =>
    request<TagBrief>(`${API_PREFIX}/tags/${id}`, { method: 'PATCH', json: body }),

  deleteTag: (id: number) => request<void>(`${API_PREFIX}/tags/${id}`, { method: 'DELETE' }),

  requestCategories: () => request<RequestCategoryTreeNode[]>(`${API_PREFIX}/request-categories`),

  requestCategoryPaths: () => request<string[]>(`${API_PREFIX}/request-categories/paths`),

  createRequestCategory: (body: { name: string; parent_id?: number | null }) =>
    request<RequestCategoryTreeNode>(`${API_PREFIX}/request-categories`, { method: 'POST', json: body }),

  updateRequestCategory: (id: number, body: { name?: string; parent_id?: number | null; sort_order?: number }) =>
    request<RequestCategoryTreeNode>(`${API_PREFIX}/request-categories/${id}`, { method: 'PATCH', json: body }),

  deleteRequestCategory: (id: number) =>
    request<void>(`${API_PREFIX}/request-categories/${id}`, { method: 'DELETE' }),

  deleteComputer: (id: number) => request<void>(`${API_PREFIX}/computers/${id}`, { method: 'DELETE' }),

  users: () => request<User[]>(`${API_PREFIX}/users`),

  notes: () => request<NoteListItem[]>(`${API_PREFIX}/notes`),

  note: (id: number) => request<NoteRow>(`${API_PREFIX}/notes/${id}`),

  createNote: (body: {
    title?: string
    body_html?: string
    plan_start?: string | null
    plan_end?: string | null
    color?: NoteColor | null
    mark?: NoteMark | null
  }) => request<NoteRow>(`${API_PREFIX}/notes`, { method: 'POST', json: body }),

  updateNote: (
    id: number,
    body: {
      title?: string
      body_html?: string
      plan_start?: string | null
      plan_end?: string | null
      color?: NoteColor | null
      mark?: NoteMark | null
    },
    opts?: { keepalive?: boolean },
  ) => request<NoteRow>(`${API_PREFIX}/notes/${id}`, { method: 'PATCH', json: body, keepalive: opts?.keepalive }),

  deleteNote: (id: number) => request<{ ok: boolean }>(`${API_PREFIX}/notes/${id}`, { method: 'DELETE' }),

  replaceNoteShares: (id: number, shares: { user_id: number; can_edit: boolean }[]) =>
    request<NoteRow>(`${API_PREFIX}/notes/${id}/shares`, { method: 'PUT', json: { shares } }),

  calendarMarks: (from: string, to: string) =>
    request<CalendarMark[]>(
      `${API_PREFIX}/calendar-marks?from=${encodeURIComponent(from)}&to=${encodeURIComponent(to)}`,
    ),

  createCalendarMark: (body: {
    kind: CalendarMarkKind
    title?: string
    color?: NoteColor | null
    start_date: string
    end_date: string
    visibility?: CalendarMarkVisibility
    weekdays?: number[]
    month_days?: number[]
    exceptions?: string[]
  }) => request<CalendarMark>(`${API_PREFIX}/calendar-marks`, { method: 'POST', json: body }),

  updateCalendarMark: (
    id: number,
    body: {
      kind?: CalendarMarkKind
      title?: string
      color?: NoteColor | null
      start_date?: string
      end_date?: string
      visibility?: CalendarMarkVisibility
      weekdays?: number[]
      month_days?: number[]
      exceptions?: string[]
    },
  ) => request<CalendarMark>(`${API_PREFIX}/calendar-marks/${id}`, { method: 'PATCH', json: body }),

  deleteCalendarMark: (id: number) =>
    request<{ ok: boolean }>(`${API_PREFIX}/calendar-marks/${id}`, { method: 'DELETE' }),

  setUserAdmin: (id: number, is_superuser: boolean) =>
    request<User>(`${API_PREFIX}/users/${id}/admin`, { method: 'PATCH', json: { is_superuser } }),

  setUserRole: (id: number, role: 'observer' | 'editor' | 'llm-operator') =>
    request<User>(`${API_PREFIX}/users/${id}/role`, { method: 'PATCH', json: { role } }),

  deleteUser: (id: number) =>
    request<{ ok: boolean }>(`${API_PREFIX}/users/${id}/delete`, { method: 'POST' }),

  usersDirectory: () => request<UserDirectoryItem[]>(`${API_PREFIX}/users/directory`),

  // LDAP sync/status live under /users router in backend.
  ldapStatus: () => request<{ configured: boolean }>(`${API_PREFIX}/users/admin/ldap/status`),

  ldapSync: () =>
    request<LdapSyncResult>(`${API_PREFIX}/users/admin/ldap/sync`, {
      method: 'POST',
      timeout_ms: 180_000,
    }),

  bitrix24ImportUsers: () =>
    request<Bitrix24ImportResult>(`${API_PREFIX}/users/admin/bitrix24/import`, {
      method: 'POST',
      timeout_ms: 120_000,
    }),

  ldapConfig: () => request<LdapConfig>(`${API_PREFIX}/settings/ldap`),

  updateLdapConfig: (body: {
    enabled?: boolean
    allow_anonymous?: boolean
    uri?: string
    bind_dn?: string
    bind_password?: string | null
    user_search_base?: string
    user_filter?: string
    username_attr?: string
    display_name_attr?: string
    email_attr?: string
    sync_limit?: number
  }) => request<LdapConfig>(`${API_PREFIX}/settings/ldap`, { method: 'PUT', json: body }),

  bitrix24Config: () => request<Bitrix24Config>(`${API_PREFIX}/settings/bitrix24`),

  updateBitrix24Config: (body: Partial<Bitrix24Config>) =>
    request<Bitrix24Config>(`${API_PREFIX}/settings/bitrix24`, { method: 'PUT', json: body }),

  coraxBots: () => request<CoraxBot[]>(`${API_PREFIX}/settings/bots`),

  createCoraxBot: (body: { name: string; purpose?: string; channel?: string }) =>
    request<CoraxBot>(`${API_PREFIX}/settings/bots`, { method: 'POST', json: body }),

  updateCoraxBot: (
    id: number,
    body: {
      name?: string
      purpose?: string
      channel?: string
      status?: string
      dialogs?: CoraxBotDialogs
      ai_enabled?: boolean
      ai_model?: string
      ai_system_prompt?: string
      config?: Record<string, unknown>
    },
  ) => request<CoraxBot>(`${API_PREFIX}/settings/bots/${id}`, { method: 'PATCH', json: body }),

  deleteCoraxBot: (id: number) =>
    request<{ ok: boolean }>(`${API_PREFIX}/settings/bots/${id}`, { method: 'DELETE' }),

  registerCoraxBot: (id: number) =>
    request<CoraxBot>(`${API_PREFIX}/settings/bots/${id}/register`, { method: 'POST' }),

  unregisterCoraxBot: (id: number) =>
    request<CoraxBot>(`${API_PREFIX}/settings/bots/${id}/unregister`, { method: 'POST' }),

  bitrixBot: () => request<BitrixBotSettings>(`${API_PREFIX}/settings/bitrix24/bot`),

  saveBitrixBot: (body: Partial<BitrixBotSave>) =>
    request<BitrixBotSettings>(`${API_PREFIX}/settings/bitrix24/bot`, { method: 'PUT', json: body }),

  registerBitrixBot: (body: Partial<BitrixBotSave>) =>
    request<BitrixBotSettings>(`${API_PREFIX}/settings/bitrix24/bot/register`, { method: 'POST', json: body }),

  readBitrixBot: () => request<BitrixBotSettings>(`${API_PREFIX}/settings/bitrix24/bot/read`, { method: 'POST' }),

  updateBitrixBotProfile: (body: BitrixBotProfile) =>
    request<BitrixBotSettings>(`${API_PREFIX}/settings/bitrix24/bot/profile`, { method: 'POST', json: body }),

  setBitrixBotEnabled: (enabled: boolean) =>
    request<BitrixBotSettings>(`${API_PREFIX}/settings/bitrix24/bot/enable`, { method: 'POST', json: { enabled } }),

  bitrixBots: () => request<{ items: BitrixBotCard[] }>(`${API_PREFIX}/settings/bitrix24/bot/bots`),
  setBitrixBotMode: (event_mode: string) =>
    request<BitrixBotSettings>(`${API_PREFIX}/settings/bitrix24/bot/mode`, { method: 'POST', json: { event_mode } }),
  unregisterBitrixBot: (bot_id: number) =>
    request<BitrixBotSettings>(`${API_PREFIX}/settings/bitrix24/bot/unregister`, { method: 'POST', json: { bot_id } }),
  saveBitrixBotPhrases: (body: BitrixBotPhrases & { bot_id: number; apply?: boolean }) =>
    request<BitrixBotSettings>(`${API_PREFIX}/settings/bitrix24/bot/phrases`, { method: 'PUT', json: body }),

  zabbixConfig: () => request<ZabbixConfig>(`${API_PREFIX}/settings/zabbix`),

  updateZabbixConfig: (body: {
    enabled?: boolean
    base_url?: string
    api_token?: string
    verify_tls?: boolean
  }) => request<ZabbixConfig>(`${API_PREFIX}/settings/zabbix`, { method: 'PUT', json: body }),

  zabbixTest: () =>
    request<ZabbixTestResult>(`${API_PREFIX}/settings/zabbix/test`, { method: 'POST' }),

  glpiConfig: () => request<GlpiConfig>(`${API_PREFIX}/settings/glpi`),

  updateGlpiConfig: (body: {
    enabled?: boolean
    base_url?: string
    api_mode?: string
    grant_type?: string
    client_id?: string
    client_secret?: string
    username?: string
    password?: string
    app_token?: string
    user_token?: string
    verify_tls?: boolean
    mirror_bot_tickets?: boolean
  }) => request<GlpiConfig>(`${API_PREFIX}/settings/glpi`, { method: 'PUT', json: body }),

  glpiTest: () => request<GlpiTestResult>(`${API_PREFIX}/settings/glpi/test`, { method: 'POST' }),

  glpiTestTicket: (body?: { title?: string; content?: string }) =>
    request<GlpiTestTicketResult>(`${API_PREFIX}/settings/glpi/test-ticket`, {
      method: 'POST',
      json: body || {},
    }),

  glpiCheckTickets: (body: { request_ids?: number[]; glpi_ids?: number[] }) =>
    request<{ items: GlpiTicketCheckItem[] }>(`${API_PREFIX}/settings/glpi/check-tickets`, {
      method: 'POST',
      json: body,
      timeout_ms: 120_000,
    }),

  glpiRemoteTickets: (limit: number) =>
    request<{ items: GlpiRemoteTicket[] }>(`${API_PREFIX}/settings/glpi/remote-tickets?limit=${limit}`),

  glpiImportTickets: (limit: number, glpiIds?: number[]) =>
    request<GlpiTicketSyncResult>(`${API_PREFIX}/settings/glpi/import-tickets`, {
      method: 'POST',
      json: { limit, glpi_ids: glpiIds?.length ? glpiIds : undefined },
      timeout_ms: 180_000,
    }),

  glpiExportTickets: (
    limit: number,
    opts?: { mode?: 'recent' | 'new_only' | 'linked_only' | 'selected' | 'selected_update' | 'test_one' | 'force_create'; request_ids?: number[] },
  ) =>
    request<GlpiTicketSyncResult>(`${API_PREFIX}/settings/glpi/export-tickets`, {
      method: 'POST',
      json: {
        limit,
        mode: opts?.mode || 'recent',
        request_ids: opts?.request_ids?.length ? opts.request_ids : undefined,
      },
      timeout_ms: 180_000,
    }),

  glpiPatchTicketLinks: (items: Array<{ request_id: number; glpi_id: number | null }>) =>
    request<{
      updated: number
      cleared: number
      skipped: number
      message: string
      errors: string[]
    }>(`${API_PREFIX}/settings/glpi/ticket-links`, {
      method: 'POST',
      json: { items },
    }),

  /** Выгрузка заявок с прогрессом (SSE). */
  glpiExportTicketsStream: async (
    limit: number,
    opts: {
      mode?: 'recent' | 'new_only' | 'linked_only' | 'selected' | 'selected_update' | 'test_one' | 'force_create'
      request_ids?: number[]
      fields?: GlpiTicketField[]
      onProgress?: (p: {
        done: number
        total: number
        percent: number
        corax_id?: number
        glpi_id?: number | null
        action?: string
        error?: string | null
        detail?: string | null
      }) => void
    } = {},
  ): Promise<GlpiTicketSyncResult> => {
    const headers = new Headers({ 'Content-Type': 'application/json', Accept: 'text/event-stream' })
    const csrf = getCookie('csrf_token')
    if (csrf) headers.set('X-CSRF-Token', csrf)
    const ctrl = new AbortController()
    const tid = window.setTimeout(() => ctrl.abort(), 300_000)
    try {
      const res = await fetch(apiUrl(`${API_PREFIX}/settings/glpi/export-tickets/stream`), {
        method: 'POST',
        credentials: 'include',
        headers,
        body: JSON.stringify({
          limit,
          mode: opts.mode || 'recent',
          request_ids: opts.request_ids?.length ? opts.request_ids : undefined,
          fields: opts.fields,
        }),
        signal: ctrl.signal,
      })
      if (!res.ok || !res.body) {
        const detail = await res.text().catch(() => res.statusText)
        throw new Error(detail || res.statusText)
      }
      const reader = res.body.getReader()
      const decoder = new TextDecoder()
      let buffer = ''
      let finalResult: GlpiTicketSyncResult | null = null
      const dispatch = (packet: string) => {
        const event = /^event:\s*(.+)$/m.exec(packet)?.[1]?.trim()
        const dataLine = /^data:\s*(.+)$/m.exec(packet)?.[1]
        if (!event || !dataLine) return
        let data: Record<string, unknown>
        try {
          data = JSON.parse(dataLine) as Record<string, unknown>
        } catch {
          return
        }
        if (event === 'progress') {
          opts.onProgress?.({
            done: Number(data.done) || 0,
            total: Number(data.total) || 0,
            percent: Number(data.percent) || 0,
            corax_id: data.corax_id as number | undefined,
            glpi_id: data.glpi_id as number | null | undefined,
            action: data.action as string | undefined,
            error: data.error as string | null | undefined,
            detail: data.detail as string | null | undefined,
          })
        }
        if (event === 'done') {
          finalResult = {
            created: Number(data.created) || 0,
            updated: Number(data.updated) || 0,
            skipped: Number(data.skipped) || 0,
            failed: Number(data.failed) || 0,
            message: String(data.message || ''),
            errors: Array.isArray(data.errors) ? (data.errors as string[]) : [],
          }
        }
        if (event === 'error') {
          throw new Error(typeof data.error === 'string' ? data.error : 'Ошибка выгрузки в GLPI')
        }
      }
      while (true) {
        const { done, value } = await reader.read()
        buffer += decoder.decode(value ?? new Uint8Array(), { stream: !done })
        let end = buffer.indexOf('\n\n')
        while (end >= 0) {
          dispatch(buffer.slice(0, end))
          buffer = buffer.slice(end + 2)
          end = buffer.indexOf('\n\n')
        }
        if (done) break
      }
      if (!finalResult) throw new Error('Поток выгрузки завершился без результата')
      return finalResult
    } catch (e) {
      if (e instanceof Error && e.name === 'AbortError') {
        throw new Error(requestTimeoutMessage('/settings/glpi/export-tickets/stream'))
      }
      throw e
    } finally {
      window.clearTimeout(tid)
    }
  },

  glpiImportAssets: (limit: number) =>
    request<GlpiTicketSyncResult>(`${API_PREFIX}/settings/glpi/import-assets`, {
      method: 'POST',
      json: { limit },
      timeout_ms: 300_000,
    }),

  glpiExportAssets: (
    limit: number,
    opts?: { mode?: 'all' | 'selected'; computer_ids?: number[]; skip_software?: boolean },
  ) =>
    request<GlpiTicketSyncResult>(`${API_PREFIX}/settings/glpi/export-assets`, {
      method: 'POST',
      json: {
        limit,
        mode: opts?.mode ?? 'all',
        computer_ids: opts?.computer_ids,
        skip_software: opts?.skip_software ?? false,
      },
      timeout_ms: 300_000,
    }),

  glpiLocalComputers: (limit: number) =>
    request<GlpiComputerRow[]>(`${API_PREFIX}/settings/glpi/computers?limit=${limit}`),

  glpiLocalDevices: (kind: GlpiDeviceKind, limit: number) =>
    request<GlpiDeviceRow[]>(`${API_PREFIX}/settings/glpi/devices?kind=${kind}&limit=${limit}`),

  glpiRemoteDevices: (kind: GlpiDeviceKind, limit: number) =>
    request<GlpiDeviceRow[]>(`${API_PREFIX}/settings/glpi/remote-devices`, {
      method: 'POST',
      json: { kind, limit },
      timeout_ms: 180_000,
    }),

  glpiImportDevices: (kind: GlpiDeviceKind, limit: number, ids: number[] | null) =>
    request<GlpiTicketSyncResult>(`${API_PREFIX}/settings/glpi/import-devices`, {
      method: 'POST',
      json: { kind, limit, ids },
      timeout_ms: 300_000,
    }),

  glpiExportDevices: (kind: GlpiDeviceKind, limit: number, ids: number[] | null) =>
    request<GlpiTicketSyncResult>(`${API_PREFIX}/settings/glpi/export-devices`, {
      method: 'POST',
      json: { kind, limit, ids },
      timeout_ms: 300_000,
    }),

  zabbixOverview: () => request<ZabbixOverview>(`${API_PREFIX}/zabbix/overview`),

  zabbixProblems: (limit = 50) =>
    request<ZabbixProblemsResponse>(`${API_PREFIX}/zabbix/problems?limit=${limit}`),

  zabbixHosts: (limit = 100) =>
    request<ZabbixHostsResponse>(`${API_PREFIX}/zabbix/hosts?limit=${limit}`),

  zabbixHostStatus: (hostname: string) =>
    request<ZabbixHostStatus>(
      `${API_PREFIX}/zabbix/host-status?hostname=${encodeURIComponent(hostname)}`,
    ),

  ticketHandlerConfig: () => request<TicketHandlerConfig>(`${API_PREFIX}/ticket-handler/config`),

  updateTicketHandlerConfig: (body: Partial<TicketHandlerConfig>) =>
    request<TicketHandlerConfig>(`${API_PREFIX}/ticket-handler/config`, { method: 'PUT', json: body }),

  regenerateTicketHandlerSecret: () =>
    request<TicketHandlerConfig>(`${API_PREFIX}/ticket-handler/config/regenerate-secret`, {
      method: 'POST',
    }),

  ticketHandlerStats: (params?: { from?: string; to?: string }) => {
    const q = new URLSearchParams()
    if (params?.from) q.set('from', params.from)
    if (params?.to) q.set('to', params.to)
    const qs = q.toString()
    return request<TicketHandlerStats>(`${API_PREFIX}/ticket-handler/stats${qs ? `?${qs}` : ''}`)
  },

  ticketHandlerRuns: (limit = 50) =>
    request<TicketHandlerRun[]>(`${API_PREFIX}/ticket-handler/runs?limit=${limit}`),

  ticketHandlerPublicContext: (hostname?: string, secret?: string) => {
    const q = new URLSearchParams()
    if (hostname?.trim()) q.set('hostname', hostname.trim())
    if (secret) q.set('secret', secret)
    const qs = q.toString()
    return request<TicketHandlerPublicContext>(`${API_PREFIX}/ticket-handler/public/context${qs ? `?${qs}` : ''}`)
  },

  ticketHandlerPublicTickets: (hostname?: string, secret?: string) => {
    const q = new URLSearchParams()
    if (hostname?.trim()) q.set('hostname', hostname.trim())
    if (secret) q.set('secret', secret)
    const qs = q.toString()
    return request<{ items: TicketHandlerPublicTicket[] }>(
      `${API_PREFIX}/ticket-handler/public/tickets${qs ? `?${qs}` : ''}`,
    )
  },

  ticketHandlerPublicTabs: (hostname?: string, secret?: string) => {
    const q = new URLSearchParams()
    if (hostname?.trim()) q.set('hostname', hostname.trim())
    if (secret) q.set('secret', secret)
    const qs = q.toString()
    return request<{ items: EmployeePortalTab[] }>(
      `${API_PREFIX}/ticket-handler/public/tabs${qs ? `?${qs}` : ''}`,
    )
  },

  ticketHandlerIntake: (body: {
    hostname?: string
    title: string
    description?: string
    secret?: string
    dry_run?: boolean
  }) =>
    request<TicketHandlerIntakeResult>(`${API_PREFIX}/ticket-handler/intake`, {
      method: 'POST',
      json: body,
    }),

  ticketHandlerSandbox: (body: {
    hostname: string
    title: string
    description?: string
    dry_run?: boolean
  }) =>
    request<TicketHandlerIntakeResult>(`${API_PREFIX}/ticket-handler/sandbox`, {
      method: 'POST',
      json: body,
    }),

  bitrix24IncomingTest: (body: Bitrix24IncomingRequest) =>
    request<{ ok: boolean; request_id: number }>(`${API_PREFIX}/integrations/bitrix24/incoming/test`, {
      method: 'POST',
      json: body,
    }),

  databaseBackupStatus: () => request<DatabaseBackupStatus>(`${API_PREFIX}/settings/database/status`),

  databaseBackupSchedule: (body: { enabled?: boolean; interval_hours?: number }) =>
    request<NonNullable<DatabaseBackupStatus['schedule']>>(`${API_PREFIX}/settings/database/schedule`, {
      method: 'PUT',
      json: body,
    }),

  databaseBackupCheck: () =>
    request<NonNullable<DatabaseBackupStatus['schedule']>>(`${API_PREFIX}/settings/database/check`, {
      method: 'POST',
      timeout_ms: 120_000,
    }),

  glpiFollowups: (ticketId: number) =>
    request<{ available: boolean; items: GlpiDepthItem[]; error?: string }>(
      `${API_PREFIX}/settings/glpi/followups/${ticketId}`,
    ),

  glpiLicenses: () =>
    request<{ available: boolean; items: GlpiDepthItem[]; error?: string }>(
      `${API_PREFIX}/settings/glpi/licenses`,
    ),

  exportDatabaseDump: async () => {
    const headers = new Headers()
    const csrf = getCookie('csrf_token')
    if (csrf) headers.set('X-CSRF-Token', csrf)
    const res = await fetch(apiUrl(`${API_PREFIX}/settings/database/export`), {
      credentials: 'include',
      headers,
    })
    if (!res.ok) {
      const err = await res.json().catch(() => ({}))
      const detail = (err as { detail?: string }).detail ?? res.statusText
      throw new Error(typeof detail === 'string' ? detail : JSON.stringify(detail))
    }
    const blob = await res.blob()
    const cd = res.headers.get('content-disposition') ?? ''
    const m = /filename="([^"]+)"/i.exec(cd)
    const filename = m?.[1] ?? `corax-backup-${new Date().toISOString().slice(0, 10)}.dump`
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = filename
    a.click()
    URL.revokeObjectURL(url)
  },

  importDatabaseDump: async (file: File, confirm: string) => {
    const fd = new FormData()
    fd.set('file', file)
    fd.set('confirm', confirm)
    const headers = new Headers()
    const csrf = getCookie('csrf_token')
    if (csrf) headers.set('X-CSRF-Token', csrf)
    const res = await fetch(apiUrl(`${API_PREFIX}/settings/database/import`), {
      method: 'POST',
      credentials: 'include',
      headers,
      body: fd,
    })
    if (!res.ok) {
      const err = await res.json().catch(() => ({}))
      const detail = (err as { detail?: string }).detail ?? res.statusText
      throw new Error(typeof detail === 'string' ? detail : JSON.stringify(detail))
    }
    return (await res.json()) as DatabaseRestoreResult
  },

  testLdapConfig: (body: {
    allow_anonymous?: boolean
    uri?: string
    bind_dn?: string
    bind_password?: string
    user_search_base?: string
    user_filter?: string
    username_attr?: string
    display_name_attr?: string
    email_attr?: string
    probe_username?: string | null
  }) =>
    request<LdapTestResponse>(`${API_PREFIX}/settings/ldap/test`, {
      method: 'POST',
      json: body,
      timeout_ms: 60_000,
    }),

  createUser: (body: {
    username: string
    password: string
    email?: string | null
    full_name?: string | null
    is_superuser?: boolean
    role?: 'observer' | 'editor' | 'llm-operator'
    linked_directory_user_id?: number | null
  }) => request<User>(`${API_PREFIX}/users`, { method: 'POST', json: body }),

  changeMyPassword: (body: { current_password: string; new_password: string }) =>
    request<{ ok: boolean }>(`${API_PREFIX}/users/me/change-password`, { method: 'POST', json: body }),

  updateMyProfile: (body: {
    username?: string
    full_name?: string | null
    email?: string | null
    avatar_data?: string | null
  }) => request<User>(`${API_PREFIX}/users/me/profile`, { method: 'PATCH', json: body }),

  updateUser: (
    id: number,
    body: {
      username?: string
      full_name?: string | null
      email?: string | null
      password?: string
      linked_directory_user_id?: number | null
      remote_assist_mode?: RemoteAssistMode
      remote_assist_tag_ids?: number[]
      remote_assist_computer_ids?: number[]
    },
  ) => request<User>(`${API_PREFIX}/users/${id}`, { method: 'PATCH', json: body }),

  assistAccess: (opts: { hostname?: string; computer_id?: number }) => {
    const p = new URLSearchParams()
    if (opts.hostname) p.set('hostname', opts.hostname)
    if (opts.computer_id != null) p.set('computer_id', String(opts.computer_id))
    return request<AssistAccess>(`${API_PREFIX}/assist/access?${p.toString()}`)
  },

  agentTokens: () => request<AgentTokenRow[]>(`${API_PREFIX}/agent-tokens`),

  createAgentToken: (body: { label?: string | null; allowed_hostname?: string | null }) =>
    request<AgentTokenCreated>(`${API_PREFIX}/agent-tokens`, { method: 'POST', json: body }),

  revokeAgentToken: (id: number) =>
    request<void>(`${API_PREFIX}/agent-tokens/${id}`, { method: 'DELETE' }),

  revokeAllAgentTokens: () =>
    request<{ revoked: number }>(`${API_PREFIX}/agent-tokens/revoke-all`, { method: 'POST' }),

  agentPairings: () => request<AgentPairingRow[]>(`${API_PREFIX}/agent-tokens/pair/pending`),

  approveAgentPairing: (id: number) =>
    request<AgentPairingRow>(`${API_PREFIX}/agent-tokens/pair/${id}/approve`, { method: 'POST' }),

  rejectAgentPairing: (id: number) =>
    request<AgentPairingRow>(`${API_PREFIX}/agent-tokens/pair/${id}/reject`, { method: 'POST' }),

  agentCollectPolicy: () =>
    request<AgentCollectPolicy>(`${API_PREFIX}/settings/agent-policy`),

  saveAgentCollectPolicy: (body: AgentCollectPolicyUpdate) =>
    request<AgentCollectPolicy>(`${API_PREFIX}/settings/agent-policy`, { method: 'PUT', json: body }),

  collectAgentsNow: (hostname?: string) =>
    request<AgentCollectPolicy>(`${API_PREFIX}/settings/agent-policy/collect-now`, {
      method: 'POST',
      json: { hostname: hostname ?? null },
    }),

  assistStart: (hostname: string) =>
    request<AssistSession>(`${API_PREFIX}/assist/sessions`, {
      method: 'POST',
      json: { hostname },
    }),

  assistEnd: (sessionId: string) =>
    request<AssistSession>(`${API_PREFIX}/assist/sessions/${sessionId}/end`, { method: 'POST' }),


  agentBundleLanIp: async (): Promise<AgentBundleLanIp> => {
    try {
      return await request<AgentBundleLanIp>(`${API_PREFIX}/agent-bundles/lan-ip`)
    } catch {
      const h = await request<{ lan_ip?: string | null; lan_ips?: string[] }>(`${API_PREFIX}/health`)
      return { ip: h.lan_ip ?? null, candidates: h.lan_ips ?? [] }
    }
  },

  downloadAgentBundle: async (body: AgentBundleCreateBody): Promise<string> => {
    const headers = new Headers({ 'Content-Type': 'application/json' })
    const csrf = getCookie('csrf_token')
    if (csrf) headers.set('X-CSRF-Token', csrf)
    const res = await fetch(apiUrl(`${API_PREFIX}/agent-bundles`), {
      method: 'POST',
      credentials: 'include',
      headers,
      body: JSON.stringify(body),
      signal: AbortSignal.timeout(120_000),
    })
    if (!res.ok) {
      let detail = `HTTP ${res.status}`
      try {
        const j = (await res.json()) as { detail?: string }
        if (j.detail) detail = String(j.detail)
      } catch {
        // ignore
      }
      throw new Error(detail)
    }
    const blob = await res.blob()
    const cd = res.headers.get('Content-Disposition') ?? ''
    const m = /filename="([^"]+)"/i.exec(cd)
    const filename = m?.[1] ?? (body.target === 'linux' ? 'corax-agent-linux.zip' : 'CORAX-Agent.exe')
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = filename
    a.rel = 'noopener'
    document.body.appendChild(a)
    a.click()
    a.remove()
    URL.revokeObjectURL(url)
    return filename
  },

  linuxInstallCommand: (body: AgentBundleCreateBody) =>
    request<LinuxInstallCommand>(`${API_PREFIX}/agent-bundles/linux-command`, { method: 'POST', json: body }),

  linuxSshInstall: (
    body: AgentBundleCreateBody & { ssh_host: string; ssh_port: number; ssh_user: string; ssh_password: string },
  ) =>
    request<LinuxSshInstallResult>(`${API_PREFIX}/agent-bundles/linux-ssh`, {
      method: 'POST',
      json: body,
      timeout_ms: 180_000,
    }),

  windowsWinrmInstall: (
    body: AgentBundleCreateBody & {
      method?: 'winrm' | 'smb'
      winrm_host: string
      winrm_port: number
      winrm_user: string
      winrm_password: string
    },
  ) =>
    request<WindowsWinrmInstallResult>(`${API_PREFIX}/agent-bundles/windows-winrm`, {
      method: 'POST',
      json: body,
      timeout_ms: 180_000,
    }),

  serviceRequests: (opts?: {
    status?: string
    limit?: number
    skip?: number
    q?: string
    assigned?: 'me'
    brief?: boolean
    counts?: boolean
  }) => {
    const p = new URLSearchParams()
    if (opts?.status) p.set('status', opts.status)
    if (opts?.limit != null) p.set('limit', String(opts.limit))
    if (opts?.skip != null && opts.skip > 0) p.set('skip', String(opts.skip))
    if (opts?.q) p.set('q', opts.q)
    if (opts?.assigned) p.set('assigned', opts.assigned)
    if (opts?.brief) p.set('brief', 'true')
    if (opts?.counts) p.set('counts', 'true')
    const qs = p.toString()
    return request<ServiceRequestListResponse>(
      `${API_PREFIX}/service-requests${qs ? `?${qs}` : ''}`,
    )
  },

  serviceRequest: (id: number) => {
    if (!Number.isFinite(id) || id <= 0) {
      return Promise.reject(new Error('Некорректный id заявки'))
    }
    return request<ServiceRequestRow>(`${API_PREFIX}/service-requests/${id}`)
  },

  serviceRequestsAll: async (opts?: { status?: string; brief?: boolean; counts?: boolean }) => {
    const page = 1000
    const items: ServiceRequestRow[] = []
    let skip = 0
    let total = 0
    let active = 0
    let allTotal = 0
    for (let n = 0; n < 40; n += 1) {
      const r = await api.serviceRequests({
        status: opts?.status,
        limit: page,
        skip,
        brief: opts?.brief,
        counts: opts?.counts,
      })
      total = r.total
      active = r.active ?? active
      allTotal = r.all_total ?? allTotal
      items.push(...r.items)
      skip += r.items.length
      if (r.items.length === 0 || skip >= total) break
    }
    return { items, total, active, all_total: allTotal || total }
  },

  createServiceRequest: (body: {
    title: string
    description?: string | null
    status?: string
    priority?: string
    location?: string | null
    requester_name?: string | null
    category?: string | null
    computer_id?: number | null
    assignee_ids?: number[]
    opened_at?: string | null
    planned_close_at?: string | null
    closed_at?: string | null
  }) => request<ServiceRequestRow>(`${API_PREFIX}/service-requests`, { method: 'POST', json: body }),

  updateServiceRequest: (
    id: number,
    body: {
      title?: string
      description?: string | null
      status?: string
      priority?: string
      location?: string | null
      requester_name?: string | null
      category?: string | null
      computer_id?: number | null
      assignee_ids?: number[]
      opened_at?: string | null
      planned_close_at?: string | null
      closed_at?: string | null
    },
  ) => request<ServiceRequestRow>(`${API_PREFIX}/service-requests/${id}`, { method: 'PATCH', json: body }),

  serviceRequestAiInsights: (body: {
    base_url?: string
    model?: string
    response_mode?: 'fast' | 'detailed'
    force?: boolean
    summary?: Record<string, unknown>
  }) =>
    request<RiskAiInsight>(`${API_PREFIX}/service-requests/ai-insights`, {
      method: 'POST',
      json: body,
      timeout_ms: WIKIRAG_LM_TIMEOUT_MS,
    }),

  suggestServiceRequestAi: (id: number, opts?: { persist?: boolean }) => {
    const persist = opts?.persist !== false
    return request<{
      ok: boolean
      category: string | null
      title_suggestion: string | null
      model: string | null
      error_detail: string | null
    }>(`${API_PREFIX}/service-requests/${id}/ai-suggest?persist=${persist ? 'true' : 'false'}`, {
      method: 'POST',
    })
  },

  deleteServiceRequest: (id: number) =>
    request<void>(`${API_PREFIX}/service-requests/${id}/delete`, { method: 'POST' }),

  exportServiceRequestsPdf: async (opts?: { status?: string | null; limit?: number }) => {
    const p = new URLSearchParams()
    if (opts?.status) p.set('status', opts.status)
    if (opts?.limit != null) p.set('limit', String(opts.limit))
    const qs = p.toString()
    const path = `${API_PREFIX}/service-requests/export-pdf${qs ? `?${qs}` : ''}`
    const headers = new Headers()
    const csrf = getCookie('csrf_token')
    if (csrf) headers.set('X-CSRF-Token', csrf)
    const res = await fetch(apiUrl(path), { credentials: 'include', headers })
    if (!res.ok) {
      const err = await res.json().catch(() => ({}))
      const detail = (err as { detail?: string }).detail ?? res.statusText
      throw new Error(typeof detail === 'string' ? detail : JSON.stringify(detail))
    }
    const blob = await res.blob()
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = 'service_requests_report.pdf'
    a.click()
    URL.revokeObjectURL(url)
  },

  importServiceRequestsGlpiCsv: async (file: File) => {
    const fd = new FormData()
    fd.set('file', file)
    const headers = new Headers()
    const csrf = getCookie('csrf_token')
    if (csrf) headers.set('X-CSRF-Token', csrf)
    const res = await fetch(apiUrl(`${API_PREFIX}/service-requests/import-glpi-csv`), {
      method: 'POST',
      credentials: 'include',
      headers,
      body: fd,
    })
    if (!res.ok) {
      const err = await res.json().catch(() => ({}))
      const detail = (err as { detail?: string }).detail ?? res.statusText
      throw new Error(typeof detail === 'string' ? detail : JSON.stringify(detail))
    }
    return (await res.json()) as ServiceRequestImportStatus
  },

  importServiceRequestsJson: async (file: File) => {
    const fd = new FormData()
    fd.set('file', file)
    const headers = new Headers()
    const csrf = getCookie('csrf_token')
    if (csrf) headers.set('X-CSRF-Token', csrf)
    const res = await fetch(apiUrl(`${API_PREFIX}/service-requests/import-json`), {
      method: 'POST',
      credentials: 'include',
      headers,
      body: fd,
    })
    if (!res.ok) {
      const err = await res.json().catch(() => ({}))
      const detail = (err as { detail?: string }).detail ?? res.statusText
      throw new Error(typeof detail === 'string' ? detail : JSON.stringify(detail))
    }
    return (await res.json()) as ServiceRequestImportStatus
  },

  serviceRequestImportStatus: () =>
    request<ServiceRequestImportStatus>(`${API_PREFIX}/service-requests/import-status`),

  exportServiceRequestsGlpiCsv: async (opts?: { status?: string | null }) => {
    const p = new URLSearchParams()
    if (opts?.status) p.set('status', opts.status)
    const qs = p.toString()
    const path = `${API_PREFIX}/service-requests/export-glpi-csv${qs ? `?${qs}` : ''}`
    const headers = new Headers()
    const csrf = getCookie('csrf_token')
    if (csrf) headers.set('X-CSRF-Token', csrf)
    const res = await fetch(apiUrl(path), { credentials: 'include', headers })
    if (!res.ok) {
      const err = await res.json().catch(() => ({}))
      const detail = (err as { detail?: string }).detail ?? res.statusText
      throw new Error(typeof detail === 'string' ? detail : JSON.stringify(detail))
    }
    const blob = await res.blob()
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = 'glpi.csv'
    a.click()
    URL.revokeObjectURL(url)
  },

  serviceRequestTemplates: (opts?: { limit?: number }) => {
    const p = new URLSearchParams()
    if (opts?.limit != null) p.set('limit', String(opts.limit))
    const qs = p.toString()
    return request<ServiceRequestTemplateListResponse>(
      `${API_PREFIX}/service-requests/templates${qs ? `?${qs}` : ''}`,
    )
  },

  createServiceRequestTemplate: (body: {
    title: string
    description?: string | null
    status?: string
    priority?: string
    requester_name?: string | null
    category?: string | null
    computer_id?: number | null
    assignee_ids?: number[]
    opened_at?: string | null
    planned_close_at?: string | null
    closed_at?: string | null
  }) => request<ServiceRequestTemplateRow>(`${API_PREFIX}/service-requests/templates`, { method: 'POST', json: body }),

  updateServiceRequestTemplate: (
    id: number,
    body: {
      title?: string
      description?: string | null
      status?: string
      priority?: string
      requester_name?: string | null
      category?: string | null
      computer_id?: number | null
      assignee_ids?: number[] | null
      opened_at?: string | null
      planned_close_at?: string | null
      closed_at?: string | null
    },
  ) =>
    request<ServiceRequestTemplateRow>(`${API_PREFIX}/service-requests/templates/${id}`, {
      method: 'PATCH',
      json: body,
    }),

  deleteServiceRequestTemplate: (id: number) =>
    request<void>(`${API_PREFIX}/service-requests/templates/${id}/delete`, { method: 'POST' }),

  wikiRagDocuments: () => request<WikiRagDocumentRow[]>(`${API_PREFIX}/wiki-rag`),

  wikiRagFolders: () => request<{ folders: string[] }>(`${API_PREFIX}/wiki-rag/folders`),

  createWikiRagFolder: (path: string) =>
    request<{ path: string; ok: boolean; deleted_documents?: number }>(`${API_PREFIX}/wiki-rag/folders`, {
      method: 'POST',
      json: { path },
    }),

  renameWikiRagFolder: (fromPath: string, toPath: string) =>
    request<{ path: string; ok: boolean }>(`${API_PREFIX}/wiki-rag/folders`, {
      method: 'PATCH',
      json: { from_path: fromPath, to_path: toPath },
    }),

  wikiRagIndexSettings: () =>
    request<WikiRagIndexSettings>(`${API_PREFIX}/wiki-rag/index-settings`),

  aiAgentsBundle: () => request<AiAgentsBundle>(`${API_PREFIX}/ai-agents/bundle`),

  putAiEndpoints: (endpoints: Array<{ id?: string; key?: string; label?: string; base_url: string; enabled?: boolean }>) =>
    request<{ endpoints: AiEndpointRow[] }>(`${API_PREFIX}/ai-agents/endpoints`, {
      method: 'PUT',
      json: { endpoints },
    }),

  patchAiRole: (
    purpose: AiPurpose | string,
    body: { endpoint_key?: string | null; model?: string | null; system_prompt?: string | null; enabled?: boolean | null },
  ) => request<AiRoleRow>(`${API_PREFIX}/ai-agents/roles/${purpose}`, { method: 'PATCH', json: body }),

  wikiRagIndexStatus: () =>
    request<WikiRagIndexStatus>(`${API_PREFIX}/wiki-rag/index-status`),

  updateWikiRagIndexSettings: (body: {
    auto_index?: boolean
    embed_model?: string
    embed_base_url?: string
    llm_servers?: LlmServerSetting[]
    lm_context_tokens?: number
    system_prompt?: string
  }) =>
    request<WikiRagIndexSettings>(`${API_PREFIX}/wiki-rag/index-settings`, {
      method: 'PATCH',
      json: body,
    }),

  deleteWikiRagFolder: (path: string, opts?: { recursive?: boolean }) =>
    request<{ path: string; ok: boolean; deleted_documents?: number }>(
      `${API_PREFIX}/wiki-rag/folders/delete`,
      {
        method: 'POST',
        json: { path, recursive: opts?.recursive !== false },
        // Large folder trees (hundreds of files) need more than the default 25s.
        timeout_ms: 180_000,
      },
    ),

  exportWikiRagIndex: async (): Promise<void> => {
    const headers = new Headers()
    const csrf = getCookie('csrf_token')
    if (csrf) headers.set('X-CSRF-Token', csrf)
    const res = await fetch(apiUrl(`${API_PREFIX}/wiki-rag/export-index`), {
      credentials: 'include',
      headers,
    })
    if (!res.ok) {
      const err = await res.json().catch(() => ({}))
      const detail = (err as { detail?: string }).detail ?? res.statusText
      throw new Error(typeof detail === 'string' ? detail : JSON.stringify(detail))
    }
    const blob = await res.blob()
    const cd = res.headers.get('Content-Disposition') || ''
    const m = /filename="?([^";]+)"?/i.exec(cd)
    const filename = m?.[1] || `corax-wikirag-index_${new Date().toISOString().slice(0, 10)}.zip`
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = filename
    a.click()
    URL.revokeObjectURL(url)
  },

  importWikiRagIndex: async (file: File) => {
    const fd = new FormData()
    fd.set('file', file)
    const headers = new Headers()
    const csrf = getCookie('csrf_token')
    if (csrf) headers.set('X-CSRF-Token', csrf)
    const res = await fetch(apiUrl(`${API_PREFIX}/wiki-rag/import-index`), {
      method: 'POST',
      credentials: 'include',
      headers,
      body: fd,
    })
    if (!res.ok) {
      const err = await res.json().catch(() => ({}))
      const detail = (err as { detail?: string }).detail ?? res.statusText
      throw new Error(typeof detail === 'string' ? detail : JSON.stringify(detail))
    }
    return (await res.json()) as {
      ok: boolean
      documents: number
      chunks: number
      skipped: number
      warnings: string[]
      detail?: string | null
    }
  },

  wikiRagFileUrl: (id: number) => apiUrl(`${API_PREFIX}/wiki-rag/${id}/file`),

  reindexWikiRagDocument: (id: number) =>
    request<{ ok: boolean; document_id?: number; detail?: string | null }>(
      `${API_PREFIX}/wiki-rag/${id}/reindex`,
      { method: 'POST' },
    ),

  reindexAllWikiRagDocuments: () =>
    request<{ ok: boolean; total?: number; detail?: string | null }>(`${API_PREFIX}/wiki-rag/reindex-all`, {
      method: 'POST',
    }),

  reindexPendingWikiRagDocuments: () =>
    request<{ ok: boolean; total?: number; detail?: string | null }>(`${API_PREFIX}/wiki-rag/reindex-pending`, {
      method: 'POST',
    }),

  uploadWikiRagDocument: async (file: File, comment?: string | null, relativePath?: string | null) => {
    const fd = new FormData()
    fd.set('file', file)
    if (comment?.trim()) fd.set('comment', comment.trim())
    const rel = (relativePath || (file as File & { webkitRelativePath?: string }).webkitRelativePath || '').trim()
    if (rel) fd.set('relative_path', rel.replace(/\\/g, '/'))
    const headers = new Headers()
    const csrf = getCookie('csrf_token')
    if (csrf) headers.set('X-CSRF-Token', csrf)
    const res = await fetch(apiUrl(`${API_PREFIX}/wiki-rag`), {
      method: 'POST',
      credentials: 'include',
      headers,
      body: fd,
    })
    if (!res.ok) {
      const err = await res.json().catch(() => ({}))
      const detail = (err as { detail?: string }).detail ?? res.statusText
      throw new Error(typeof detail === 'string' ? detail : JSON.stringify(detail))
    }
    return (await res.json()) as WikiRagDocumentRow
  },

  updateWikiRagDocument: (id: number, body: { comment?: string | null; original_filename?: string | null }) =>
    request<WikiRagDocumentRow>(`${API_PREFIX}/wiki-rag/${id}`, { method: 'PATCH', json: body }),

  deleteWikiRagDocument: (id: number) =>
    request<void>(`${API_PREFIX}/wiki-rag/${id}`, { method: 'DELETE' }),

  wikiRagDocumentContent: (id: number) =>
    request<WikiRagDocContent>(`${API_PREFIX}/wiki-rag/${id}/content`),

  saveWikiRagDocumentContent: (id: number, content: string) =>
    request<WikiRagDocContent>(`${API_PREFIX}/wiki-rag/${id}/content`, {
      method: 'PUT',
      json: { content },
    }),

  wikiRagLmStudioStatus: (params?: { base_url?: string; model?: string }) => {
    const sp = new URLSearchParams()
    if (params?.base_url) sp.set('base_url', params.base_url)
    if (params?.model) sp.set('model', params.model)
    const qs = sp.toString()
    return request<WikiRagLmStudioStatus>(`${API_PREFIX}/wiki-rag/lm-studio/status${qs ? `?${qs}` : ''}`)
  },

  importWikiRagCorax: () =>
    request<WikiRagCoraxImportResult>(`${API_PREFIX}/wiki-rag/import/corax`, {
      method: 'POST',
      timeout_ms: WIKIRAG_IMPORT_TIMEOUT_MS,
    }),

  wikiRagChat: (body: {
    message: string
    document_ids?: number[] | null
    history?: { role: 'user' | 'assistant'; content: string }[]
    lm_base_url?: string | null
    lm_model?: string | null
    include_corax?: boolean
    response_mode?: 'fast' | 'detailed'
  }) =>
    request<WikiRagChatResponse>(`${API_PREFIX}/wiki-rag/chat`, {
      method: 'POST',
      json: body,
      timeout_ms: WIKIRAG_LM_TIMEOUT_MS,
    }),

  wikiRagChatPreview: (body: {
    message: string
    document_ids?: number[] | null
    history?: { role: 'user' | 'assistant'; content: string }[]
  }) =>
    request<WikiRagChatPreview>(`${API_PREFIX}/wiki-rag/chat/preview`, {
      method: 'POST',
      json: body,
      timeout_ms: WIKIRAG_LM_TIMEOUT_MS,
    }),

  warehousePresets: () => request<WarehousePreset[]>(`${API_PREFIX}/warehouse/presets`),

  warehouseRooms: () => request<WarehouseRoom[]>(`${API_PREFIX}/warehouse/rooms`),

  createWarehouseRoom: (body: { title: string; notes?: string | null }) =>
    request<WarehouseRoom>(`${API_PREFIX}/warehouse/rooms`, { method: 'POST', json: body }),

  patchWarehouseRoom: (id: number, body: { title?: string; notes?: string | null; sort_order?: number }) =>
    request<WarehouseRoom>(`${API_PREFIX}/warehouse/rooms/${id}`, { method: 'PATCH', json: body }),

  deleteWarehouseRoom: (id: number, opts?: { purge?: boolean }) => {
    const qs = opts?.purge ? '?purge=true' : ''
    return request<void>(`${API_PREFIX}/warehouse/rooms/${id}${qs}`, { method: 'DELETE' })
  },

  warehouseItems: (params?: { room_id?: number; status?: string; preset_key?: string; q?: string }) => {
    const sp = new URLSearchParams()
    if (params?.room_id != null) sp.set('room_id', String(params.room_id))
    if (params?.status) sp.set('status', params.status)
    if (params?.preset_key) sp.set('preset_key', params.preset_key)
    if (params?.q) sp.set('q', params.q)
    const qs = sp.toString()
    return request<WarehouseStockItem[]>(`${API_PREFIX}/warehouse/items${qs ? `?${qs}` : ''}`)
  },

  createWarehouseItem: (body: WarehouseStockItemCreate) =>
    request<WarehouseStockItem>(`${API_PREFIX}/warehouse/items`, { method: 'POST', json: body }),

  patchWarehouseItem: (id: number, body: Partial<WarehouseStockItemCreate>) =>
    request<WarehouseStockItem>(`${API_PREFIX}/warehouse/items/${id}`, { method: 'PATCH', json: body }),

  transferWarehouseItem: (id: number, body: { to_room_id: number; comment?: string | null }) =>
    request<WarehouseStockItem>(`${API_PREFIX}/warehouse/items/${id}/transfer`, { method: 'POST', json: body }),

  writeOffWarehouseItem: (id: number, opts?: { comment?: string | null; quantity?: number | null }) => {
    const sp = new URLSearchParams()
    if (opts?.comment) sp.set('comment', opts.comment)
    if (opts?.quantity != null) sp.set('quantity', String(opts.quantity))
    const qs = sp.toString()
    return request<WarehouseStockItem>(
      `${API_PREFIX}/warehouse/items/${id}/write-off${qs ? `?${qs}` : ''}`,
      { method: 'POST' },
    )
  },

  deleteWarehouseItem: (id: number) =>
    request<void>(`${API_PREFIX}/warehouse/items/${id}`, { method: 'DELETE' }),

    warehouseMovements: (params?: { item_id?: number; room_id?: number; limit?: number }) => {
    const sp = new URLSearchParams()
    if (params?.item_id != null) sp.set('item_id', String(params.item_id))
    if (params?.room_id != null) sp.set('room_id', String(params.room_id))
    if (params?.limit != null) sp.set('limit', String(params.limit))
    const qs = sp.toString()
    return request<WarehouseMovement[]>(`${API_PREFIX}/warehouse/movements${qs ? `?${qs}` : ''}`)
  },

  deleteWarehouseMovement: (id: number) =>
    request<void>(`${API_PREFIX}/warehouse/movements/${id}`, { method: 'DELETE' }),

  clearWarehouseMovements: (roomId?: number | null) => {
    const sp = new URLSearchParams()
    if (roomId != null) sp.set('room_id', String(roomId))
    const qs = sp.toString()
    return request<{ ok: boolean; deleted: number }>(
      `${API_PREFIX}/warehouse/movements${qs ? `?${qs}` : ''}`,
      { method: 'DELETE' },
    )
  },

  warehouseNextCode: () => request<{ internal_code: string }>(`${API_PREFIX}/warehouse/next-code`),

  exportWarehouseCsv: async (roomId?: number | null) => {
    const headers = new Headers()
    const csrf = getCookie('csrf_token')
    if (csrf) headers.set('X-CSRF-Token', csrf)
    const sp = new URLSearchParams()
    if (roomId != null) sp.set('room_id', String(roomId))
    const qs = sp.toString()
    const res = await fetch(apiUrl(`${API_PREFIX}/warehouse/export.csv${qs ? `?${qs}` : ''}`), {
      credentials: 'include',
      headers,
    })
    if (!res.ok) {
      const err = await res.json().catch(() => ({}))
      const detail = (err as { detail?: string }).detail ?? res.statusText
      throw new Error(typeof detail === 'string' ? detail : JSON.stringify(detail))
    }
    const blob = await res.blob()
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = 'corax_warehouse.csv'
    a.click()
    URL.revokeObjectURL(url)
  },

  importWarehouseCsv: async (file: File, roomId?: number | null) => {
    const fd = new FormData()
    fd.set('file', file)
    const headers = new Headers()
    const csrf = getCookie('csrf_token')
    if (csrf) headers.set('X-CSRF-Token', csrf)
    const sp = new URLSearchParams()
    if (roomId != null) sp.set('room_id', String(roomId))
    const qs = sp.toString()
    const res = await fetch(apiUrl(`${API_PREFIX}/warehouse/import.csv${qs ? `?${qs}` : ''}`), {
      method: 'POST',
      credentials: 'include',
      headers,
      body: fd,
    })
    if (!res.ok) {
      const err = await res.json().catch(() => ({}))
      const detail = (err as { detail?: string }).detail ?? res.statusText
      throw new Error(typeof detail === 'string' ? detail : JSON.stringify(detail))
    }
    return (await res.json()) as {
      ok: boolean
      filename: string | null
      rows_in_file: number
      created: number
      updated: number
      skipped: number
      warnings: string[]
      merged: boolean
    }
  },

  printers: (params?: { q?: string; poll_status?: string; limit?: number; view?: 'full' | 'map' }) => {
    const sp = new URLSearchParams()
    if (params?.q) sp.set('q', params.q)
    if (params?.poll_status) sp.set('poll_status', params.poll_status)
    if (params?.limit != null) sp.set('limit', String(params.limit))
    if (params?.view) sp.set('view', params.view)
    const qs = sp.toString()
    return request<NetworkPrinter[]>(`${API_PREFIX}/printers${qs ? `?${qs}` : ''}`)
  },

  createPrinter: (body: NetworkPrinterCreate) =>
    request<NetworkPrinter>(`${API_PREFIX}/printers`, { method: 'POST', json: body }),

  patchPrinter: (id: number, body: { name?: string | null; location?: string | null; notes?: string | null; ip_address?: string | null }) =>
    request<NetworkPrinter>(`${API_PREFIX}/printers/${id}`, { method: 'PATCH', json: body }),

  deletePrinter: (id: number) => request<void>(`${API_PREFIX}/printers/${id}`, { method: 'DELETE' }),

  bulkDeletePrinters: (ids: number[]) =>
    request<void>(`${API_PREFIX}/printers/bulk-delete`, { method: 'POST', json: { ids } }),

  cleanupPrinters: () =>
    request<PrinterCleanupResult>(`${API_PREFIX}/printers/cleanup`, { method: 'POST' }),

  discoverSnmpPrinters: () =>
    request<PrinterSnmpDiscoveryResult>(`${API_PREFIX}/printers/discover-snmp`, {
      method: 'POST',
      timeout_ms: 120_000,
    }),

  pollAllPrinters: () =>
    request<PrinterPollResult>(`${API_PREFIX}/printers/poll`, { method: 'POST', timeout_ms: 180_000 }),

  pollPrinter: (id: number) =>
    request<NetworkPrinter>(`${API_PREFIX}/printers/${id}/poll`, { method: 'POST' }),

  printerPollConfig: () => request<PrinterPollConfig>(`${API_PREFIX}/printers/poll-config`),

  updatePrinterPollConfig: (body: Partial<PrinterPollConfigUpdate>) =>
    request<PrinterPollConfig>(`${API_PREFIX}/printers/poll-config`, { method: 'PUT', json: body }),

  printerSchedulerStatus: () =>
    request<PrinterSchedulerStatus>(`${API_PREFIX}/printers/scheduler-status`),

  networkDevices: (params?: { q?: string; device_type?: string; role?: string; limit?: number; sync?: boolean }) => {
    const sp = new URLSearchParams()
    if (params?.q) sp.set('q', params.q)
    if (params?.device_type) sp.set('device_type', params.device_type)
    if (params?.role) sp.set('role', params.role)
    if (params?.limit != null) sp.set('limit', String(params.limit))
    if (params?.sync === false) sp.set('sync', 'false')
    const qs = sp.toString()
    return request<NetworkDevice[]>(`${API_PREFIX}/network/devices${qs ? `?${qs}` : ''}`)
  },

  networkDevice: (id: number) =>
    request<NetworkDevice>(`${API_PREFIX}/network/devices/${id}`),

  createNetworkDevice: (body: NetworkDeviceCreate) =>
    request<NetworkDevice>(`${API_PREFIX}/network/devices`, { method: 'POST', json: body }),

  patchNetworkDevice: (
    id: number,
    body: {
      hostname?: string | null
      device_type?: string | null
      location?: string | null
      notes?: string | null
      panel_status?: string | null
      ip_address?: string | null
    },
  ) => request<NetworkDevice>(`${API_PREFIX}/network/devices/${id}`, { method: 'PATCH', json: body }),

  deleteNetworkDevice: (id: number) =>
    request<void>(`${API_PREFIX}/network/devices/${id}`, { method: 'DELETE' }),

  bulkDeleteNetworkDevices: (ids: number[]) =>
    request<void>(`${API_PREFIX}/network/devices/bulk-delete`, { method: 'POST', json: { ids } }),

  discoverNetworkDevices: () =>
    request<NetworkJobStatus>(`${API_PREFIX}/network/discover`, {
      method: 'POST',
      timeout_ms: 30_000,
    }),

  pollAllNetworkDevices: () =>
    request<NetworkJobStatus>(`${API_PREFIX}/network/poll`, { method: 'POST', timeout_ms: 30_000 }),

  pingSweepNetwork: () =>
    request<NetworkJobStatus>(`${API_PREFIX}/network/ping-sweep`, { method: 'POST', timeout_ms: 30_000 }),

  networkJobStatus: () => request<NetworkJobStatus>(`${API_PREFIX}/network/job-status`),

  pollNetworkDevice: (id: number) =>
    request<NetworkDevice>(`${API_PREFIX}/network/devices/${id}/poll`, {
      method: 'POST',
      timeout_ms: 60_000,
    }),

  networkPollConfig: () => request<NetworkPollConfig>(`${API_PREFIX}/network/poll-config`),

  updateNetworkPollConfig: (body: Partial<NetworkPollConfigUpdate>) =>
    request<NetworkPollConfig>(`${API_PREFIX}/network/poll-config`, { method: 'PUT', json: body }),

  networkTopology: () => request<NetworkTopology>(`${API_PREFIX}/network/topology`),

  networkMapScene: (id?: number) =>
    request<NetworkMapSceneDto>(
      id && id > 0 ? `${API_PREFIX}/network/map-scenes/${id}` : `${API_PREFIX}/network/map-scene`,
    ),

  listNetworkMapScenes: () => request<NetworkMapSceneMeta[]>(`${API_PREFIX}/network/map-scenes`),

  createNetworkMapScene: (body: { title?: string; mode?: 'blank' | 'topology' }) =>
    request<NetworkMapSceneDto>(`${API_PREFIX}/network/map-scenes`, { method: 'POST', json: body }),

  saveNetworkMapScene: (body: { title?: string; scene: NetworkMapScenePayload }, id?: number, opts?: { keepalive?: boolean }) =>
    request<NetworkMapSceneDto>(
      id && id > 0 ? `${API_PREFIX}/network/map-scenes/${id}` : `${API_PREFIX}/network/map-scene`,
      { method: 'PUT', json: body, keepalive: opts?.keepalive },
    ),

  layoutNetworkMapScene: (id: number) =>
    request<NetworkMapSceneDto>(`${API_PREFIX}/network/map-scenes/${id}/layout`, { method: 'POST' }),

  traceNetworkMapScene: (id: number, body: { target: string; from_id?: string }) =>
    request<NetworkMapSceneDto>(`${API_PREFIX}/network/map-scenes/${id}/trace`, { method: 'POST', json: body }),

  deleteNetworkMapScene: (id: number) =>
    request<void>(`${API_PREFIX}/network/map-scenes/${id}`, { method: 'DELETE' }),

  networkMapLive: (binds: Array<{ type: string; id: number }>) =>
    request<NetworkMapLiveOut>(`${API_PREFIX}/network/map-live`, { method: 'POST', json: { binds } }),

  createNetworkLink: (body: {
    from_type: string
    from_id: number
    to_type: string
    to_id: number
    local_port?: string | null
    remote_port?: string | null
  }) => request<NetworkLinkDto>(`${API_PREFIX}/network/links`, { method: 'POST', json: body }),

  deleteNetworkLink: (id: number) => request<void>(`${API_PREFIX}/network/links/${id}`, { method: 'DELETE' }),

  serverAuditHosts: () => request<ServerAuditHost[]>(`${API_PREFIX}/server-audit/hosts`),

  serverAuditHost: (id: number, hours = 24) =>
    request<ServerAuditDetail>(`${API_PREFIX}/server-audit/hosts/${id}?hours=${hours}`),

  createServerAuditHost: (body: { hostname: string; label?: string | null; interval_seconds: number; notes?: string | null }) =>
    request<ServerAuditHost>(`${API_PREFIX}/server-audit/hosts`, { method: 'POST', json: body }),

  updateServerAuditHost: (
    id: number,
    body: {
      hostname?: string
      label?: string | null
      notes?: string | null
      interval_minutes?: number
      interval_seconds?: number
      enabled?: boolean
      journal_mode?: 'off' | 'errors' | 'all'
      journal_lines?: number
      retain_days?: number
    },
  ) => request<ServerAuditHost>(`${API_PREFIX}/server-audit/hosts/${id}`, { method: 'PATCH', json: body }),

  deleteServerAuditHost: (id: number) =>
    request<{ ok: boolean }>(`${API_PREFIX}/server-audit/hosts/${id}`, { method: 'DELETE' }),

  collectServerAuditHost: (id: number) =>
    request<ServerAuditHost>(`${API_PREFIX}/server-audit/hosts/${id}/collect`, { method: 'POST' }),

  serverAuditActions: () => request<ServerAuditActionCatalog>(`${API_PREFIX}/server-audit/actions`),

  serverAuditJobs: (id: number) => request<ServerAuditJob[]>(`${API_PREFIX}/server-audit/hosts/${id}/jobs`),

  createServerAuditJob: (id: number, body: { action: ServerAuditJobAction; target: string; body?: string | null }) =>
    request<ServerAuditJob>(`${API_PREFIX}/server-audit/hosts/${id}/jobs`, { method: 'POST', json: body }),

  serverAuditSsh: (
    id: number,
    body: {
      ssh_port: number
      ssh_user: string
      ssh_password: string
      action: 'logs' | 'status' | 'start' | 'stop' | 'restart' | 'gpu' | 'update-scripts'
      target?: string
      lines?: number
    },
  ) =>
    request<{ ok: boolean; exit_code: number; output: string; address?: string }>(`${API_PREFIX}/server-audit/hosts/${id}/ssh`, {
      method: 'POST',
      json: body,
      timeout_ms: 190_000,
    }),

  llmCluster: () => request<LlmCluster>(`${API_PREFIX}/llm/cluster`),

  llmHealth: () => request<LlmCluster['health']>(`${API_PREFIX}/llm/health`),

  llmAuditHosts: () => request<LlmAuditHostOption[]>(`${API_PREFIX}/llm/audit-hosts`),

  llmAudit: () => request<LlmAuditRow[]>(`${API_PREFIX}/llm/audit`),

  saveLlmNode: (body: {
    host_id: number
    role: string
    metrics_url?: string | null
    chat_base_url?: string | null
    rpc_ports?: string
    model_dir?: string
  }) => request<{ id: number }>(`${API_PREFIX}/llm/nodes`, { method: 'POST', json: body }),

  deleteLlmNode: (id: number) => request<{ ok: boolean }>(`${API_PREFIX}/llm/nodes/${id}`, { method: 'DELETE' }),

  llmJob: (id: number, body: { action: string; target?: string; body?: string | null }) =>
    request<{ id: number; status: string }>(`${API_PREFIX}/llm/nodes/${id}/jobs`, { method: 'POST', json: body }),

  llmJobs: (id: number) => request<ServerAuditJob[]>(`${API_PREFIX}/llm/nodes/${id}/jobs`),

  llmChat: (body: { node_id: number; messages: Array<{ role: string; content: string }> }) =>
    request<{ content: string; model: string | null }>(`${API_PREFIX}/llm/chat`, {
      method: 'POST',
      json: body,
      timeout_ms: 100_000,
    }),

  llmScrape: () => request<{ stored: number; failed: number }>(`${API_PREFIX}/llm/scrape`, { method: 'POST' }),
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
