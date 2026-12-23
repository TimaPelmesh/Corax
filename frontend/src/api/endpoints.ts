/** Panel API endpoint methods (single `api` object). */

import { API_BASE, API_PREFIX, WIKIRAG_IMPORT_TIMEOUT_MS, WIKIRAG_LM_TIMEOUT_MS, apiUrl, getCookie, request, requestTimeoutMessage } from './client'
import type {
  AgentBundleCreateBody,
  AgentBundleLanIp,
  AgentCollectHoldUpdate,
  AgentCollectHolds,
  AgentCollectPolicy,
  AgentCollectPolicyUpdate,
  AgentPairingRow,
  AgentTokenCreated,
  AgentTokenRow,
  AiAgentsBundle,
  AiEndpointRow,
  AiPurpose,
  AiRoleRow,
  AssetChangeLog,
  AssistAccess,
  AssistSession,
  Bitrix24Config,
  Bitrix24ImportResult,
  Bitrix24IncomingRequest,
  BitrixBotCard,
  BitrixBotPhrases,
  BitrixBotProfile,
  BitrixBotSave,
  BitrixBotSettings,
  CalendarMark,
  CalendarMarkKind,
  CalendarMarkVisibility,
  CatalogFilterHosts,
  CatalogFilterItem,
  CatalogKind,
  Computer,
  ComputerDetail,
  ComputerListResponse,
  ComputerMapListResponse,
  ComputerPingResult,
  CoraxBot,
  CoraxBotDialogs,
  DashboardCalendarItem,
  DashboardNavBadges,
  DashboardSegmentComputers,
  DashboardSegmentKind,
  DashboardSummary,
  DatabaseBackupStatus,
  DatabaseRestoreResult,
  Diagram,
  DiagramBinding,
  EmployeePortalTab,
  FleetEventRow,
  FloorComputerMarker,
  FloorIconMarker,
  FloorLayout,
  FloorLayoutSettings,
  FloorRoomRect,
  FloorWallPolyline,
  GlpiComputerRow,
  GlpiConfig,
  GlpiDepthItem,
  GlpiDeviceKind,
  GlpiDeviceRow,
  GlpiRemoteTicket,
  GlpiTestResult,
  GlpiTestTicketResult,
  GlpiTicketCheckItem,
  GlpiTicketField,
  GlpiTicketSyncResult,
  LdapConfig,
  LdapSyncResult,
  LdapTestResponse,
  LinuxInstallCommand,
  LinuxSshInstallResult,
  LlmAuditHostOption,
  LlmAuditRow,
  LlmCluster,
  LlmServerSetting,
  Monitor,
  NetworkDevice,
  NetworkDeviceCreate,
  NetworkJobStatus,
  NetworkLinkDto,
  NetworkMapLiveOut,
  NetworkMapSceneDto,
  NetworkMapSceneMeta,
  NetworkMapScenePayload,
  NetworkPollConfig,
  NetworkPollConfigUpdate,
  NetworkPrinter,
  NetworkPrinterCreate,
  NetworkTopology,
  NoteColor,
  NoteListItem,
  NoteMark,
  NoteRow,
  PrinterCleanupResult,
  PrinterPollConfig,
  PrinterPollConfigUpdate,
  PrinterPollResult,
  PrinterSchedulerStatus,
  PrinterSnmpDiscoveryResult,
  RemoteAssistMode,
  RequestCategoryTreeNode,
  RiskAiInsight,
  RiskHistory,
  RiskOverview,
  SearchResponse,
  ServerAuditActionCatalog,
  ServerAuditDetail,
  ServerAuditHost,
  ServerAuditJob,
  ServerAuditJobAction,
  ServiceRequestImportStatus,
  ServiceRequestListResponse,
  ServiceRequestRow,
  ServiceRequestTemplateListResponse,
  ServiceRequestTemplateRow,
  SettingsBoardItem,
  SoftwareCatalogRow,
  SoftwareInstallHosts,
  SoftwareItem,
  TagBrief,
  TicketHandlerConfig,
  TicketHandlerIntakeResult,
  TicketHandlerPublicContext,
  TicketHandlerPublicTicket,
  TicketHandlerRun,
  TicketHandlerStats,
  TlsMode,
  TlsStatus,
  User,
  UserDirectoryItem,
  WarehouseMovement,
  WarehousePreset,
  WarehouseRoom,
  WarehouseStockItem,
  WarehouseStockItemCreate,
  WikiRagChatPreview,
  WikiRagChatResponse,
  WikiRagCoraxImportResult,
  WikiRagDocContent,
  WikiRagDocumentRow,
  WikiRagMap,
  WikiRagSketch,
  WikiRagAtlas,
  WikiRagBoard,
  WikiRagPassages,
  WikiRagIndexSettings,
  WikiRagIndexStatus,
  WikiRagLmStudioStatus,
  WindowsWinrmInstallResult,
  WolConfig,
  WolJournalItem,
  WolStatus,
  WolWakeResult,
  ZabbixConfig,
  ZabbixHostsResponse,
  ZabbixHostStatus,
  ZabbixOverview,
  ZabbixProblemsResponse,
  ZabbixTestResult,
} from './types'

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

  agentCollectHolds: () =>
    request<AgentCollectHolds>(`${API_PREFIX}/settings/agent-policy/holds`),

  saveAgentCollectHolds: (body: AgentCollectHoldUpdate) =>
    request<AgentCollectHolds>(`${API_PREFIX}/settings/agent-policy/holds`, { method: 'PUT', json: body }),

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
      scope?: 'one' | 'selected' | 'all'
      computer_ids?: number[]
      winrm_host?: string
      winrm_port: number
      winrm_user: string
      winrm_password: string
    },
  ) =>
    request<WindowsWinrmInstallResult>(`${API_PREFIX}/agent-bundles/windows-winrm`, {
      method: 'POST',
      json: body,
      timeout_ms: body.scope && body.scope !== 'one' ? 600_000 : 180_000,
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

  wikiRagMap: () => request<WikiRagMap>(`${API_PREFIX}/wiki-rag/map`),

  wikiRagBoard: () => request<WikiRagBoard>(`${API_PREFIX}/wiki-rag/board`),

  wikiRagAtlas: () => request<WikiRagAtlas>(`${API_PREFIX}/wiki-rag/atlas`),

  exportWikiRagAtlas: async (kind: 'md' | 'docx'): Promise<void> => {
    const headers = new Headers()
    const csrf = getCookie('csrf_token')
    if (csrf) headers.set('X-CSRF-Token', csrf)
    const res = await fetch(apiUrl(`${API_PREFIX}/wiki-rag/atlas.${kind}`), {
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
    const filename = m?.[1] || `corax-knowledge-map.${kind}`
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = filename
    a.click()
    URL.revokeObjectURL(url)
  },

  wikiRagBoardRebuild: () =>
    request<WikiRagBoard>(`${API_PREFIX}/wiki-rag/board/rebuild`, {
      method: 'POST',
      timeout_ms: WIKIRAG_LM_TIMEOUT_MS,
    }),

  wikiRagSketch: () => request<WikiRagSketch>(`${API_PREFIX}/wiki-rag/sketch`),

  wikiRagSketchBuild: (body: { lm_base_url?: string | null; lm_model?: string | null }) =>
    request<WikiRagSketch>(`${API_PREFIX}/wiki-rag/sketch/build`, {
      method: 'POST',
      json: body,
      timeout_ms: WIKIRAG_LM_TIMEOUT_MS,
    }),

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

  wikiRagDocumentPassages: (id: number) =>
    request<WikiRagPassages>(`${API_PREFIX}/wiki-rag/${id}/passages`),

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
