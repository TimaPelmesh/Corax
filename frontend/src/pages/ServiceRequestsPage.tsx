import { lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from 'react'
import { createPortal } from 'react-dom'
import { Outlet, useLocation, useNavigate, useSearchParams } from 'react-router-dom'
import {
  api,
  type Computer,
  type RequestCategoryTreeNode,
  type ServiceRequestRow,
  type ServiceRequestTemplateRow,
  type UserDirectoryItem,
} from '../api'
import { useAuth } from '../AuthContext'
import { IconCheckBadge, IconClose, IconPencil } from '../components/icons'
import { RemoteConnectMenu } from '../components/RemoteConnectMenu'
import { AppModal } from '../components/ui/AppModal'
import { collectCategoryPaths } from '../requestCategories'
import { useLocale, useT } from '../i18n/LocaleContext'
import { brandReportTypographyCss } from '../lib/brandPrintCss'
import { peekCache, putCache } from '../lib/viewCache'
import { useToast } from '../ToastContext'
import {
  REQUEST_STATUSES,
  REQUEST_PRIORITIES,
  CREATE_FORM_INPUT_CLS,
  CREATE_FORM_LABEL_CLS,
  STATUS_PILL,
  DB_PAGE_SIZE_KEY,
  DB_PAGE_SIZE_OPTIONS,
  DURATION_PRESETS_MIN,
  type RequestStatus,
  type RequestPriority,
  type StatsBasis,
  type StatsGroup,
  type StatsChartMode,
  type RequestsTabId,
  type SortKey,
  isRequestStatus,
  isRequestPriority,
  readDatabasePageSize,
  sortArrow,
  scheduleListScrollRestore,
  readRecentTitles,
  readRecentAssigneeIds,
  rememberAssigneeIds,
  pushRecentTitle,
  removeRecentTitle,
  clearRecentTitles,
  parseIsoToDate,
  toDatetimeLocalValue,
  fromDatetimeLocalValue,
  fmtRuShortDateTime,
  RequestCloseDateCell,
  requestStatusLabel,
  requestPriorityLabel,
  durationPresetLabel,
  requestPluralLabel,
  requestDisplayNo,
  compareRequestId,
  CategoryPicker,
  defaultOpenedLocal,
  defaultPlannedCloseLocal,
  addMinutesToLocalDatetimeValue,
  topNWithOther,
  DonutDistribution,
  HorizontalBars,
  ComputerPicker,
  userDirectoryLabel,
  DirectoryRequesterPicker,
  DirectoryAssigneesPicker,
} from './service-requests/shared'
import { CloseTicketDialog } from './service-requests/CloseTicketDialog'
import { useConfirmDialog } from '../components/ConfirmDialog'
import { RequestsTemplatesPanel } from './service-requests/RequestsTemplatesPanel'
import { useRequestStats } from './service-requests/useRequestStats'
import { draftMatchesTicket, loadAgentDraft, type AgentDraft } from '../lib/agentDraftStore'
import { openWikiRagAgentJob } from '../lib/wikiragChatStore'

const RequestsStatsLineChart = lazy(() => import('./service-requests/RequestsStatsLineChart'))

type EditRequestNavState = {
  editRequest?: ServiceRequestRow
  editReturnPath?: string
  editReturnPage?: number
}

function requestsLookSame(prev: ServiceRequestRow[], next: ServiceRequestRow[]) {
  if (prev.length !== next.length) return false
  for (let i = 0; i < prev.length; i += 1) {
    const left = prev[i]
    const right = next[i]
    if (
      left.id !== right.id ||
      left.updated_at !== right.updated_at ||
      left.status !== right.status ||
      left.title !== right.title
    ) {
      return false
    }
  }
  return true
}

type RequestListSnap = { items: ServiceRequestRow[]; total: number }
type TicketCounts = { all: number; active: number }

function requestsListCacheKey(input: {
  tab: string
  page: number
  pageSize: number
  showAll: boolean
  query: string
  category: string
  status: string | null
  sort: string
  edit: string | null
}) {
  return [
    'requests',
    input.tab,
    input.page,
    input.pageSize,
    input.showAll ? 1 : 0,
    input.status ?? '',
    input.sort,
    input.query.trim(),
    input.category.trim(),
    input.edit ?? '',
  ].join('|')
}

const BITRIX_TITLE_PREFIX = /^\s*\[битрикс\]\s*/i

function displayRequestTitle(row: { title: string; external_source?: string | null }): string {
  const title = (row.title || '').trim()
  if (row.external_source !== 'bitrix24') return title
  return title.replace(BITRIX_TITLE_PREFIX, '').trim() || title
}

export function ServiceRequestsPage() {
  const t = useT()
  const toast = useToast()
  const { ask, dialog: confirmDialog } = useConfirmDialog()
  const { locale } = useLocale()
  const location = useLocation()
  const navigate = useNavigate()
  const [searchParams, setSearchParams] = useSearchParams()
  const { user } = useAuth()
  const canManageRequests = Boolean(user?.is_superuser || user?.role === 'editor')

  const tab = useMemo<RequestsTabId>(() => {
    const p = location.pathname
    if (p === '/requests/stats') return 'stats'
    if (p === '/requests/templates') return 'templates'
    return 'database'
  }, [location.pathname])

  const initialPageSize = readDatabasePageSize()
  const initialList = peekCache<RequestListSnap>(
    requestsListCacheKey({
      tab,
      page: 1,
      pageSize: initialPageSize,
      showAll: initialPageSize <= 0,
      query: '',
      category: '',
      status: null,
      sort: 'id_desc',
      edit: searchParams.get('edit'),
    }),
  )
  const [ticketCounts, setTicketCounts] = useState<TicketCounts | null>(null)

  const [rows, setRows] = useState<ServiceRequestRow[]>(initialList?.items ?? [])
  const [total, setTotal] = useState(initialList?.total ?? 0)
  const [loading, setLoading] = useState(!initialList)
  const [listError, setListError] = useState<string | null>(null)
  const editingTicketRef = useRef(0)
  const [filterStatus, setFilterStatus] = useState<string | null>(null)
  const [pdfBusy, setPdfBusy] = useState(false)
  const [alignDatesBusy, setAlignDatesBusy] = useState(false)
  const [dbPage, setDbPage] = useState(1)
  const [dbPageSize, setDbPageSize] = useState(readDatabasePageSize)
  const showAllRows = dbPageSize <= 0

  const [pcList, setPcList] = useState<Computer[]>([])
  const [categoryTree, setCategoryTree] = useState<RequestCategoryTreeNode[]>([])
  const categoryPaths = useMemo(() => collectCategoryPaths(categoryTree), [categoryTree])
  const [userDir, setUserDir] = useState<UserDirectoryItem[]>([])
  const [recentTitles, setRecentTitles] = useState<string[]>(() =>
    typeof localStorage !== 'undefined' ? readRecentTitles() : [],
  )
  const [recentAssigneeIds, setRecentAssigneeIds] = useState<number[]>(() =>
    typeof localStorage !== 'undefined' ? readRecentAssigneeIds() : [],
  )
  const [title, setTitle] = useState('')
  const [aiTitleSuggestion, setAiTitleSuggestion] = useState('')
  const [aiCategorySuggestion, setAiCategorySuggestion] = useState('')
  const [aiSuggestBusy, setAiSuggestBusy] = useState(false)
  const [description, setDescription] = useState('')
  const [showDescription, setShowDescription] = useState(false)
  const [requesterName, setRequesterName] = useState('')
  const [category, setCategory] = useState('')
  const [createStatus, setCreateStatus] = useState<RequestStatus>('open')
  const [priority, setPriority] = useState<RequestPriority>('normal')
  const [requestLocation, setRequestLocation] = useState('')
  const [openedAtLocal, setOpenedAtLocal] = useState(defaultOpenedLocal())
  const [plannedCloseLocal, setPlannedCloseLocal] = useState('')
  const [allowWrites, setAllowWrites] = useState(false)
  const [agentDraft, setAgentDraft] = useState<AgentDraft | null>(() => loadAgentDraft())
  useEffect(() => {
    const sync = () => setAgentDraft(loadAgentDraft())
    window.addEventListener('corax-agent-draft', sync)
    window.addEventListener('focus', sync)
    return () => {
      window.removeEventListener('corax-agent-draft', sync)
      window.removeEventListener('focus', sync)
    }
  }, [])
  const [usePlannedClose, setUsePlannedClose] = useState(false)
  const [closedAtLocal, setClosedAtLocal] = useState('')
  const [closedSameAsPlanned, setClosedSameAsPlanned] = useState(true)
  const [assigneeIds, setAssigneeIds] = useState<number[]>([])
  const [computerId, setComputerId] = useState('')
  const [createTemplateSelect, setCreateTemplateSelect] = useState('')
  const [saving, setSaving] = useState(false)

  const [tplRows, setTplRows] = useState<ServiceRequestTemplateRow[]>([])
  const [tplTotal, setTplTotal] = useState(0)
  const [tplLoading, setTplLoading] = useState(false)
  const [tplBusy, setTplBusy] = useState(false)
  const [tplTitle, setTplTitle] = useState('')
  const [tplDescription, setTplDescription] = useState('')
  const [tplStatus, setTplStatus] = useState<RequestStatus>('open')
  const [tplPriority, setTplPriority] = useState<RequestPriority>('normal')
  const [tplRequesterName, setTplRequesterName] = useState('')
  const [tplCategory, setTplCategory] = useState('')
  const [tplOpenedAtLocal, setTplOpenedAtLocal] = useState(defaultOpenedLocal())
  const [tplPlannedCloseLocal, setTplPlannedCloseLocal] = useState(defaultPlannedCloseLocal())
  const [tplClosedAtLocal, setTplClosedAtLocal] = useState('')
  const [tplClosedSameAsPlanned, setTplClosedSameAsPlanned] = useState(true)
  const [tplAssigneeIds, setTplAssigneeIds] = useState<number[]>([])
  const [tplComputerId, setTplComputerId] = useState('')
  const [tplEditingId, setTplEditingId] = useState<number | null>(null)

  const [datesEdit, setDatesEdit] = useState<{
    id: number
    opened: string
    planned: string
    closed: string
  } | null>(null)
  // dates editor removed from DB row UI (moved to modal later if needed)
  // const [datesBusy, setDatesBusy] = useState(false)

  const [query, setQuery] = useState('')
  const [sortKey, setSortKey] = useState<SortKey>('id_desc')
  const [editingRequestId, setEditingRequestId] = useState<number | null>(null)
  const [ticketFormOpen, setTicketFormOpen] = useState(false)
  const [editDeleting, setEditDeleting] = useState(false)
  const [filterCategory, setFilterCategory] = useState<string>('')
  const [reportOpen, setReportOpen] = useState(false)
  const [closeDialog, setCloseDialog] = useState<{
    row: ServiceRequestRow
    saving: boolean
  } | null>(null)
  const [statsFrom, setStatsFrom] = useState<string>('')
  const [statsTo, setStatsTo] = useState<string>('')
  const [statsBasis, setStatsBasis] = useState<StatsBasis>('opened')
  const [statsGroup, setStatsGroup] = useState<StatsGroup>('day')
  const [statsChartMode, setStatsChartMode] = useState<StatsChartMode>('status')
  const [statsTopN, setStatsTopN] = useState(8)
  const [statsOnlyWithPlanned, setStatsOnlyWithPlanned] = useState(false)
  const [statsOnlyOverdue, setStatsOnlyOverdue] = useState(false)
  const [execReportTitle, setExecReportTitle] = useState(t('requests.reportDefaults.title'))
  const [execReportAudience, setExecReportAudience] = useState(t('requests.reportDefaults.audience'))
  const [execReportAuthor, setExecReportAuthor] = useState('')
  const statusFilterOptions = useMemo(
    () => [
      { id: 'open', label: t('requests.status.openPlural') },
      { id: 'in_progress', label: t('requests.status.inProgress') },
      { id: 'done', label: t('requests.status.donePlural') },
      { id: 'cancelled', label: t('requests.status.cancelledPlural') },
    ],
    [t],
  )

  const [execIncludeNarrative, setExecIncludeNarrative] = useState(true)
  const [execIncludeChart, setExecIncludeChart] = useState(true)
  const [execIncludeDistributions, setExecIncludeDistributions] = useState(true)
  const [execIncludeAssigneeLoad, setExecIncludeAssigneeLoad] = useState(true)

  const suggestedAssignees = useMemo(() => {
    const ids: number[] = []
    const known = new Set(userDir.map((user) => user.id))
    const push = (id: number) => {
      if (!known.has(id) || ids.includes(id)) return
      ids.push(id)
    }
    for (const id of recentAssigneeIds) push(id)
    const newest = [...rows].sort((a, b) => b.id - a.id)
    for (const row of newest) {
      for (const id of row.assignee_ids ?? []) push(id)
      if (ids.length >= 3) break
    }
    return ids
      .slice(0, 3)
      .map((id) => userDir.find((user) => user.id === id))
      .filter((user): user is UserDirectoryItem => Boolean(user))
  }, [recentAssigneeIds, rows, userDir])

  const createFormAssignees = useMemo(
    () =>
      assigneeIds
        .map((id) => userDir.find((u) => u.id === id))
        .filter((u): u is UserDirectoryItem => Boolean(u)),
    [assigneeIds, userDir],
  )

  const sortHint = useCallback(
    (asc: SortKey, desc?: SortKey) => {
      // If only one key is provided (e.g. *_desc), show "↓" when active, otherwise "↕".
      if (!desc) return sortArrow(sortKey === asc)
      // If asc/desc pair is provided, show ↑ or ↓ depending on active key, otherwise ↕.
      if (sortKey === asc) return <span className="ml-1 text-[var(--color-fg-muted)]">↑</span>
      if (sortKey === desc) return <span className="ml-1 text-[var(--color-fg-muted)]">↓</span>
      return <span className="ml-1 text-[var(--color-fg-subtle)]">↕</span>
    },
    [sortKey],
  )

  const rememberCounts = useCallback((all: number | undefined, active: number | undefined) => {
    if (all == null && active == null) return
    setTicketCounts((prev) => ({
      all: all ?? prev?.all ?? 0,
      active: active ?? prev?.active ?? 0,
    }))
  }, [])

  const {
    statsRows,
    statsSeries,
    statsCategoryItems,
    statsRequesterItems,
    statsAssigneeItems,
    statsAssigneeDetail,
    statsAssigneeLoadTotal,
    statsPriorityItems,
    statsStatusItems,
    statsKpi,
    statsPeriodLabel,
  } = useRequestStats(rows, {
    from: statsFrom,
    to: statsTo,
    basis: statsBasis,
    group: statsGroup,
    onlyWithPlanned: statsOnlyWithPlanned,
    onlyOverdue: statsOnlyOverdue,
  })

  const statsLineChart = useMemo(() => {
    const labels = statsSeries.items.map((x) => x.key)
    const data = statsSeries.items.map((x) => x.total)
    const statusDatasetDefs = [
      { key: 'open', label: t('requests.statsData.openSeries'), color: '#2563eb', bg: 'rgb(37 99 235 / 0.12)' },
      { key: 'in_progress', label: t('requests.statsData.inProgressSeries'), color: '#60a5fa', bg: 'rgb(96 165 250 / 0.12)' },
      { key: 'done', label: t('requests.statsData.doneSeries'), color: '#93c5fd', bg: 'rgb(147 197 253 / 0.12)' },
      { key: 'cancelled', label: t('requests.statsData.cancelledSeries'), color: '#94a3b8', bg: 'rgb(148 163 184 / 0.12)' },
    ] as const
    const statusDatasets =
      statsChartMode === 'status'
        ? statusDatasetDefs
            .map((d) => ({
              label: d.label,
              data: statsSeries.items.map((x) => Number(x.byStatus[d.key] ?? 0)),
              borderColor: d.color,
              backgroundColor: d.bg,
              pointRadius: 2,
              tension: 0.22,
            }))
            // Professional look: hide zero-only status lines (e.g. no open tickets).
            .filter((ds) => ds.data.some((v) => v > 0))
        : []
    return {
      data: {
        labels,
        datasets:
          statsChartMode === 'status'
            ? statusDatasets
            : [
                {
                  label: t('requests.statsData.requestsSeries'),
                  data,
                  borderColor: 'rgb(37 99 235)',
                  backgroundColor: 'rgb(37 99 235 / 0.12)',
                  pointRadius: 3,
                  pointHoverRadius: 5,
                  tension: 0.25,
                  fill: true,
                },
              ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: { display: statsChartMode === 'status' && statusDatasets.length > 0 },
          tooltip: { enabled: true },
        },
        scales: {
          x: { ticks: { maxRotation: 0, autoSkip: true } },
          y: { beginAtZero: true, ticks: { precision: 0 } },
        },
      } as const,
    }
  }, [statsChartMode, statsSeries.items, t])

  const visibleRows = useMemo(() => {
    const qRaw = query.trim()
    const q = qRaw.toLowerCase()
    const qId = (() => {
      const t = qRaw.replace(/^#/, '').trim()
      if (!t) return null
      const n = Number.parseInt(t, 10)
      return Number.isFinite(n) ? n : null
    })()

    const filteredBySearch = !q
      ? rows
      : rows.filter((r) => {
          if (qId != null && (r.id === qId || r.glpi_id === qId || r.ticket_no === qId)) return true
          const parts = [
            String(r.id),
            r.ticket_no != null ? String(r.ticket_no) : '',
            r.glpi_id != null ? String(r.glpi_id) : '',
            r.title ?? '',
            r.requester_name ?? '',
            r.category ?? '',
            r.computer_hostname ?? '',
            r.glpi_status ?? '',
            r.glpi_priority ?? '',
          ]
          return parts.join(' | ').toLowerCase().includes(q)
        })

    const filtered =
      filterCategory.trim()
        ? filteredBySearch.filter((r) => (r.category ?? '').startsWith(filterCategory.trim()))
        : filteredBySearch

    const prioRank = (p: string) => (p === 'high' ? 3 : p === 'normal' ? 2 : p === 'low' ? 1 : 0)
    const ts = (iso: string | null | undefined) => {
      if (!iso) return -Infinity
      const d = parseIsoToDate(iso)
      return d ? d.getTime() : -Infinity
    }

    return filtered.slice().sort((a, b) => {
      if (sortKey === 'opened_desc') {
        const ka = ts(a.opened_at ?? a.created_at)
        const kb = ts(b.opened_at ?? b.created_at)
        if (kb !== ka) return kb - ka
        return b.id - a.id
      }
      if (sortKey === 'closed_desc') {
        const closeIso = (r: ServiceRequestRow) => r.closed_at ?? r.planned_close_at
        const ka = ts(closeIso(a))
        const kb = ts(closeIso(b))
        if (kb !== ka) return kb - ka
        return b.id - a.id
      }
      if (sortKey === 'id_asc') return compareRequestId(a, b, 'asc')
      if (sortKey === 'id_desc') return compareRequestId(a, b, 'desc')
      if (sortKey === 'priority_desc') {
        const ka = prioRank(a.priority)
        const kb = prioRank(b.priority)
        if (kb !== ka) return kb - ka
        return compareRequestId(a, b, 'desc')
      }
      return compareRequestId(a, b, 'desc')
    })
  }, [filterCategory, query, rows, sortKey])

  const dbPageCount = useMemo(() => {
    if (showAllRows) return 1
    const n =
      tab === 'database' &&
      !showAllRows &&
      !query.trim() &&
      !filterCategory.trim() &&
      sortKey === 'id_desc'
        ? total
        : visibleRows.length
    return Math.max(1, Math.ceil(n / Math.max(1, dbPageSize)))
  }, [
    showAllRows,
    dbPageSize,
    filterCategory,
    query,
    sortKey,
    tab,
    total,
    visibleRows.length,
  ])

  const dbListTotal = useMemo(() => {
    if (
      tab === 'database' &&
      !showAllRows &&
      !query.trim() &&
      !filterCategory.trim() &&
      sortKey === 'id_desc'
    ) {
      return total
    }
    return visibleRows.length
  }, [showAllRows, filterCategory, query, sortKey, tab, total, visibleRows.length])

  const dbRowsToRender = useMemo(() => {
    if (tab !== 'database') return visibleRows
    // Server already returned one page for the default sort/filter path.
    const serverPaged =
      !showAllRows && !query.trim() && !filterCategory.trim() && sortKey === 'id_desc'
    if (serverPaged || showAllRows) return visibleRows
    const p = Math.min(dbPage, dbPageCount)
    const start = (p - 1) * dbPageSize
    return visibleRows.slice(start, start + dbPageSize)
  }, [tab, visibleRows, dbPage, dbPageCount, dbPageSize, showAllRows, query, filterCategory, sortKey])

  const fetchList = useCallback(async () => {
    const editId = searchParams.get('edit')
    const clientFiltered = Boolean(query.trim() || filterCategory.trim())
    const needAll =
      tab === 'stats' || Boolean(editId) || showAllRows || clientFiltered || sortKey !== 'id_desc'
    const statusFilter = filterStatus && !editId ? filterStatus : undefined
    const listQuery = { brief: true as const, counts: true as const, ...(statusFilter ? { status: statusFilter } : {}) }
    return needAll
      ? await api.serviceRequestsAll(listQuery)
      : await api.serviceRequests({
          limit: dbPageSize,
          skip: (dbPage - 1) * dbPageSize,
          ...listQuery,
        })
  }, [dbPage, dbPageSize, showAllRows, filterCategory, filterStatus, query, searchParams, sortKey, tab])

  const load = useCallback(async () => {
    const key = requestsListCacheKey({
      tab,
      page: dbPage,
      pageSize: dbPageSize,
      showAll: showAllRows,
      query,
      category: filterCategory,
      status: filterStatus,
      sort: sortKey,
      edit: searchParams.get('edit'),
    })
    const cached = peekCache<RequestListSnap>(key)
    if (cached) {
      setRows(cached.items)
      setTotal(cached.total)
      setLoading(false)
    } else {
      setLoading(true)
    }
    try {
      const r = await fetchList()
      const items = Array.isArray(r.items) ? r.items : []
      const nextTotal = typeof r.total === 'number' ? r.total : items.length
      putCache(key, { items, total: nextTotal })
      setRows(items)
      setTotal(nextTotal)
      setListError(null)
      rememberCounts(r.all_total ?? nextTotal, r.active)
    } catch (e) {
      const message = e instanceof Error ? e.message : t('requests.errors.generic')
      setListError(message)
      toast.error(message)
    } finally {
      setLoading(false)
    }
  }, [fetchList, filterCategory, filterStatus, dbPage, dbPageSize, query, rememberCounts, searchParams, showAllRows, sortKey, t, tab, toast])

  const refreshList = useCallback(async () => {
    const key = requestsListCacheKey({
      tab,
      page: dbPage,
      pageSize: dbPageSize,
      showAll: showAllRows,
      query,
      category: filterCategory,
      status: filterStatus,
      sort: sortKey,
      edit: searchParams.get('edit'),
    })
    try {
      const r = await fetchList()
      const items = Array.isArray(r.items) ? r.items : []
      const nextTotal = typeof r.total === 'number' ? r.total : items.length
      putCache(key, { items, total: nextTotal })
      setRows((prev) => (requestsLookSame(prev, items) ? prev : items))
      setTotal((prev) => (prev === nextTotal ? prev : nextTotal))
      setListError(null)
      rememberCounts(r.all_total ?? nextTotal, r.active)
    } catch {
      // The list on screen stays. The next pass tries again.
    }
  }, [dbPage, dbPageSize, fetchList, filterCategory, filterStatus, query, rememberCounts, searchParams, showAllRows, sortKey, tab])

  function stripEditQuery() {
    setSearchParams(
      (prev) => {
        if (!prev.has('edit')) return prev
        const next = new URLSearchParams(prev)
        next.delete('edit')
        return next
      },
      { replace: true },
    )
  }

  function beginEditRequest(row: ServiceRequestRow) {
    const token = ++editingTicketRef.current
    populateFormFromRequest(row)
    setEditingRequestId(row.id)
    setTicketFormOpen(true)
    if (row.description != null) return
    void api
      .serviceRequest(row.id)
      .then((full) => {
        if (editingTicketRef.current !== token) return
        setDescription(full.description ?? '')
        setShowDescription(Boolean((full.description ?? '').trim()))
      })
      .catch(() => {
        /* the form still opens; the body can be typed in */
      })
  }

  useEffect(() => {
    const raw = searchParams.get('edit')
    if (!raw) return
    const id = Number.parseInt(raw, 10)
    if (!Number.isFinite(id) || id <= 0) return
    const navState = (location.state as EditRequestNavState | null) ?? null
    const fromState = navState?.editRequest?.id === id ? navState.editRequest : undefined
    const row = fromState ?? (loading ? undefined : rows.find((r) => r.id === id))
    if (row) {
      beginEditRequest(row)
      stripEditQuery()
      return
    }
    if (loading) return
    let cancelled = false
    void api
      .serviceRequest(id)
      .then((fetched) => {
        if (cancelled) return
        beginEditRequest(fetched)
        stripEditQuery()
      })
      .catch(() => {
        if (cancelled) return
        toast.error(t('requests.errors.editNotFound'))
        stripEditQuery()
      })
    return () => {
      cancelled = true
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [loading, rows, searchParams, location.state, location.pathname])

  const loadTemplates = useCallback(async () => {
    setTplLoading(true)
    try {
      const r = await api.serviceRequestTemplates({ limit: 300 })
      setTplRows(r.items)
      setTplTotal(r.total)
    } catch (e) {
      toast.error(e instanceof Error ? e.message : t('requests.errors.generic'))
      setTplRows([])
      setTplTotal(0)
    } finally {
      setTplLoading(false)
    }
  }, [t])

  useEffect(() => {
    void load()
  }, [load])

  useEffect(() => {
    if (tab !== 'database' && tab !== 'stats') return
    const heavy =
      tab === 'stats' ||
      showAllRows ||
      Boolean(query.trim() || filterCategory.trim()) ||
      sortKey !== 'id_desc' ||
      Boolean(searchParams.get('edit'))
    const period = heavy ? 30_000 : 12_000
    const tick = () => {
      if (document.visibilityState === 'hidden') return
      void refreshList()
    }
    const timer = window.setInterval(tick, period)
    const onVisible = () => {
      if (document.visibilityState === 'visible') void refreshList()
    }
    document.addEventListener('visibilitychange', onVisible)
    return () => {
      window.clearInterval(timer)
      document.removeEventListener('visibilitychange', onVisible)
    }
  }, [filterCategory, query, refreshList, searchParams, showAllRows, sortKey, tab])

  useEffect(() => {
    if (loading) return
    if (tab !== 'database' && tab !== 'stats') return
    scheduleListScrollRestore(location.pathname)
  }, [loading, tab, location.pathname, visibleRows.length, dbPage])

  useEffect(() => {
    setDbPage(1)
  }, [query, filterCategory, filterStatus, sortKey])

  useEffect(() => {
    if (dbPage > dbPageCount) setDbPage(dbPageCount)
  }, [dbPage, dbPageCount])

  useEffect(() => {
    if (!ticketFormOpen && tab !== 'templates') return
    void (async () => {
      try {
        const r = await api.computers({ limit: 500 })
        setPcList(r.items)
      } catch {
        setPcList([])
      }
    })()
  }, [tab, ticketFormOpen])

  useEffect(() => {
    void (async () => {
      try {
        setCategoryTree(await api.requestCategories())
      } catch {
        setCategoryTree([])
      }
    })()
  }, [])

  useEffect(() => {
    void (async () => {
      try {
        setUserDir(await api.usersDirectory())
      } catch {
        setUserDir([])
      }
    })()
  }, [])

  const myIdentityIds = useMemo(() => {
    const ids: number[] = []
    if (!user) return ids
    if (user.linked_directory_user_id) ids.push(user.linked_directory_user_id)
    else ids.push(user.id)
    return ids
  }, [user])

  const myRequesterDefault = useMemo(() => {
    if (!user) return ''
    if (user.linked_directory_full_name?.trim()) return user.linked_directory_full_name.trim()
    if (user.linked_directory_username?.trim()) return user.linked_directory_username.trim()
    return (user.full_name || user.username || '').trim()
  }, [user])

  useEffect(() => {
    if (!ticketFormOpen || editingRequestId != null) return
    if (assigneeIds.length === 0 && myIdentityIds.length > 0) {
      setAssigneeIds(myIdentityIds)
    }
    if (!requesterName.trim() && myRequesterDefault) {
      setRequesterName(myRequesterDefault)
    }
    // Only seed once identity is known; don't fight user edits after that.
    // eslint-disable-next-line react-hooks/exhaustive-deps -- intentional one-shot defaults when identity arrives
  }, [ticketFormOpen, editingRequestId, user?.id, user?.linked_directory_user_id, myRequesterDefault])

  useEffect(() => {
    if (tab !== 'templates' && !ticketFormOpen) return
    void loadTemplates()
  }, [tab, ticketFormOpen, loadTemplates])

  // Hotkeys for fast duration planning (Alt+1..4)
  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if (!e.altKey || e.ctrlKey || e.metaKey || e.shiftKey) return
      const map: Record<string, number> = { '1': 15, '2': 30, '3': 60, '4': 90 }
      const mins = map[e.key]
      if (!mins) return
      e.preventDefault()
      if (ticketFormOpen) {
        setUsePlannedClose(true)
        setPlannedCloseLocal((prev) => addMinutesToLocalDatetimeValue(openedAtLocal, mins) || prev)
      }
      if (tab === 'templates') {
        setTplPlannedCloseLocal((prev) => addMinutesToLocalDatetimeValue(tplOpenedAtLocal, mins) || prev)
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [openedAtLocal, tab, ticketFormOpen, tplOpenedAtLocal])

  useEffect(() => {
    if (!closedSameAsPlanned) return
    if (createStatus !== 'done' && createStatus !== 'cancelled') return
    setClosedAtLocal(plannedCloseLocal)
  }, [closedSameAsPlanned, plannedCloseLocal, createStatus])

  useEffect(() => {
    if (!tplClosedSameAsPlanned) return
    setTplClosedAtLocal(tplPlannedCloseLocal)
    if (tplPlannedCloseLocal.trim()) {
      setTplStatus((prev) => (prev === 'cancelled' ? 'cancelled' : 'done'))
    }
  }, [tplClosedSameAsPlanned, tplPlannedCloseLocal])

  function resetCreateFormAfterSubmit() {
    setCreateStatus('open')
    setPriority('normal')
    setRequestLocation('')
    setOpenedAtLocal(defaultOpenedLocal())
    setPlannedCloseLocal('')
    setUsePlannedClose(false)
    setClosedAtLocal('')
    setClosedSameAsPlanned(true)
    setAssigneeIds(myIdentityIds.length ? [...myIdentityIds] : [])
    setComputerId('')
    setRequesterName(myRequesterDefault)
    setCategory('')
    setAiTitleSuggestion('')
    setAiCategorySuggestion('')
    setAiSuggestBusy(false)
    setShowDescription(false)
    setEditingRequestId(null)
    setTicketFormOpen(false)
  }

  function populateFormFromRequest(t: ServiceRequestRow) {
    setTitle(t.title ?? '')
    setAiTitleSuggestion((t.ai_title_suggestion ?? '').trim())
    setAiCategorySuggestion('')
    setDescription(t.description ?? '')
    setShowDescription(Boolean(t.description?.trim()))
    setRequesterName((t.requester_name ?? '').trim())
    setCategory((t.category ?? '').trim())
    setRequestLocation((t.location ?? '').trim())
    const status = isRequestStatus(t.status) ? t.status : 'open'
    setCreateStatus(status)
    setPriority(isRequestPriority(t.priority) ? t.priority : 'normal')
    setAssigneeIds(Array.isArray(t.assignee_ids) ? [...t.assignee_ids] : [])
    setComputerId(t.computer_id != null ? String(t.computer_id) : '')
    setOpenedAtLocal(
      t.opened_at
        ? toDatetimeLocalValue(t.opened_at)
        : t.created_at
          ? toDatetimeLocalValue(t.created_at)
          : defaultOpenedLocal(),
    )
    const planned = t.planned_close_at ? toDatetimeLocalValue(t.planned_close_at) : ''
    const closed = t.closed_at ? toDatetimeLocalValue(t.closed_at) : ''
    const isClosedLike = status === 'done' || status === 'cancelled'
    if (status === 'open') {
      setPlannedCloseLocal('')
      setUsePlannedClose(false)
      setClosedAtLocal('')
      setClosedSameAsPlanned(true)
    } else if (isClosedLike) {
      const closeVal = closed || planned || defaultOpenedLocal()
      const datesMatch = !planned || !closed || planned === closed
      setPlannedCloseLocal(datesMatch ? closeVal : planned)
      setUsePlannedClose(true)
      setClosedAtLocal(datesMatch ? closeVal : closed)
      setClosedSameAsPlanned(datesMatch)
    } else {
      setPlannedCloseLocal(planned)
      setUsePlannedClose(Boolean(planned.trim()))
      setClosedAtLocal('')
      setClosedSameAsPlanned(true)
    }
  }

  useEffect(() => {
    if (editingRequestId == null || !canManageRequests) return
    let cancelled = false
    setAiSuggestBusy(true)
    void api
      .suggestServiceRequestAi(editingRequestId, { persist: false })
      .then((out) => {
        if (cancelled) return
        const nextTitle = (out.title_suggestion || '').trim()
        const nextCategory = (out.category || '').trim()
        if (nextTitle) setAiTitleSuggestion(nextTitle)
        if (nextCategory) setAiCategorySuggestion(nextCategory)
      })
      .catch(() => {
        /* keep the form usable */
      })
      .finally(() => {
        if (!cancelled) setAiSuggestBusy(false)
      })
    return () => {
      cancelled = true
      setAiSuggestBusy(false)
    }
  }, [canManageRequests, editingRequestId])

  function openCreateForm() {
    setTitle('')
    setDescription('')
    resetCreateFormAfterSubmit()
    setTicketFormOpen(true)
  }

  function openRequestForEdit(t: ServiceRequestRow) {
    beginEditRequest(t)
  }

  function cancelEditing() {
    if (saving || editDeleting) return
    setTitle('')
    setDescription('')
    resetCreateFormAfterSubmit()
    stripEditQuery()
  }

  function delegateToAssistant() {
    const subject = title.trim()
    if (!subject || saving || editDeleting) return
    const host =
      pcList.find((c) => String(c.id) === computerId)?.hostname ||
      rows.find((r) => r.id === editingRequestId)?.computer_hostname ||
      ''
    const names = createFormAssignees.map((u) => userDirectoryLabel(u)).join(', ')
    const lines = [
      '[[corax-delegate]]',
      editingRequestId != null ? `Номер: #${editingRequestId}` : 'Номер: черновик, ещё не сохранена',
      `Заголовок: ${subject}`,
      `Описание: ${description.trim() || '—'}`,
      `Инициатор: ${requesterName.trim() || '—'}`,
      `Категория: ${category.trim() || '—'}`,
      `Статус: ${requestStatusLabel(createStatus)}`,
      `Приоритет: ${requestPriorityLabel(priority)}`,
      `Ответственные: ${names || '—'}`,
      `Компьютер: ${host || '—'}`,
      `Место: ${requestLocation.trim() || '—'}`,
      `Срок: ${plannedCloseLocal.trim() || '—'}`,
      '',
      'Разбери заявку по шагам: прочитай текст, найди её в CORAX, посмотри связанные объекты и базу знаний.',
      'Предложи решение сводкой. Статус не меняй и заявку не закрывай — это делает оператор.',
    ]
    openWikiRagAgentJob({
      message: lines.join('\n'),
      fallbackTitle: t('wikirag.chat.newSessionTitle'),
      emptyModelResponse: t('wikirag.chat.emptyModelResponse'),
      errorFallback: t('wikirag.chat.lmError'),
      allowWrites,
    })
    navigate('/knowledge-base/wikirag')
  }

  useEffect(() => {
    if (!ticketFormOpen) return
    function onKey(e: KeyboardEvent) {
      if (e.key !== 'Escape') return
      if (closeDialog) return
      e.preventDefault()
      cancelEditing()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
    // cancelEditing reads saving/editDeleting from the render that registered this listener
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ticketFormOpen, closeDialog, saving, editDeleting])

  async function onSubmitRequest(e: FormEvent) {
    e.preventDefault()
    if (!title.trim()) return
    if (!openedAtLocal.trim()) {
      toast.error(t('requests.errors.openedRequired'))
      return
    }
    setSaving(true)
    try {
      const isOpenLike = createStatus === 'open' || createStatus === 'in_progress'
      const isClosedLike = createStatus === 'done' || createStatus === 'cancelled'
      const plannedValue =
        createStatus === 'open'
          ? ''
          : createStatus === 'in_progress'
            ? usePlannedClose
              ? plannedCloseLocal.trim()
              : ''
            : plannedCloseLocal.trim()
      const closedLocalValue = isClosedLike
        ? closedSameAsPlanned
          ? plannedCloseLocal
          : closedAtLocal
        : ''
      const closedParsed = closedLocalValue.trim() ? fromDatetimeLocalValue(closedLocalValue) : null
      if (isClosedLike && !closedParsed) {
        toast.error(t('requests.errors.closedRequired'))
        setSaving(false)
        return
      }
      const body = {
        title: title.trim(),
        description: description.trim() || null,
        status: createStatus,
        priority,
        location: requestLocation.trim() || null,
        requester_name: requesterName.trim() || null,
        category: category.trim() || null,
        computer_id: computerId ? Number(computerId) : null,
        assignee_ids: assigneeIds,
        opened_at: fromDatetimeLocalValue(openedAtLocal),
        planned_close_at: plannedValue ? fromDatetimeLocalValue(plannedValue) : null,
        closed_at: isOpenLike ? null : closedParsed,
      }

      if (editingRequestId != null) {
        const previous = rows.find((r) => r.id === editingRequestId)
        const updated = await api.updateServiceRequest(editingRequestId, {
          ...body,
          closed_at: body.closed_at,
        })
        setRows((prev) => prev.map((r) => (r.id === updated.id ? updated : r)))
        if (previous) {
          const wasActive = previous.status === 'open' || previous.status === 'in_progress'
          const nowActive = updated.status === 'open' || updated.status === 'in_progress'
          if (wasActive !== nowActive) {
            setTicketCounts((prev) =>
              prev ? { ...prev, active: Math.max(0, prev.active + (nowActive ? 1 : -1)) } : prev,
            )
          }
        }
        rememberAssigneeIds(assigneeIds)
        setRecentAssigneeIds(readRecentAssigneeIds())
        setTitle('')
        setDescription('')
        resetCreateFormAfterSubmit()
        toast.ok(t('requests.messages.saved'))
        window.dispatchEvent(new Event('corax:assignee-notifications'))
      } else {
        await api.createServiceRequest(body)
        pushRecentTitle(title.trim())
        setRecentTitles(readRecentTitles())
        rememberAssigneeIds(assigneeIds)
        setRecentAssigneeIds(readRecentAssigneeIds())
        setTitle('')
        setDescription('')
        resetCreateFormAfterSubmit()
        toast.ok(t('requests.messages.created'))
        await load()
        window.dispatchEvent(new Event('corax:assignee-notifications'))
      }
    } catch (e) {
      toast.error(e instanceof Error ? e.message : t('requests.errors.generic'))
    } finally {
      setSaving(false)
    }
  }

  async function downloadPdf() {
    setPdfBusy(true)
    try {
      await api.exportServiceRequestsPdf({ status: filterStatus, limit: showAllRows ? 2000 : 400 })
      toast.ok(t('requests.messages.pdfSaved'))
    } catch (e) {
      toast.error(e instanceof Error ? e.message : t('requests.errors.generic'))
    } finally {
      setPdfBusy(false)
    }
  }

  async function alignPlannedToClosedDates() {
    if (alignDatesBusy) return
    const targets = rows.filter((r) => Boolean(r.closed_at) && (r.planned_close_at ?? '') !== (r.closed_at ?? ''))
    if (!targets.length) {
      toast.info(t('requests.database.alignDatesNone'))
      return
    }
    const ok = await ask({
      title: t('common.confirm'),
      body: t('requests.database.alignDatesConfirm', { count: targets.length }),
      confirmLabel: t('common.confirm'),
    })
    if (!ok) return
    setAlignDatesBusy(true)
    try {
      const chunk = 6
      for (let i = 0; i < targets.length; i += chunk) {
        await Promise.all(
          targets.slice(i, i + chunk).map((r) =>
            api.updateServiceRequest(r.id, { planned_close_at: r.closed_at }),
          ),
        )
      }
      toast.ok(t('requests.database.alignDatesDone', { count: targets.length }))
      await load()
    } catch (e) {
      toast.error(e instanceof Error ? e.message : t('requests.errors.generic'))
    } finally {
      setAlignDatesBusy(false)
    }
  }

  function escapeHtml(v: string): string {
    return v
      .replaceAll('&', '&amp;')
      .replaceAll('<', '&lt;')
      .replaceAll('>', '&gt;')
      .replaceAll('"', '&quot;')
      .replaceAll("'", '&#39;')
  }

  async function downloadExecutivePdf() {
    try {
      const chartCanvas = document.querySelector('.stats-report canvas') as HTMLCanvasElement | null
      const chartImage = chartCanvas ? chartCanvas.toDataURL('image/png', 1.0) : null
      const categoryTop = topNWithOther(statsCategoryItems, statsTopN, t('requests.statsData.otherCategories')).slice(0, statsTopN)
      const requesterTop = topNWithOther(statsRequesterItems, statsTopN, t('requests.statsData.otherUsers')).slice(0, statsTopN)
      const assigneeTop = statsAssigneeItems.slice(0, 20)
      const statusTop = topNWithOther(statsStatusItems, 8, t('requests.statsData.otherStatuses'))
      const priorityTop = topNWithOther(statsPriorityItems, 8, t('requests.statsData.otherPriorities'))
      const loc = locale === 'en' ? 'en-GB' : 'ru-RU'
      const nowText = new Date().toLocaleString(loc, { dateStyle: 'long', timeStyle: 'short' })
      const title = execReportTitle.trim() || t('requests.reportDefaults.title')
      const basisText =
        statsBasis === 'opened'
          ? t('requests.stats.basisOpenedLower')
          : statsBasis === 'closed'
            ? t('requests.stats.basisClosedLower')
            : t('requests.stats.basisLastChangeLower')
      const groupText = statsGroup === 'day' ? t('requests.stats.groupDays') : t('requests.stats.groupWeeks')
      const avgText =
        statsKpi.avgCloseHours != null ? t('requests.stats.pdfHours', { h: statsKpi.avgCloseHours }) : '—'
      const fmtBound = (iso: string) => {
        if (!iso.trim()) return ''
        const d = new Date(`${iso.trim()}T00:00:00`)
        return Number.isNaN(d.getTime()) ? iso : d.toLocaleDateString(loc, { day: 'numeric', month: 'long', year: 'numeric' })
      }
      const fromPretty = fmtBound(statsFrom)
      const toPretty = fmtBound(statsTo)
      const periodPretty =
        fromPretty || toPretty ? `${fromPretty || '…'} — ${toPretty || '…'}` : t('requests.stats.pdfAllPeriod')
      const narrative = [
        t('requests.stats.narrativeTotal', { total: statsKpi.total, done: statsKpi.done, pct: statsKpi.completionRate }),
        t('requests.stats.narrativeCancelled', { count: statsKpi.cancelled }),
        t('requests.stats.narrativeOverdue', { count: statsKpi.overdue, pct: statsKpi.overdueRate }),
        t('requests.stats.narrativeSla', { avg: avgText, sla: statsKpi.slaHitRate }),
      ]
      const palette = ['#1e3a5f', '#2563eb', '#0f766e', '#c2410c', '#7c3aed', '#be123c', '#475569', '#0891b2']
      const polar = (cx: number, cy: number, r: number, deg: number) => {
        const rad = ((deg - 90) * Math.PI) / 180
        return { x: cx + r * Math.cos(rad), y: cy + r * Math.sin(rad) }
      }
      const slicePath = (start: number, end: number) => {
        const large = end - start > 180 ? 1 : 0
        const p1 = polar(80, 80, 74, start)
        const p2 = polar(80, 80, 74, end)
        const p3 = polar(80, 80, 46, end)
        const p4 = polar(80, 80, 46, start)
        return `M ${p1.x.toFixed(2)} ${p1.y.toFixed(2)} A 74 74 0 ${large} 1 ${p2.x.toFixed(2)} ${p2.y.toFixed(2)} L ${p3.x.toFixed(2)} ${p3.y.toFixed(2)} A 46 46 0 ${large} 0 ${p4.x.toFixed(2)} ${p4.y.toFixed(2)} Z`
      }
      const nonempty = (items: { name: string; count: number }[]) => items.filter((i) => i.count > 0)
      const donutBlock = (heading: string, items: { name: string; count: number }[]) => {
        const rows = nonempty(items)
        if (!rows.length) return ''
        const total = rows.reduce((s, i) => s + i.count, 0)
        const gap = rows.length <= 1 ? 0 : 1.2
        const usable = 360 - rows.length * gap
        let cursor = 0
        const paths = rows
          .map((item, i) => {
            const span = rows.length === 1 ? 360 : Math.max(0.8, (item.count / total) * usable)
            const start = cursor
            const end = cursor + span
            cursor = end + gap
            const color = palette[i % palette.length]
            if (rows.length === 1) {
              return `<circle cx="80" cy="80" r="60" fill="none" stroke="${color}" stroke-width="28"/>`
            }
            return `<path d="${slicePath(start, end)}" fill="${color}"/>`
          })
          .join('')
        const legend = rows
          .map((item, i) => {
            const pct = Math.round((item.count / total) * 100)
            return `<div class="leg"><span class="dot" style="background:${palette[i % palette.length]}"></span><span class="nm">${escapeHtml(item.name)}</span><span class="nmr">${item.count} · ${pct}%</span></div>`
          })
          .join('')
        const center = `<circle cx="80" cy="80" r="40" fill="#ffffff"/>
          <text x="80" y="76" text-anchor="middle" font-family="Onest, Segoe UI, Arial, sans-serif" font-size="22" font-weight="700" fill="#0f172a">${total}</text>
          <text x="80" y="96" text-anchor="middle" font-family="Onest, Segoe UI, Arial, sans-serif" font-size="9" fill="#64748b">${escapeHtml(t('requests.charts.total'))}</text>`
        return `<article class="chart-card">
          <h2>${escapeHtml(heading)}</h2>
          <div class="donut-row">
            <svg viewBox="0 0 160 160" width="148" height="148">${paths}${center}</svg>
            <div class="legend">${legend}</div>
          </div>
        </article>`
      }
      const barsBlock = (heading: string, items: { name: string; count: number }[], totalForPct: number) => {
        const rows = nonempty(items)
        if (!rows.length) return ''
        const tot = totalForPct > 0 ? totalForPct : rows.reduce((s, i) => s + i.count, 0)
        const rowsHtml = rows
          .map((item, i) => {
            const pct = tot > 0 ? Math.round((item.count / tot) * 100) : 0
            return `<div class="row"><div class="row-top"><span>${escapeHtml(item.name)}</span><span>${item.count} · ${pct}%</span></div><div class="bar"><i style="width:${Math.max(3, pct)}%;background:${palette[i % palette.length]}"></i></div></div>`
          })
          .join('')
        return `<article class="chart-card"><h2>${escapeHtml(heading)}</h2>${rowsHtml}</article>`
      }
      const statusDonut = execIncludeDistributions ? donutBlock(t('requests.stats.byStatuses'), statusTop) : ''
      const priorityDonut = execIncludeDistributions ? donutBlock(t('requests.stats.byPriorities'), priorityTop) : ''
      const categoryDonut = execIncludeDistributions ? donutBlock(t('requests.stats.byCategoryTop'), categoryTop) : ''
      const requesterDonut = execIncludeDistributions ? donutBlock(t('requests.stats.byRequesterTop'), requesterTop) : ''
      const assigneeBars = execIncludeAssigneeLoad
        ? barsBlock(
            t('requests.stats.assigneeLoadTop'),
            assigneeTop,
            Math.max(1, assigneeTop.reduce((a, b) => a + b.count, 0)),
          )
        : ''
      const assigneeRows = execIncludeAssigneeLoad ? statsAssigneeDetail.slice(0, 20) : []
      const assigneeTotal = statsAssigneeDetail.reduce((s, r) => s + r.count, 0)
      const assigneeTable =
        assigneeRows.length > 0
          ? `<section class="sec" style="margin-top:12px">
        <h2>${escapeHtml(t('requests.stats.assigneeBoard'))}</h2>
        <div class="panel"><table class="tbl">
          <thead><tr>
            <th>${escapeHtml(t('requests.stats.assigneeName'))}</th>
            <th class="num">${escapeHtml(t('requests.stats.assigneeTickets'))}</th>
            <th class="num">${escapeHtml(t('requests.stats.assigneeShare'))}</th>
            <th class="num">${escapeHtml(t('requests.stats.assigneeDone'))}</th>
            <th class="num">${escapeHtml(t('requests.stats.assigneeActive'))}</th>
            <th class="num">${escapeHtml(t('requests.stats.assigneeAvg'))}</th>
          </tr></thead>
          <tbody>${assigneeRows
            .map((r) => {
              const pct = assigneeTotal > 0 ? Math.round((r.count / assigneeTotal) * 100) : 0
              const avg = r.avgHours != null ? t('requests.stats.pdfHours', { h: r.avgHours }) : '—'
              return `<tr><td>${escapeHtml(r.name)}</td><td class="num">${r.count}</td><td class="num">${pct}%</td><td class="num">${r.done}</td><td class="num">${r.active}</td><td class="num">${escapeHtml(avg)}</td></tr>`
            })
            .join('')}</tbody>
        </table></div>
      </section>`
          : ''
      const chartHtml =
        execIncludeChart && chartImage
          ? `<div class="chart"><img src="${chartImage}" alt=""/></div>`
          : `<p class="muted">${escapeHtml(t('requests.stats.pdfChartMissing'))}</p>`
      const narrativeHtml =
        execIncludeNarrative && statsKpi.total > 0
          ? `<div class="narrative"><p>${narrative.map((n) => escapeHtml(n)).join(' ')}</p></div>`
          : ''
      const audienceLine = execReportAudience.trim() ? escapeHtml(execReportAudience.trim()) : ''
      const authorLine = execReportAuthor.trim()
        ? `${escapeHtml(t('requests.stats.pdfPrepared'))}: ${escapeHtml(execReportAuthor.trim())}`
        : ''
      const openN = statsRows.filter((r) => r.status === 'open').length
      const progN = statsRows.filter((r) => r.status === 'in_progress').length
      const highN = statsRows.filter((r) => r.priority === 'high').length
      const highRate = statsKpi.total > 0 ? Math.round((highN / statsKpi.total) * 100) : 0
      const fromMs = statsFrom.trim() ? Date.parse(`${statsFrom.trim()}T00:00:00`) : NaN
      const toMs = statsTo.trim() ? Date.parse(`${statsTo.trim()}T00:00:00`) : Date.now()
      const daySpan = Number.isFinite(fromMs)
        ? Math.max(1, Math.round((toMs - fromMs) / 86_400_000) + 1)
        : Math.max(1, statsSeries.items.length || 1)
      const perDay = (statsKpi.total / daySpan).toFixed(1)
      const topAsg = assigneeTop.find((i) => i.count > 0)
      const asgShare = topAsg && assigneeTotal > 0 ? Math.round((topAsg.count / assigneeTotal) * 100) : 0
      const trendRows = statsSeries.items.slice(-12)
      const trendTable = trendRows.length
        ? `<div class="panel"><table class="tbl compact">
        <thead><tr><th>${escapeHtml(t('requests.stats.pdfColPeriod'))}</th><th class="num">${escapeHtml(t('requests.stats.pdfColCount'))}</th></tr></thead>
        <tbody>${trendRows
          .map((row) => `<tr><td>${escapeHtml(row.key)}</td><td class="num">${row.total}</td></tr>`)
          .join('')}</tbody>
      </table></div>`
        : ''
      const mixSecond = [categoryDonut, requesterDonut].filter(Boolean).join('')
      const peopleBlock = `${assigneeBars ? `<section class="sec">${assigneeBars}</section>` : ''}${assigneeTable}`

      const brandType = brandReportTypographyCss()
      const html = `<!doctype html>
<html lang="${locale === 'en' ? 'en' : 'ru'}">
  <head>
    <meta charset="utf-8" />
    <title>${escapeHtml(title)}</title>
    <style>
      @page { size: A4 portrait; margin: 12mm 12mm 14mm; }
      * { box-sizing: border-box; }
      ${brandType}
      body {
        margin: 0;
        color: #0f172a;
        background: #fff;
        -webkit-print-color-adjust: exact;
        print-color-adjust: exact;
      }
      .sheet { min-height: 262mm; page-break-after: always; break-after: page; }
      .sheet:last-child { page-break-after: auto; break-after: auto; }
      .cover {
        position: relative;
        overflow: hidden;
        border-radius: 18px;
        padding: 22px 24px 20px;
        color: #f8fafc;
        background:
          radial-gradient(120% 90% at 100% 0%, rgba(96,165,250,0.28), transparent 48%),
          linear-gradient(145deg, #0b1220 0%, #13233f 55%, #0f172a 100%);
      }
      .cover::after {
        content: "";
        position: absolute;
        right: -18px; bottom: -28px;
        width: 150px; height: 150px;
        border-radius: 999px;
        border: 18px solid rgba(148,163,184,0.12);
      }
      .cover-top { display: flex; justify-content: space-between; align-items: center; gap: 16px; }
      .brand-mark {
        display: inline-flex; align-items: center; gap: 8px;
        font-size: 11px; letter-spacing: 0.34em; font-weight: 700;
      }
      .brand-dot { width: 8px; height: 8px; border-radius: 999px; background: #60a5fa; box-shadow: 0 0 0 4px rgba(96,165,250,0.18); }
      .cover-date { font-size: 10.5px; color: #94a3b8; }
      .cover h1 {
        margin: 14px 0 0; max-width: 92%;
        font-size: 26px; font-weight: 700; letter-spacing: -0.035em; line-height: 1.12; color: #fff;
      }
      .kind { margin: 8px 0 0; font-size: 11px; color: #93c5fd; letter-spacing: 0.08em; text-transform: uppercase; }
      .dates { margin: 12px 0 0; font-size: 15px; font-weight: 650; letter-spacing: -0.02em; }
      .meta { margin: 8px 0 0; font-size: 11px; color: #cbd5e1; line-height: 1.55; }
      .kpis { display: grid; grid-template-columns: repeat(4, 1fr); gap: 10px; margin-top: 16px; }
      .kpi {
        border: 1px solid #e2e8f0;
        border-radius: 14px;
        padding: 12px 12px 11px;
        background: linear-gradient(180deg, #ffffff 0%, #f8fafc 100%);
        box-shadow: 0 1px 0 rgba(15,23,42,0.03);
      }
      .kpi.accent { border-color: #bfdbfe; background: linear-gradient(180deg, #eff6ff 0%, #ffffff 72%); }
      .kpi.warn { border-color: #fed7aa; background: linear-gradient(180deg, #fff7ed 0%, #ffffff 72%); }
      .kpi .value { font-size: 22px; font-weight: 720; letter-spacing: -0.045em; line-height: 1; color: #0f172a; }
      .kpi .label { margin-top: 6px; font-size: 10.5px; color: #64748b; font-weight: 600; }
      .kpi .sub { margin-top: 3px; font-size: 9.5px; color: #94a3b8; }
      .page-title {
        margin: 0 0 12px; padding-bottom: 6px;
        font-size: 11px; font-weight: 750; letter-spacing: 0.12em; text-transform: uppercase; color: #1e3a5f;
        border-bottom: 1px solid #e2e8f0;
      }
      .sec h2, .chart-card h2 {
        margin: 0 0 10px;
        font-size: 11px; font-weight: 750; letter-spacing: 0.08em; text-transform: uppercase; color: #1e3a5f;
      }
      .narrative {
        margin: 14px 0 0; padding: 12px 14px;
        border-radius: 14px; border: 1px solid #e2e8f0; background: #f8fafc;
        font-size: 12.5px; line-height: 1.55; color: #334155;
      }
      .narrative p { margin: 0; }
      .pair { display: grid; grid-template-columns: 1.25fr 0.75fr; gap: 14px; align-items: start; margin-top: 4px; }
      .chart img {
        width: 100%; max-height: 88mm; object-fit: contain; display: block;
        border: 1px solid #e2e8f0; border-radius: 14px; background: #fff; padding: 6px;
      }
      .grid2 { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; margin-top: 14px; }
      .chart-card {
        border: 1px solid #e2e8f0; border-radius: 14px; padding: 12px;
        background: #fff; page-break-inside: avoid;
        box-shadow: 0 1px 0 rgba(15,23,42,0.03);
      }
      .donut-row { display: flex; align-items: center; gap: 12px; }
      .legend { flex: 1; min-width: 0; }
      .leg { display: flex; align-items: center; gap: 7px; font-size: 10.5px; margin: 0 0 5px; }
      .dot { width: 8px; height: 8px; border-radius: 999px; flex-shrink: 0; }
      .nm { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
      .nmr { color: #64748b; white-space: nowrap; font-variant-numeric: tabular-nums; }
      .row { margin: 0 0 7px; }
      .row-top { display: flex; justify-content: space-between; gap: 12px; font-size: 11px; }
      .row-top span:last-child { color: #64748b; white-space: nowrap; font-variant-numeric: tabular-nums; }
      .bar { margin-top: 4px; height: 6px; background: #f1f5f9; border-radius: 99px; overflow: hidden; }
      .bar i { display: block; height: 100%; border-radius: 99px; }
      .panel {
        margin-top: 14px; border: 1px solid #e2e8f0; border-radius: 14px; overflow: hidden;
        background: #fff;
      }
      .tbl { width: 100%; border-collapse: collapse; font-size: 11px; table-layout: fixed; }
      .tbl.compact { font-size: 10.5px; }
      .tbl th {
        text-align: left; font-size: 9.5px; letter-spacing: 0.06em; text-transform: uppercase;
        color: #64748b; background: #f8fafc; border-bottom: 1px solid #e2e8f0; padding: 8px 10px;
      }
      .tbl td { border-bottom: 1px solid #eef2f7; padding: 8px 10px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
      .tbl tr:last-child td { border-bottom: 0; }
      .tbl .num { text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }
      .muted { color: #64748b; font-size: 12px; }
      .foot {
        margin-top: 18px; padding-top: 10px; border-top: 1px solid #e2e8f0;
        display: flex; justify-content: space-between; gap: 12px;
        font-size: 9.5px; color: #94a3b8; letter-spacing: 0.18em; text-transform: uppercase;
      }
    </style>
  </head>
  <body>
    <section class="sheet">
      <header class="cover">
        <div class="cover-top">
          <div class="brand-mark"><span class="brand-dot"></span>CORAX</div>
          <div class="cover-date">${escapeHtml(nowText)}</div>
        </div>
        <h1>${escapeHtml(title)}</h1>
        <p class="kind">${escapeHtml(t('requests.stats.pdfKind'))}</p>
        <div class="dates">${escapeHtml(periodPretty)}</div>
        <div class="meta">
          ${escapeHtml(t('requests.stats.basis'))}: ${escapeHtml(basisText)}
          · ${escapeHtml(t('requests.stats.grouping'))}: ${escapeHtml(groupText)}
          ${audienceLine ? `<br/>${audienceLine}` : ''}
          ${authorLine ? `<br/>${authorLine}` : ''}
        </div>
      </header>
      <div class="kpis">
        <div class="kpi accent"><div class="value">${statsKpi.total}</div><div class="label">${escapeHtml(t('requests.stats.inPeriod'))}</div></div>
        <div class="kpi"><div class="value">${statsKpi.done}</div><div class="label">${escapeHtml(t('requests.stats.done'))}</div><div class="sub">${escapeHtml(t('requests.stats.pdfOfAll', { pct: statsKpi.completionRate }))}</div></div>
        <div class="kpi"><div class="value">${statsKpi.cancelled}</div><div class="label">${escapeHtml(t('requests.stats.cancelled'))}</div></div>
        <div class="kpi"><div class="value">${statsKpi.active}</div><div class="label">${escapeHtml(t('requests.stats.active'))}</div></div>
        <div class="kpi warn"><div class="value">${statsKpi.overdue}</div><div class="label">${escapeHtml(t('requests.stats.overdue'))}</div><div class="sub">${escapeHtml(t('requests.stats.pdfOfAll', { pct: statsKpi.overdueRate }))}</div></div>
        <div class="kpi"><div class="value">${escapeHtml(avgText)}</div><div class="label">${escapeHtml(t('requests.stats.avgClose'))}</div></div>
        <div class="kpi"><div class="value">${statsKpi.slaHitRate}%</div><div class="label">${escapeHtml(t('requests.stats.slaHit'))}</div></div>
        <div class="kpi"><div class="value">${escapeHtml(perDay)}</div><div class="label">${escapeHtml(t('requests.stats.pdfTicketsPerDay'))}</div></div>
      </div>
      ${narrativeHtml}
      <div class="panel" style="margin-top:16px">
        <table class="tbl">
          <thead><tr><th>${escapeHtml(t('requests.stats.pdfBusinessLead'))}</th><th class="num">${escapeHtml(t('requests.stats.pdfColCount'))}</th></tr></thead>
          <tbody>
            <tr><td>${escapeHtml(t('requests.stats.pdfDaysInPeriod'))}</td><td class="num">${daySpan}</td></tr>
            <tr><td>${escapeHtml(t('requests.stats.pdfOpenCount'))}</td><td class="num">${openN}</td></tr>
            <tr><td>${escapeHtml(t('requests.stats.pdfInProgressCount'))}</td><td class="num">${progN}</td></tr>
            <tr><td>${escapeHtml(t('requests.stats.pdfHighPriority'))}</td><td class="num">${highN} · ${highRate}%</td></tr>
            <tr><td>${escapeHtml(t('requests.stats.pdfConcentration'))}</td><td class="num">${asgShare}%</td></tr>
          </tbody>
        </table>
      </div>
    </section>
    <section class="sheet">
      <h2 class="page-title">${escapeHtml(t('requests.stats.pdfPageDynamics'))}</h2>
      <div class="pair">
        <div>${chartHtml}</div>
        <div>
          <h2 class="page-title">${escapeHtml(t('requests.stats.pdfTrend'))}</h2>
          ${trendTable || `<p class="muted">${escapeHtml(t('requests.stats.noDataForPeriod'))}</p>`}
        </div>
      </div>
      ${statusDonut || priorityDonut ? `<div class="grid2">${statusDonut}${priorityDonut}</div>` : ''}
    </section>
    <section class="sheet">
      <h2 class="page-title">${escapeHtml(t('requests.stats.pdfPageMix'))}</h2>
      ${mixSecond ? `<section class="grid2">${mixSecond}</section>` : ''}
      <h2 class="page-title" style="margin-top:18px">${escapeHtml(t('requests.stats.pdfPagePeople'))}</h2>
      ${peopleBlock}
      <div class="foot"><span>Corax</span><span>${escapeHtml(nowText)}</span></div>
    </section>
  </body>
</html>`

      const w = window.open('about:blank', '_blank', 'width=1100,height=900')
      if (!w) {
        toast.error(t('requests.errors.popupBlocked'))
        return
      }
      try {
        w.document.open()
        w.document.write(html)
        w.document.close()
        w.focus()
        window.setTimeout(() => {
          w.print()
        }, 280)
      } catch {
        const blob = new Blob([html], { type: 'text/html;charset=utf-8' })
        const url = URL.createObjectURL(blob)
        const wb = window.open(url, '_blank')
        if (!wb) {
          toast.error(t('requests.errors.reportWindow'))
          URL.revokeObjectURL(url)
          return
        }
        window.setTimeout(() => {
          wb.focus()
          wb.print()
          URL.revokeObjectURL(url)
        }, 450)
      }
    } catch (e) {
      toast.error(e instanceof Error ? e.message : t('requests.errors.execPdf'))
    }
  }

  async function removeEditingRequest() {
    if (editingRequestId == null || editDeleting) return
    setEditDeleting(true)
    try {
      await api.deleteServiceRequest(editingRequestId)
      const id = editingRequestId
      if (datesEdit?.id === id) setDatesEdit(null)
      setTitle('')
      setDescription('')
      resetCreateFormAfterSubmit()
      toast.ok(t('requests.messages.deleted'))
      await load()
    } catch (e) {
      toast.error(e instanceof Error ? e.message : t('requests.errors.delete'))
    } finally {
      setEditDeleting(false)
    }
  }

  function applyTemplateToForm(template: ServiceRequestTemplateRow) {
    setTitle(template.title)
    setDescription(template.description ?? '')
    setShowDescription(Boolean(template.description))
    const status = isRequestStatus(template.status) ? template.status : 'open'
    setCreateStatus(status)
    setPriority(isRequestPriority(template.priority) ? template.priority : 'normal')
    setAssigneeIds(Array.isArray(template.assignee_ids) ? template.assignee_ids : [])
    setComputerId(template.computer_id ? String(template.computer_id) : '')
    setRequesterName((template.requester_name ?? '').trim())
    setCategory((template.category ?? '').trim())
    setOpenedAtLocal(
      template.opened_at ? toDatetimeLocalValue(template.opened_at) : defaultOpenedLocal(),
    )
    const plannedRaw = template.planned_close_at
      ? toDatetimeLocalValue(template.planned_close_at)
      : ''
    const closed = template.closed_at ? toDatetimeLocalValue(template.closed_at) : ''
    if (status === 'open') {
      setPlannedCloseLocal('')
      setUsePlannedClose(false)
      setClosedAtLocal('')
      setClosedSameAsPlanned(true)
    } else if (status === 'in_progress') {
      setPlannedCloseLocal(plannedRaw)
      setUsePlannedClose(Boolean(plannedRaw.trim()))
      setClosedAtLocal('')
      setClosedSameAsPlanned(true)
    } else {
      const planned = plannedRaw || defaultPlannedCloseLocal()
      const closeVal = closed || planned
      setPlannedCloseLocal(planned)
      setUsePlannedClose(true)
      setClosedAtLocal(closeVal)
      setClosedSameAsPlanned(!closed || !planned || closed === planned)
    }
    setEditingRequestId(null)
    setTicketFormOpen(true)
    toast.info(t('requests.messages.templateApplied', { title: template.title }))
  }

  function resetTemplateForm() {
    setTplEditingId(null)
    setTplTitle('')
    setTplDescription('')
    setTplRequesterName('')
    setTplCategory('')
    setTplAssigneeIds([])
    setTplComputerId('')
    setTplStatus('open')
    setTplPriority('normal')
    setTplOpenedAtLocal(defaultOpenedLocal())
    setTplPlannedCloseLocal(defaultPlannedCloseLocal())
    setTplClosedAtLocal('')
    setTplClosedSameAsPlanned(true)
  }

  function beginEditTemplate(t: ServiceRequestTemplateRow) {
    setTplEditingId(t.id)
    setTplTitle(t.title)
    setTplDescription(t.description ?? '')
    setTplStatus(isRequestStatus(t.status) ? t.status : 'open')
    setTplPriority(isRequestPriority(t.priority) ? t.priority : 'normal')
    setTplRequesterName((t.requester_name ?? '').trim())
    setTplCategory((t.category ?? '').trim())
    setTplAssigneeIds(Array.isArray(t.assignee_ids) ? [...t.assignee_ids] : [])
    setTplComputerId(t.computer_id ? String(t.computer_id) : '')
    setTplOpenedAtLocal(t.opened_at ? toDatetimeLocalValue(t.opened_at) : defaultOpenedLocal())
    const planned = t.planned_close_at ? toDatetimeLocalValue(t.planned_close_at) : defaultPlannedCloseLocal()
    const closed = t.closed_at ? toDatetimeLocalValue(t.closed_at) : ''
    setTplPlannedCloseLocal(planned)
    setTplClosedAtLocal(closed)
    setTplClosedSameAsPlanned(Boolean(closed && planned && closed === planned))
    window.scrollTo({ top: 0, behavior: 'smooth' })
  }

  async function saveTemplateFromForm() {
    if (!tplTitle.trim()) return
    setTplBusy(true)
    try {
      const tplClosedLocalValue = tplClosedSameAsPlanned ? tplPlannedCloseLocal : tplClosedAtLocal
      const body = {
        title: tplTitle.trim(),
        description: tplDescription.trim() || null,
        status: tplStatus,
        priority: tplPriority,
        requester_name: tplRequesterName.trim() || null,
        category: tplCategory.trim() || null,
        computer_id: tplComputerId ? Number(tplComputerId) : null,
        assignee_ids: tplAssigneeIds,
        opened_at: fromDatetimeLocalValue(tplOpenedAtLocal),
        planned_close_at: fromDatetimeLocalValue(tplPlannedCloseLocal),
        closed_at: tplClosedLocalValue.trim() ? fromDatetimeLocalValue(tplClosedLocalValue) : null,
      }
      if (tplEditingId != null) {
        await api.updateServiceRequestTemplate(tplEditingId, body)
        toast.ok(t('requests.messages.templateUpdated'))
      } else {
        await api.createServiceRequestTemplate(body)
        toast.ok(t('requests.messages.templateSaved'))
      }
      resetTemplateForm()
      await loadTemplates()
    } catch (e) {
      toast.error(e instanceof Error ? e.message : t('requests.errors.generic'))
    } finally {
      setTplBusy(false)
    }
  }

  async function deleteTemplate(id: number, title: string) {
    const ok = await ask({
      title: t('common.delete'),
      body: t('requests.templates.deleteConfirm', { title }),
      confirmLabel: t('common.delete'),
      tone: 'danger',
    })
    if (!ok) return
    setTplBusy(true)
    try {
      await api.deleteServiceRequestTemplate(id)
      if (tplEditingId === id) resetTemplateForm()
      toast.ok(t('requests.templates.deleted'))
      await loadTemplates()
    } catch (e) {
      toast.error(e instanceof Error ? e.message : t('requests.errors.generic'))
    } finally {
      setTplBusy(false)
    }
  }

  const isCloseableStatus = (status: string) => status === 'open' || status === 'in_progress'

  function openCloseDialog(row: ServiceRequestRow) {
    if (!canManageRequests || !isCloseableStatus(row.status)) return
    setCloseDialog({ row, saving: false })
  }

  async function confirmCloseDialog() {
    if (!closeDialog || closeDialog.saving) return
    setCloseDialog({ ...closeDialog, saving: true })
    try {
      const updated = await api.updateServiceRequest(closeDialog.row.id, {
        status: 'done',
        closed_at: new Date().toISOString(),
      })
      setRows((prev) => prev.map((r) => (r.id === updated.id ? updated : r)))
      if (editingRequestId === updated.id) {
        setTitle('')
        setDescription('')
        resetCreateFormAfterSubmit()
      }
      setCloseDialog(null)
      toast.ok(t('requests.close.done'))
      setTicketCounts((prev) => (prev ? { ...prev, active: Math.max(0, prev.active - 1) } : prev))
      window.dispatchEvent(new Event('corax:assignee-notifications'))
    } catch (e) {
      setCloseDialog((prev) => (prev ? { ...prev, saving: false } : prev))
      toast.error(e instanceof Error ? e.message : t('requests.errors.generic'))
    }
  }

  // startDatesEdit/saveDatesEdit removed (will re-introduce in modal if required)

  return (
    <>
    <Outlet />
    <div>
      <div>
        <section className="min-w-0">
          {ticketFormOpen
            ? createPortal(
            <div
              className="app-modal-layer fixed inset-0 z-[180] flex items-end justify-center bg-black/45 p-0 backdrop-blur-[2px] sm:items-center sm:p-4"
              role="dialog"
              aria-modal="true"
              aria-labelledby="ticket-form-title"
              onMouseDown={(e) => {
                if (e.target === e.currentTarget) cancelEditing()
              }}
            >
            <div
              className="app-modal-panel flex max-h-[100dvh] w-full max-w-[1400px] flex-col overflow-hidden rounded-none sm:max-h-[min(96dvh,calc(100vh-1.5rem))] sm:rounded-[var(--radius-2xl)]"
              onMouseDown={(e) => e.stopPropagation()}
            >
              <header className="flex shrink-0 items-start justify-between gap-3 border-b border-[var(--color-border)] px-4 py-3 sm:px-5 sm:py-4">
                <div className="min-w-0">
                  <h2 id="ticket-form-title" className="truncate text-base font-semibold tracking-tight text-[var(--color-fg)] sm:text-lg">
                    {editingRequestId != null
                      ? t('requests.create.editTitle', { id: editingRequestId })
                      : t('requests.create.newTitle')}
                  </h2>
                  <p className="mt-0.5 text-xs text-[var(--color-fg-muted)] sm:text-sm">
                    {editingRequestId != null
                      ? t('requests.create.editSubtitle')
                      : t('requests.create.newSubtitle')}
                  </p>
                  {ticketCounts ? (
                    <div className="mt-2 flex flex-wrap gap-1.5 text-xs">
                      <span className="rounded-full bg-[var(--color-bg-muted)] px-2.5 py-1">
                        {t('requests.create.total')}: <strong>{ticketCounts.all}</strong>
                      </span>
                      <span className="rounded-full bg-sky-500/10 px-2.5 py-1 text-sky-900 dark:text-sky-200">
                        {t('requests.create.active')}: <strong>{ticketCounts.active}</strong>
                      </span>
                    </div>
                  ) : null}
                </div>
                <button
                  type="button"
                  disabled={saving || editDeleting}
                  onClick={cancelEditing}
                  title={t('requests.create.cancelHint')}
                  aria-label={t('common.close')}
                  className="app-modal-panel__close"
                >
                  <IconClose className="h-5 w-5" />
                </button>
              </header>
              <form onSubmit={onSubmitRequest} className="flex min-h-0 flex-1 flex-col">
                <div className="flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto overscroll-contain p-3 sm:p-5">

                {draftMatchesTicket(agentDraft, editingRequestId) && agentDraft ? (
                  <div className="rounded-xl border border-[var(--color-border)] bg-[var(--color-bg-muted)] px-4 py-3 text-sm">
                    <p className="font-medium">{t('requests.create.agentDraft')}</p>
                    {agentDraft.passed && agentDraft.draft_hash ? (
                      <p className="mt-1 text-[var(--color-fg-muted)]">
                        {t('requests.create.agentDraftHash')}: {agentDraft.draft_hash}
                      </p>
                    ) : null}
                    <p className="mt-1">{agentDraft.summary}</p>
                    {agentDraft.passed ? (
                      <div className="mt-2 flex flex-wrap items-center gap-2">
                        <button
                          type="button"
                          className="rounded-lg border border-[var(--color-border)] px-3 py-2 text-sm font-medium hover:bg-[var(--color-bg-muted)]"
                          onClick={() => {
                            const lines = [
                              agentDraft.summary || '',
                              ...(agentDraft.steps || []).map((step) => step.text || ''),
                            ].filter(Boolean)
                            const block = lines.join('\n')
                            if (!block) return
                            setDescription((prev) => (prev.includes(block) ? prev : prev ? `${prev}\n\n${block}` : block))
                          }}
                        >
                          {t('requests.create.agentDraftInsert')}
                        </button>
                        <span className="text-[var(--color-fg-muted)]">{t('requests.create.agentDraftIdle')}</span>
                      </div>
                    ) : (
                      <p className="mt-1 text-[var(--color-fg-muted)]">{t('requests.create.agentDraftGap')}</p>
                    )}
                  </div>
                ) : null}

                <div className="grid gap-4 lg:grid-cols-12">
                  <div className="flex flex-col gap-4 rounded-xl border border-[var(--color-border)] bg-[var(--color-surface)] p-4 shadow-sm lg:col-span-8 sm:p-5">
                    {editingRequestId == null ? (
                      <div className="flex flex-wrap items-end gap-2">
                        <label className="min-w-[12rem] flex-1">
                          <span className={CREATE_FORM_LABEL_CLS}>{t('requests.create.template')}</span>
                          <select
                            value={createTemplateSelect}
                            disabled={tplLoading && tplRows.length === 0}
                            onChange={(e) => {
                              const v = e.target.value
                              setCreateTemplateSelect(v)
                              if (!v) return
                              const tpl = tplRows.find((r) => String(r.id) === v)
                              if (tpl) applyTemplateToForm(tpl)
                              setCreateTemplateSelect('')
                            }}
                            className={CREATE_FORM_INPUT_CLS}
                          >
                            <option value="">{t('requests.create.chooseTemplate')}</option>
                            {tplRows.map((tpl) => (
                              <option key={tpl.id} value={String(tpl.id)}>
                                {tpl.title}
                              </option>
                            ))}
                          </select>
                        </label>
                        <button
                          type="button"
                          onClick={() => {
                            cancelEditing()
                            navigate('/requests/templates')
                          }}
                          className="rounded-lg border border-[var(--color-border)] px-3 py-2 text-sm font-medium text-[var(--color-fg-muted)] hover:bg-[var(--color-bg-muted)] hover:text-[var(--color-fg)]"
                        >
                          {tplLoading && tplRows.length === 0
                            ? t('requests.create.loadingTemplates')
                            : tplRows.length === 0
                              ? t('requests.create.noTemplates')
                              : t('requests.create.manageTemplates')}
                        </button>
                      </div>
                    ) : null}

                    <label className="block">
                      <span className={CREATE_FORM_LABEL_CLS}>{t('requests.create.title')}</span>
                      {recentTitles.length > 0 ? (
                        <div className="mb-2 flex flex-wrap items-center gap-1.5">
                          {recentTitles.map((rt) => (
                            <span
                              key={rt}
                              className="inline-flex max-w-full items-center gap-0.5 rounded-full bg-[var(--color-bg-muted)] pl-2.5"
                            >
                              <button
                                type="button"
                                className="max-w-[min(14rem,70vw)] truncate py-1 text-left text-xs font-medium"
                                onClick={() => setTitle(rt)}
                                title={rt}
                              >
                                {rt}
                              </button>
                              <button
                                type="button"
                                className="mr-1 flex h-6 w-6 shrink-0 items-center justify-center rounded-full text-[var(--color-fg-subtle)] hover:bg-[var(--color-surface)]"
                                aria-label={t('requests.create.removeRecent', { title: rt })}
                                onClick={() => {
                                  removeRecentTitle(rt)
                                  setRecentTitles(readRecentTitles())
                                }}
                              >
                                ×
                              </button>
                            </span>
                          ))}
                          <button
                            type="button"
                            className="rounded-full px-2 py-1 text-xs font-medium text-[var(--color-fg-muted)] hover:bg-[var(--color-bg-muted)] hover:text-[var(--color-fg)]"
                            onClick={() => {
                              clearRecentTitles()
                              setRecentTitles([])
                            }}
                          >
                            {t('requests.create.clearRecent')}
                          </button>
                        </div>
                      ) : null}
                      <input
                        placeholder={t('requests.create.titlePlaceholder')}
                        value={title}
                        onChange={(e) => setTitle(e.target.value)}
                        onKeyDown={(e) => {
                          if (e.key === 'Tab' && !e.shiftKey && aiTitleSuggestion && aiTitleSuggestion !== title) {
                            e.preventDefault()
                            setTitle(aiTitleSuggestion)
                            setAiTitleSuggestion('')
                          }
                        }}
                        required
                        className={CREATE_FORM_INPUT_CLS}
                      />
                      {(() => {
                        const titleDiff =
                          Boolean(aiTitleSuggestion.trim()) && aiTitleSuggestion.trim() !== title.trim()
                        const catDiff =
                          Boolean(aiCategorySuggestion.trim()) &&
                          aiCategorySuggestion.trim() !== category.trim()
                        const refresh = () => {
                          if (editingRequestId == null) return
                          setAiSuggestBusy(true)
                          void api
                            .suggestServiceRequestAi(editingRequestId, { persist: false })
                            .then((out) => {
                              if (out.title_suggestion) setAiTitleSuggestion(out.title_suggestion)
                              if (out.category) setAiCategorySuggestion(out.category)
                              if (!out.ok && out.error_detail) toast.error(out.error_detail)
                            })
                            .catch((err) => {
                              toast.error(err instanceof Error ? err.message : String(err))
                            })
                            .finally(() => setAiSuggestBusy(false))
                        }
                        if (!aiSuggestBusy && !titleDiff && !catDiff) {
                          if (editingRequestId == null) return null
                          return (
                            <button
                              type="button"
                              disabled={aiSuggestBusy}
                              className="mt-1.5 text-xs font-medium text-[var(--color-primary)] hover:underline disabled:opacity-50"
                              onClick={refresh}
                            >
                              {t('requests.create.aiRefresh')}
                            </button>
                          )
                        }
                        return (
                          <div className="mt-2 grid gap-2 rounded-lg border border-dashed border-[var(--color-border)] bg-[var(--color-bg-muted)]/50 px-3 py-2 text-sm">
                            <div className="flex flex-wrap items-center justify-between gap-2">
                              <span className="text-[13px] font-semibold text-[var(--color-fg-subtle)]">
                                {aiSuggestBusy && !titleDiff && !catDiff
                                  ? t('requests.create.aiWorking')
                                  : t('requests.create.aiFormalize')}
                              </span>
                              {editingRequestId != null ? (
                                <button
                                  type="button"
                                  disabled={aiSuggestBusy}
                                  className="text-xs font-medium text-[var(--color-primary)] hover:underline disabled:opacity-50"
                                  onClick={refresh}
                                >
                                  {t('requests.create.aiRefresh')}
                                </button>
                              ) : null}
                            </div>
                            {titleDiff ? (
                              <div className="flex flex-wrap items-center gap-2">
                                <span className="min-w-0 flex-1 font-medium">{aiTitleSuggestion}</span>
                                <button
                                  type="button"
                                  className="rounded-md bg-[var(--color-primary)] px-2.5 py-1 text-xs font-semibold text-white"
                                  onClick={() => {
                                    setTitle(aiTitleSuggestion)
                                    setAiTitleSuggestion('')
                                  }}
                                >
                                  {t('requests.create.aiApplyTitle')}
                                </button>
                              </div>
                            ) : null}
                            {catDiff ? (
                              <div className="flex flex-wrap items-center gap-2">
                                <span className="min-w-0 flex-1 text-[var(--color-fg)]">
                                  {t('requests.create.aiSuggestedCategory')}:{' '}
                                  <span className="font-medium">{aiCategorySuggestion}</span>
                                </span>
                                <button
                                  type="button"
                                  className="rounded-md border border-[var(--color-border)] bg-[var(--color-surface)] px-2.5 py-1 text-xs font-semibold"
                                  onClick={() => {
                                    setCategory(aiCategorySuggestion)
                                    setAiCategorySuggestion('')
                                  }}
                                >
                                  {t('requests.create.aiApplyCategory')}
                                </button>
                              </div>
                            ) : null}
                            {titleDiff || catDiff ? (
                              <button
                                type="button"
                                className="self-start text-xs text-[var(--color-fg-subtle)] hover:underline"
                                onClick={() => {
                                  setAiTitleSuggestion('')
                                  setAiCategorySuggestion('')
                                }}
                              >
                                {t('requests.create.aiHide')}
                              </button>
                            ) : null}
                          </div>
                        )
                      })()}
                    </label>

                    {!showDescription ? (
                      <button
                        type="button"
                        className="self-start text-xs font-medium text-[var(--color-primary)] hover:underline"
                        onClick={() => setShowDescription(true)}
                      >
                        {t('requests.create.addDescription')}
                      </button>
                    ) : (
                      <label className="block">
                        <span className={CREATE_FORM_LABEL_CLS}>{t('requests.create.description')}</span>
                        <textarea
                          placeholder={t('requests.create.optional')}
                          value={description}
                          onChange={(e) => setDescription(e.target.value)}
                          rows={3}
                          className={`${CREATE_FORM_INPUT_CLS} resize-y`}
                        />
                      </label>
                    )}

                    <div className="grid gap-3 sm:grid-cols-2">
                      <DirectoryRequesterPicker
                        users={userDir}
                        value={requesterName}
                        onChange={setRequesterName}
                        label={t('requests.create.requester')}
                        placeholder={t('requests.create.pickFromList')}
                        hint={null}
                        labelClassName={CREATE_FORM_LABEL_CLS}
                        inputClassName={CREATE_FORM_INPUT_CLS}
                      />
                      <CategoryPicker value={category} onChange={setCategory} tree={categoryTree} label={t('requests.categoryPicker.label')} />
                    </div>

                    <div className="grid gap-3 sm:grid-cols-2 sm:items-start">
                      <div className="min-w-0">
                        {suggestedAssignees.length > 0 ? (
                          <div className="mb-2 flex flex-wrap items-center gap-1.5">
                            <span className="text-[11px] font-medium text-[var(--color-fg-muted)]">
                              {t('requests.assigneesPicker.recent')}
                            </span>
                            {suggestedAssignees.map((user) => {
                              const on = assigneeIds.includes(user.id)
                              return (
                                <button
                                  key={user.id}
                                  type="button"
                                  className={`max-w-[12rem] truncate rounded-full px-2.5 py-1 text-xs font-medium ${
                                    on
                                      ? 'bg-[var(--color-primary)] text-white'
                                      : 'bg-[var(--color-bg-muted)] text-[var(--color-fg)] hover:bg-[var(--color-surface-muted)]'
                                  }`}
                                  aria-pressed={on}
                                  onClick={() =>
                                    setAssigneeIds((ids) =>
                                      ids.includes(user.id) ? ids.filter((id) => id !== user.id) : [...ids, user.id],
                                    )
                                  }
                                >
                                  {userDirectoryLabel(user)}
                                </button>
                              )
                            })}
                          </div>
                        ) : null}
                        <DirectoryAssigneesPicker
                          users={userDir}
                          selectedIds={assigneeIds}
                          onChange={setAssigneeIds}
                          className="mb-0 min-w-0"
                          labelClassName={CREATE_FORM_LABEL_CLS}
                          inputClassName={CREATE_FORM_INPUT_CLS}
                          hint={null}
                          showSelectedChips={false}
                        />
                      </div>
                      <ComputerPicker
                        computers={pcList}
                        valueId={computerId}
                        onChange={setComputerId}
                        className="relative mb-0 min-w-0"
                        labelClassName={CREATE_FORM_LABEL_CLS}
                        inputClassName={CREATE_FORM_INPUT_CLS}
                      />
                    </div>

                    {createFormAssignees.length > 0 ? (
                      <div className="flex flex-wrap gap-1.5">
                        {createFormAssignees.map((u) => (
                          <span
                            key={u.id}
                            className="inline-flex max-w-full items-center gap-1 rounded-full bg-[var(--color-bg-muted)] px-2.5 py-1 text-xs font-medium"
                          >
                            <span className="truncate">{userDirectoryLabel(u)}</span>
                            <button
                              type="button"
                              className="shrink-0 text-[var(--color-fg-subtle)] hover:text-[var(--color-fg)]"
                              onClick={() => setAssigneeIds((ids) => ids.filter((id) => id !== u.id))}
                              aria-label={t('requests.assigneesPicker.remove', { name: userDirectoryLabel(u) })}
                            >
                              ×
                            </button>
                          </span>
                        ))}
                      </div>
                    ) : null}
                  </div>

                  <div className="flex flex-col gap-4 lg:sticky lg:top-0 lg:col-span-4 lg:self-start">
                    <div className="rounded-xl border border-[var(--color-border)] bg-[var(--color-surface)] p-4 shadow-sm sm:p-5">
                      <div className="grid gap-3 sm:grid-cols-2">
                        <label className="block">
                          <span className={CREATE_FORM_LABEL_CLS}>{t('requests.create.status')}</span>
                          <select
                            value={createStatus}
                            onChange={(e) => {
                              const next = e.target.value
                              if (!isRequestStatus(next)) return
                              setCreateStatus(next)
                              if (next === 'open') {
                                setPlannedCloseLocal('')
                                setUsePlannedClose(false)
                                setClosedAtLocal('')
                                setClosedSameAsPlanned(true)
                              } else if (next === 'in_progress') {
                                setClosedAtLocal('')
                                setClosedSameAsPlanned(true)
                                // Keep an existing planned date if editing; otherwise leave optional.
                                setUsePlannedClose(Boolean(plannedCloseLocal.trim()))
                              } else if (next === 'done' || next === 'cancelled') {
                                const closeVal =
                                  plannedCloseLocal.trim() || closedAtLocal.trim() || defaultOpenedLocal()
                                setClosedSameAsPlanned(true)
                                setUsePlannedClose(true)
                                setPlannedCloseLocal(closeVal)
                                setClosedAtLocal(closeVal)
                              }
                            }}
                            className={CREATE_FORM_INPUT_CLS}
                          >
                            {REQUEST_STATUSES.map((status) => (
                              <option key={status} value={status}>
                                {requestStatusLabel(status)}
                              </option>
                            ))}
                          </select>
                        </label>
                        <label className="block">
                          <span className={CREATE_FORM_LABEL_CLS}>{t('requests.create.priority')}</span>
                          <select
                            value={priority}
                            onChange={(e) => {
                              const next = e.target.value
                              if (isRequestPriority(next)) setPriority(next)
                            }}
                            className={CREATE_FORM_INPUT_CLS}
                          >
                            {REQUEST_PRIORITIES.map((p) => (
                              <option key={p} value={p}>
                                {requestPriorityLabel(p)}
                              </option>
                            ))}
                          </select>
                        </label>
                        <label className="block sm:col-span-2">
                          <span className={CREATE_FORM_LABEL_CLS}>{t('requests.create.openedAt')}</span>
                          <input
                            type="datetime-local"
                            value={openedAtLocal}
                            onChange={(e) => setOpenedAtLocal(e.target.value)}
                            required
                            className={CREATE_FORM_INPUT_CLS}
                          />
                        </label>
                        {createStatus === 'in_progress' ? (
                          <label className="flex cursor-pointer items-center gap-2 rounded-lg border border-[var(--color-border)] bg-[var(--color-bg-muted)]/50 px-3 py-2 sm:col-span-2">
                            <input
                              type="checkbox"
                              className="rounded border-[var(--color-border)]"
                              checked={usePlannedClose}
                              onChange={(e) => {
                                const on = e.target.checked
                                setUsePlannedClose(on)
                                if (on && !plannedCloseLocal.trim()) {
                                  setPlannedCloseLocal(defaultPlannedCloseLocal())
                                }
                                if (!on) setPlannedCloseLocal('')
                              }}
                            />
                            <span className="text-xs text-[var(--color-fg)]">
                              {t('requests.create.enablePlannedClose')}
                            </span>
                          </label>
                        ) : null}
                        {createStatus === 'done' ||
                        createStatus === 'cancelled' ||
                        (createStatus === 'in_progress' && usePlannedClose) ? (
                          <label className="block sm:col-span-2">
                            <span className={CREATE_FORM_LABEL_CLS}>
                              {createStatus === 'in_progress'
                                ? t('requests.create.plannedCloseAt')
                                : t('requests.create.closeDate')}
                            </span>
                            <input
                              type="datetime-local"
                              value={plannedCloseLocal}
                              onChange={(e) => setPlannedCloseLocal(e.target.value)}
                              className={CREATE_FORM_INPUT_CLS}
                            />
                            <div className="mt-1.5 flex flex-wrap gap-1">
                              {DURATION_PRESETS_MIN.map((preset) => (
                                <button
                                  key={`plan-${preset.minutes}`}
                                  type="button"
                                  className="rounded-full bg-[var(--color-bg-muted)] px-2.5 py-0.5 text-[11px] font-medium hover:bg-[var(--color-surface)]"
                                  title={t('requests.durations.fromOpenedTitle', {
                                    label: durationPresetLabel(preset.minutes),
                                  })}
                                  onClick={() => {
                                    const v = addMinutesToLocalDatetimeValue(openedAtLocal, preset.minutes)
                                    if (v) {
                                      setUsePlannedClose(true)
                                      setPlannedCloseLocal(v)
                                    }
                                  }}
                                >
                                  +{durationPresetLabel(preset.minutes)}
                                </button>
                              ))}
                              <button
                                type="button"
                                className="rounded-full bg-[var(--color-bg-muted)] px-2.5 py-0.5 text-[11px] font-medium"
                                onClick={() => {
                                  setPlannedCloseLocal('')
                                  if (createStatus === 'in_progress') setUsePlannedClose(false)
                                }}
                              >
                                {t('requests.categoryPicker.reset')}
                              </button>
                            </div>
                          </label>
                        ) : null}
                        {createStatus === 'done' || createStatus === 'cancelled' ? (
                          <>
                            <label className="flex cursor-pointer items-center gap-2 rounded-lg border border-[var(--color-border)] bg-[var(--color-bg-muted)]/50 px-3 py-2 sm:col-span-2">
                              <input
                                type="checkbox"
                                className="rounded border-[var(--color-border)]"
                                checked={closedSameAsPlanned}
                                onChange={(e) => {
                                  const on = e.target.checked
                                  setClosedSameAsPlanned(on)
                                  if (on) setClosedAtLocal(plannedCloseLocal)
                                }}
                              />
                              <span className="text-xs text-[var(--color-fg)]">{t('requests.create.closedSameAsPlanned')}</span>
                            </label>
                            {!closedSameAsPlanned ? (
                              <label className="block sm:col-span-2">
                                <span className={CREATE_FORM_LABEL_CLS}>{t('requests.create.closedAt')}</span>
                                <input
                                  type="datetime-local"
                                  value={closedAtLocal}
                                  onChange={(e) => setClosedAtLocal(e.target.value)}
                                  required
                                  className={CREATE_FORM_INPUT_CLS}
                                />
                              </label>
                            ) : null}
                          </>
                        ) : null}
                        {editingRequestId != null && canManageRequests && isCloseableStatus(createStatus) ? (
                          <button
                            type="button"
                            disabled={saving || editDeleting}
                            title={t('requests.close.hint')}
                            className="app-btn app-btn-secondary w-full sm:col-span-2"
                            onClick={() => {
                              const row = rows.find((r) => r.id === editingRequestId)
                              if (row) void openCloseDialog(row)
                            }}
                          >
                            {t('requests.close.confirm')}
                          </button>
                        ) : null}
                      </div>
                    </div>
                  </div>
                </div>

                <p className="text-xs leading-relaxed text-[var(--color-fg-muted)]">
                  {t('requests.create.warehouseActionHint')}{' '}
                  <a href="/warehouse" className="font-medium text-[var(--color-primary)] hover:underline">
                    {t('requests.create.warehouseLink')}
                  </a>
                </p>
                </div>

                <footer className="shrink-0 border-t border-[var(--color-border)] bg-[var(--color-surface)] px-3 py-3 sm:px-5">
                  <div className="flex flex-col gap-3 lg:flex-row lg:items-end lg:justify-between">
                    <div className="flex min-w-0 flex-col gap-2">
                      <div className="flex flex-wrap items-center gap-2">
                        {editingRequestId != null && canManageRequests ? (
                          <button
                            type="button"
                            disabled={saving || editDeleting}
                            onClick={() => void removeEditingRequest()}
                            className="app-btn app-btn-danger"
                          >
                            {editDeleting ? t('requests.create.deleting') : t('requests.create.deleteRequest')}
                          </button>
                        ) : null}
                        {editingRequestId != null && canManageRequests ? (
                          <span className="mx-0.5 hidden h-6 w-px bg-[var(--color-border)] sm:block" aria-hidden="true" />
                        ) : null}
                        {canManageRequests ? (
                          <RemoteConnectMenu
                            hostname={
                              pcList.find((c) => String(c.id) === computerId)?.hostname ||
                              rows.find((r) => r.id === editingRequestId)?.computer_hostname
                            }
                          />
                        ) : null}
                        <button
                          type="button"
                          disabled={saving || editDeleting || !title.trim()}
                          title={t('requests.create.delegateHint')}
                          onClick={() => delegateToAssistant()}
                          className="app-btn app-btn-secondary"
                        >
                          {t('requests.create.delegate')}
                        </button>
                      </div>
                      <label className="flex max-w-xl items-start gap-2 text-xs leading-snug text-[var(--color-fg-muted)]">
                        <input
                          type="checkbox"
                          className="mt-0.5"
                          checked={allowWrites}
                          onChange={(event) => setAllowWrites(event.target.checked)}
                        />
                        <span>{t('requests.create.allowWrites')}</span>
                      </label>
                    </div>
                    <div className="grid grid-cols-2 gap-2 sm:flex sm:justify-end">
                      <button
                        type="button"
                        disabled={saving || editDeleting}
                        onClick={cancelEditing}
                        title={t('requests.create.cancelHint')}
                        className="app-btn app-btn-secondary"
                      >
                        {t('requests.create.cancel')}
                      </button>
                      <button
                        type="submit"
                        disabled={saving || editDeleting}
                        className="app-btn app-btn-primary"
                      >
                        {saving
                          ? editingRequestId != null
                            ? t('requests.create.saving')
                            : t('requests.create.creating')
                          : editingRequestId != null
                            ? t('requests.create.saveChanges')
                            : t('requests.create.createRequest')}
                      </button>
                    </div>
                  </div>
                </footer>
              </form>
            </div>
            </div>,
            document.body,
          )
          : null}

        {/* База */}
        {tab === 'database' ? (
        <div className="min-w-0 lg:col-span-12">

          <div className="mb-4 flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={openCreateForm}
              className="app-btn app-btn-primary !min-h-9 shrink-0 gap-1.5"
            >
              <IconPencil className="h-3.5 w-3.5" />
              {t('requests.create.newTitle')}
            </button>
            <label className="sr-only" htmlFor="requests-search">
              {t('requests.database.searchLabel')}
            </label>
            <input
              id="requests-search"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder={t('requests.database.searchPlaceholder')}
              title={t('requests.database.searchHint')}
              className="min-w-[12rem] flex-1 rounded-lg border border-[var(--color-border)] bg-[var(--color-surface)] px-3 py-2 text-sm text-[var(--color-fg)] shadow-sm placeholder:text-[var(--color-fg-subtle)]"
            />
            <select
              value={filterCategory}
              onChange={(e) => setFilterCategory(e.target.value)}
              className="max-w-[16rem] shrink-0 rounded-lg border border-[var(--color-border)] bg-[var(--color-surface)] px-3 py-2 text-sm text-[var(--color-fg)] shadow-sm"
              aria-label={t('requests.database.categoryFilterAria')}
              title={t('requests.database.categoryFilterTitle')}
            >
              <option value="">{t('requests.database.categoryAll')}</option>
              {categoryPaths.map((c) => (
                <option key={c} value={c}>
                  {c}
                </option>
              ))}
            </select>
            <select
              value={filterStatus ?? ''}
              onChange={(e) => setFilterStatus(e.target.value || null)}
              className="shrink-0 rounded-lg border border-[var(--color-border)] bg-[var(--color-surface)] px-3 py-2 text-sm text-[var(--color-fg)] shadow-sm"
              aria-label={t('requests.database.statusFilterAria')}
            >
              <option value="">{t('requests.database.statusAll')}</option>
              {statusFilterOptions.map((option) => (
                <option key={option.id} value={option.id}>
                  {option.label}
                </option>
              ))}
            </select>
            <select
              value={sortKey}
              onChange={(e) => setSortKey(e.target.value as SortKey)}
              className="shrink-0 rounded-lg border border-[var(--color-border)] bg-[var(--color-surface)] px-3 py-2 text-sm text-[var(--color-fg)] shadow-sm"
              aria-label={t('requests.database.sortAria')}
            >
              <option value="id_desc">{t('requests.database.sort.idDesc')}</option>
              <option value="id_asc">{t('requests.database.sort.idAsc')}</option>
              <option value="opened_desc">{t('requests.database.sort.openedDesc')}</option>
              <option value="closed_desc">{t('requests.database.sort.closedDesc')}</option>
              <option value="priority_desc">{t('requests.database.sort.priorityDesc')}</option>
            </select>
            <select
              value={dbPageSize}
              onChange={(e) => {
                const next = Number(e.target.value) as (typeof DB_PAGE_SIZE_OPTIONS)[number]
                setDbPageSize(next)
                setDbPage(1)
                try {
                  localStorage.setItem(DB_PAGE_SIZE_KEY, String(next))
                } catch {
                  /* Ignore unavailable local storage. */
                }
              }}
              className="shrink-0 rounded-lg border border-[var(--color-border)] bg-[var(--color-surface)] px-3 py-2 text-sm text-[var(--color-fg)] shadow-sm"
              aria-label={t('requests.database.pageSizeAria')}
              title={t('requests.database.pageSizeLabel')}
            >
              {DB_PAGE_SIZE_OPTIONS.map((size) => (
                <option key={size} value={size}>
                  {size === 0
                    ? t('requests.database.pageSizeAll')
                    : t('requests.database.pageSize', { size })}
                </option>
              ))}
            </select>
            <button
              type="button"
              disabled={pdfBusy}
              onClick={() => void downloadPdf()}
              className="app-btn app-btn-secondary !min-h-9 w-full sm:w-auto"
            >
              {pdfBusy ? 'PDF…' : 'PDF'}
            </button>
            <button
              type="button"
              onClick={() => setReportOpen(true)}
              className="app-btn app-btn-secondary !min-h-9 w-full sm:w-auto"
              title={t('requests.database.reportTitle')}
            >
              {t('requests.database.reportButton')}
            </button>
            {canManageRequests ? (
              <details className="relative w-full sm:w-auto">
                <summary className="app-btn app-btn-secondary !min-h-9 w-full cursor-pointer list-none marker:content-none sm:w-auto [&::-webkit-details-marker]:hidden">
                  {t('requests.database.actions')}
                </summary>
                <div className="absolute right-0 z-20 mt-1 w-72 overflow-hidden rounded-xl border border-[var(--color-border)] bg-[var(--color-surface)] p-1 shadow-lg">
                  <button
                    type="button"
                    disabled={alignDatesBusy || loading}
                    onClick={() => void alignPlannedToClosedDates()}
                    className="w-full rounded-lg px-3 py-2 text-left text-xs font-medium text-[var(--color-fg)] hover:bg-[var(--color-bg-muted)] disabled:opacity-50"
                    title={t('requests.database.alignDatesTitle')}
                  >
                    {alignDatesBusy ? t('requests.database.alignDatesBusy') : t('requests.database.alignDates')}
                  </button>
                </div>
              </details>
            ) : null}
          </div>

          <h2 className="mb-3 text-sm font-semibold text-[var(--color-fg)]">
            {t('requests.database.list')}
            {!loading ? (
              <span className="ml-2 font-normal text-[var(--color-fg-muted)]">
                · {dbRowsToRender.length}
                {dbListTotal !== dbRowsToRender.length ? ` / ${dbListTotal}` : ''}
                {dbListTotal !== total ? ` ${t('requests.database.ofTotal', { total })}` : ''}
              </span>
            ) : null}
          </h2>

          {!loading && !showAllRows && dbListTotal > dbPageSize ? (
            <div className="mb-3 flex flex-col gap-2 text-sm text-[var(--color-fg-muted)] sm:flex-row sm:items-center sm:justify-between sm:gap-3">
              <span>
                {t('requests.database.pagination.shown', {
                  shown: dbRowsToRender.length,
                  total: dbListTotal,
                })}
              </span>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  className="min-h-11 rounded-lg border border-[var(--color-border)] bg-[var(--color-surface)] px-3 py-1.5 text-xs font-semibold text-[var(--color-fg)] transition hover:bg-[var(--color-surface-muted)] disabled:opacity-40 sm:min-h-0"
                  onClick={() => setDbPage((p) => Math.max(1, p - 1))}
                  disabled={dbPage <= 1}
                >
                  {t('requests.database.pagination.back')}
                </button>
                <span className="text-xs font-medium">
                  {t('requests.database.pagination.page', {
                    current: Math.min(dbPage, dbPageCount),
                    total: dbPageCount,
                  })}
                </span>
                <button
                  type="button"
                  className="min-h-11 rounded-lg border border-[var(--color-border)] bg-[var(--color-surface)] px-3 py-1.5 text-xs font-semibold text-[var(--color-fg)] transition hover:bg-[var(--color-surface-muted)] disabled:opacity-40 sm:min-h-0"
                  onClick={() => setDbPage((p) => Math.min(dbPageCount, p + 1))}
                  disabled={dbPage >= dbPageCount}
                >
                  {t('requests.database.pagination.next')}
                </button>
              </div>
            </div>
          ) : null}

          <AppModal
            open={reportOpen}
            onClose={() => setReportOpen(false)}
            size="xl"
            title={t('requests.database.reportForCurrentList', {
              visible: visibleRows.length,
              suffix: visibleRows.length !== total ? ` / ${total}` : '',
            })}
            headerExtra={
              <button
                type="button"
                className="rounded-lg border border-[var(--color-border)] bg-[var(--color-surface)] px-3 py-2 text-xs font-semibold text-[var(--color-fg)] hover:bg-[var(--color-surface-muted)]"
                onClick={() => window.print()}
                title={t('requests.database.printPdfTitle')}
              >
                {t('requests.database.printPdf')}
              </button>
            }
          >
            <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
              <div className="rounded-xl border border-[var(--color-border)] bg-[var(--color-surface)] p-4 shadow-sm">
                <div className="text-xs font-semibold text-[var(--color-fg-muted)]">{t('requests.database.total')}</div>
                <div className="mt-1 font-[family-name:var(--font-display)] text-3xl font-semibold tracking-tight text-[var(--color-fg)]">
                  {visibleRows.length}
                </div>
                <div className="mt-1 text-xs text-[var(--color-fg-muted)]">{t('requests.database.totalSub')}</div>
              </div>
              <div className="rounded-xl border border-[var(--color-border)] bg-[var(--color-surface)] p-4 shadow-sm">
                <div className="text-xs font-semibold text-[var(--color-fg-muted)]">{t('requests.database.closed')}</div>
                <div className="mt-1 font-[family-name:var(--font-display)] text-3xl font-semibold tracking-tight text-[var(--color-fg)]">
                  {visibleRows.filter((r) => r.status === 'done').length}
                </div>
                <div className="mt-1 text-xs text-[var(--color-fg-muted)]">{t('requests.database.closedSub')}</div>
              </div>
              <div className="rounded-xl border border-[var(--color-border)] bg-[var(--color-surface)] p-4 shadow-sm">
                <div className="text-xs font-semibold text-[var(--color-fg-muted)]">{t('requests.database.withDeadline')}</div>
                <div className="mt-1 font-[family-name:var(--font-display)] text-3xl font-semibold tracking-tight text-[var(--color-fg)]">
                  {visibleRows.filter((r) => Boolean(r.planned_close_at)).length}
                </div>
                <div className="mt-1 text-xs text-[var(--color-fg-muted)]">{t('requests.database.withDeadlineSub')}</div>
              </div>
            </div>

            <div className="mt-4 grid gap-3 lg:grid-cols-2">
              <div className="rounded-2xl border border-[var(--color-border)] bg-[var(--color-surface)] p-4 shadow-sm">
                <div className="mb-3 text-[13px] font-semibold text-[var(--color-fg-muted)]">{t('requests.database.byStatus')}</div>
                <div className="space-y-2">
                  {(() => {
                    const m = new Map<string, number>()
                    for (const r of visibleRows) m.set(r.status, (m.get(r.status) ?? 0) + 1)
                    const items = [...m.entries()].map(([k, v]) => ({ k, v })).sort((a, b) => b.v - a.v)
                    const max = Math.max(1, ...items.map((x) => x.v))
                    return items.map((x) => {
                      const pct = Math.round((x.v / Math.max(1, visibleRows.length)) * 100)
                      return (
                        <div key={x.k}>
                          <div className="mb-1 flex items-center justify-between gap-2 text-sm">
                            <span className="font-medium text-[var(--color-fg)]">{requestStatusLabel(x.k)}</span>
                            <span className="font-mono text-xs font-semibold text-[var(--color-fg)]">
                              {x.v} ({pct}%)
                            </span>
                          </div>
                          <div className="h-2 overflow-hidden rounded-full bg-[var(--color-surface-muted)]">
                            <div
                              className="h-full rounded-full bg-[var(--color-primary)]"
                              style={{ width: `${Math.max(3, Math.round((x.v / max) * 100))}%` }}
                            />
                          </div>
                        </div>
                      )
                    })
                  })()}
                </div>
              </div>

              <div className="rounded-2xl border border-[var(--color-border)] bg-[var(--color-surface)] p-4 shadow-sm">
                <div className="mb-3 text-[13px] font-semibold text-[var(--color-fg-muted)]">{t('requests.database.byPriority')}</div>
                <div className="space-y-2">
                  {(() => {
                    const m = new Map<string, number>()
                    for (const r of visibleRows) m.set(r.priority, (m.get(r.priority) ?? 0) + 1)
                    const items = [...m.entries()].map(([k, v]) => ({ k, v })).sort((a, b) => b.v - a.v)
                    const max = Math.max(1, ...items.map((x) => x.v))
                    return items.map((x) => {
                      const pct = Math.round((x.v / Math.max(1, visibleRows.length)) * 100)
                      return (
                        <div key={x.k}>
                          <div className="mb-1 flex items-center justify-between gap-2 text-sm">
                            <span className="font-medium text-[var(--color-fg)]">{requestPriorityLabel(x.k)}</span>
                            <span className="font-mono text-xs font-semibold text-[var(--color-fg)]">
                              {x.v} ({pct}%)
                            </span>
                          </div>
                          <div className="h-2 overflow-hidden rounded-full bg-[var(--color-surface-muted)]">
                            <div
                              className="h-full rounded-full bg-[var(--color-primary)]"
                              style={{ width: `${Math.max(3, Math.round((x.v / max) * 100))}%` }}
                            />
                          </div>
                        </div>
                      )
                    })
                  })()}
                </div>
              </div>
            </div>

            <p className="mt-3 text-xs text-[var(--color-fg-muted)]">
              {t('requests.database.browserPrintNote')}
            </p>
          </AppModal>

            {loading ? (
              <p className="flex w-full items-center justify-center rounded-xl border border-dashed border-[var(--color-border)] bg-[var(--color-surface-muted)] py-14 text-center text-sm text-[var(--color-fg-muted)]">
                {t('requests.database.loading')}
              </p>
            ) : listError && rows.length === 0 ? (
              <div className="flex w-full flex-col items-center justify-center rounded-xl border border-dashed border-[var(--color-border)] bg-[var(--color-surface-muted)] px-4 py-14 text-center text-sm text-[var(--color-fg-muted)]">
                <p>{t('requests.database.loadFailed')}</p>
                <button type="button" className="app-btn app-btn-primary mt-4" onClick={() => void load()}>
                  {t('common.tryAgain')}
                </button>
              </div>
            ) : visibleRows.length === 0 ? (
              <div className="flex w-full flex-col items-center justify-center rounded-xl border border-dashed border-[var(--color-border)] bg-[var(--color-surface-muted)] px-4 py-14 text-center text-sm text-[var(--color-fg-muted)]">
                <p>
                  {query.trim()
                    ? t('requests.database.noSearchResults')
                    : filterStatus
                      ? t('requests.database.noItemsInFilter')
                      : t('requests.database.empty')}
                </p>
                {query.trim() || filterStatus ? (
                  <button
                    type="button"
                    className="app-btn app-btn-secondary mt-4"
                    onClick={() => {
                      setQuery('')
                      setFilterStatus(null)
                    }}
                  >
                    {t('common.clearFilters')}
                  </button>
                ) : canManageRequests ? (
                  <button type="button" className="app-btn app-btn-primary mt-4" onClick={openCreateForm}>
                    {t('requests.create.createRequest')}
                  </button>
                ) : null}
              </div>
            ) : (
              <div className="app-table-shell">
                <div>
                  <table className="app-table min-w-[980px] w-full max-sm:min-w-[36rem]">
                    <thead className="app-table-head">
                      <tr>
                        <th
                          className="app-table-sticky-col cursor-pointer px-3 py-2.5"
                          onClick={() => setSortKey((prev) => (prev === 'id_asc' ? 'id_desc' : 'id_asc'))}
                          title={t('requests.database.table.sortById')}
                        >
                          ID{sortHint('id_asc', 'id_desc')}
                        </th>
                        <th className="px-3 py-2.5">{t('requests.database.table.title')}</th>
                        <th className="app-hide-xs px-3 py-2.5">{t('requests.database.table.requester')}</th>
                        <th className="app-hide-xs cursor-pointer px-3 py-2.5" onClick={() => setSortKey('opened_desc')} title={t('requests.database.table.sortByOpened')}>
                          {t('requests.database.table.openedAt')}{sortHint('opened_desc')}
                        </th>
                        <th className="app-hide-xs cursor-pointer px-3 py-2.5" onClick={() => setSortKey('closed_desc')} title={t('requests.database.table.sortByClosed')}>
                          {t('requests.database.table.closedAt')}{sortHint('closed_desc')}
                        </th>
                        <th className="px-3 py-2.5">{t('requests.database.table.status')}</th>
                        <th className="cursor-pointer px-3 py-2.5" onClick={() => setSortKey('priority_desc')} title={t('requests.database.table.sortByPriority')}>
                          {t('requests.database.table.priority')}{sortHint('priority_desc')}
                        </th>
                        <th className="app-hide-xs px-3 py-2.5">{t('requests.database.table.category')}</th>
                        <th className="px-3 py-2.5 print:hidden">{t('requests.database.table.actions')}</th>
                      </tr>
                    </thead>
                    <tbody>
                      {dbRowsToRender.map((row) => (
                        <tr
                          key={row.id}
                          data-request-id={row.id}
                          className="app-table-row cursor-pointer border-b border-[var(--color-border)]/80 bg-[var(--color-surface)] transition"
                          onClick={() => openRequestForEdit(row)}
                          role="button"
                          title={t('requests.database.table.editTitle')}
                        >
                              <td className="app-table-sticky-col whitespace-nowrap px-3 py-3 font-mono text-xs font-semibold text-[var(--color-fg)]">
                                <button
                                  type="button"
                                  className="rounded-md px-1.5 py-1 text-left hover:bg-[var(--color-surface-muted)]"
                                  title={t('requests.database.table.findById')}
                                  onClick={(e) => {
                                    e.stopPropagation()
                                    const q = row.id
                                    setQuery(String(q))
                                  }}
                                >
                                  {requestDisplayNo(row)}
                                </button>
                              </td>
                              <td className="px-3 py-3">
                                <div className="flex min-w-0 items-start gap-2">
                                  <div className="min-w-0 flex-1">
                                    <div className="break-words font-semibold leading-5 text-[var(--color-fg)]" title={row.title}>
                                      <span>{displayRequestTitle(row)}</span>
                                      {row.location ? (
                                        <span className="inline font-normal text-sm text-[var(--color-fg-muted)]" title={row.location}>
                                          {' '}· {row.location}
                                        </span>
                                      ) : null}
                                    </div>
                                    {row.external_source === 'bitrix24' ? (
                                      <div
                                        className="mt-0.5 text-[11px] font-medium text-[var(--color-fg-subtle)]"
                                        title={row.external_id ? `Bitrix24 #${row.external_id}` : 'Bitrix24'}
                                      >
                                        {t('requests.database.table.fromBitrix')}
                                      </div>
                                    ) : null}
                                    {row.computer_hostname ? (
                                      <div className="mt-0.5 truncate text-xs text-[var(--color-fg-muted)]" title={row.computer_hostname}>
                                        {t('requests.database.table.pc', { name: row.computer_hostname })}
                                      </div>
                                    ) : null}
                                  </div>
                                </div>
                              </td>
                              <td className="app-hide-xs px-3 py-3 text-xs text-[var(--color-fg)]">
                                <span className="line-clamp-2">{row.requester_name || '—'}</span>
                              </td>
                              <td className="app-hide-xs whitespace-nowrap px-3 py-3 text-xs text-[var(--color-fg-muted)]">
                                <span className="font-medium text-[var(--color-fg)]">{fmtRuShortDateTime(row.opened_at ?? row.created_at, locale)}</span>
                              </td>
                              <td className="app-hide-xs whitespace-nowrap px-3 py-3 text-xs text-[var(--color-fg-muted)]">
                                <RequestCloseDateCell
                                  closedAt={row.closed_at}
                                  plannedCloseAt={row.planned_close_at}
                                  locale={locale}
                                />
                              </td>
                              <td className="whitespace-nowrap px-3 py-3 text-xs">
                                <span
                                  className={`inline-flex rounded-md px-2 py-0.5 text-[11px] font-semibold ${
                                    STATUS_PILL[row.status] ?? 'bg-[var(--color-surface-muted)] text-[var(--color-fg)] ring-1 ring-[var(--color-border)]'
                                  }`}
                                >
                                  {requestStatusLabel(row.status)}
                                </span>
                              </td>
                              <td className="whitespace-nowrap px-3 py-3 text-xs text-[var(--color-fg)]">
                                {requestPriorityLabel(row.priority)}
                              </td>
                              <td className="app-hide-xs px-3 py-3 text-xs text-[var(--color-fg)]">
                                <span className="line-clamp-2">{row.category || '—'}</span>
                              </td>
                              <td className="whitespace-nowrap px-3 py-3 print:hidden" onClick={(e) => e.stopPropagation()}>
                                <div className="flex items-center gap-1">
                                  {canManageRequests && row.computer_hostname ? (
                                    <RemoteConnectMenu hostname={row.computer_hostname} compact />
                                  ) : null}
                                  <button
                                    type="button"
                                    className="app-btn app-btn-secondary !min-h-0 !px-1.5 !py-1"
                                    title={t('requests.database.table.editAction')}
                                    aria-label={t('requests.database.table.editAction')}
                                    onClick={() => openRequestForEdit(row)}
                                  >
                                    <IconPencil className="h-3.5 w-3.5" />
                                  </button>
                                  {canManageRequests && isCloseableStatus(row.status) ? (
                                    <button
                                      type="button"
                                      className="app-btn app-btn-secondary !min-h-0 !px-1.5 !py-1"
                                      title={t('requests.database.table.closeAction')}
                                      aria-label={t('requests.database.table.closeAction')}
                                      onClick={() => void openCloseDialog(row)}
                                    >
                                      <IconCheckBadge className="h-3.5 w-3.5" />
                                    </button>
                                  ) : null}
                                </div>
                              </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            )}
            {!loading && !showAllRows && dbListTotal > dbPageSize ? (
              <div className="mt-3 flex flex-col gap-2 text-sm text-[var(--color-fg-muted)] sm:flex-row sm:items-center sm:justify-between sm:gap-3">
                <span>
                  {t('requests.database.pagination.shown', {
                    shown: dbRowsToRender.length,
                    total: dbListTotal,
                  })}
                </span>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    className="min-h-11 rounded-lg border border-[var(--color-border)] bg-[var(--color-surface)] px-3 py-1.5 text-xs font-semibold text-[var(--color-fg)] transition hover:bg-[var(--color-surface-muted)] disabled:opacity-40 sm:min-h-0"
                    onClick={() => setDbPage((p) => Math.max(1, p - 1))}
                    disabled={dbPage <= 1}
                  >
                    {t('requests.database.pagination.back')}
                  </button>
                  <span className="text-xs font-medium">
                    {t('requests.database.pagination.page', {
                      current: Math.min(dbPage, dbPageCount),
                      total: dbPageCount,
                    })}
                  </span>
                  <button
                    type="button"
                    className="min-h-11 rounded-lg border border-[var(--color-border)] bg-[var(--color-surface)] px-3 py-1.5 text-xs font-semibold text-[var(--color-fg)] transition hover:bg-[var(--color-surface-muted)] disabled:opacity-40 sm:min-h-0"
                    onClick={() => setDbPage((p) => Math.min(dbPageCount, p + 1))}
                    disabled={dbPage >= dbPageCount}
                  >
                    {t('requests.database.pagination.next')}
                  </button>
                </div>
              </div>
            ) : null}
        </div>
        ) : null}

        {tab === 'stats' ? (
          <div className="mx-auto flex w-full min-w-0 flex-col gap-5 lg:col-span-12">
            <div className="flex flex-col gap-4 print:hidden">
              <div className="min-w-0">
                {statsFrom.trim() || statsTo.trim() ? (
                  <p className="text-[12px] font-semibold uppercase tracking-[0.08em] text-[var(--color-fg-subtle)]">
                    {statsPeriodLabel}
                  </p>
                ) : null}
                <h2 className="mt-1 font-[family-name:var(--font-display)] text-2xl font-semibold tracking-tight text-[var(--color-fg)]">
                  {t('requests.stats.title')}
                </h2>
                <p className="mt-1 text-sm text-[var(--color-fg-muted)]">
                  {t('requests.stats.loadedHint', { count: rows.length })}
                </p>
              </div>

              <div className="grid gap-3 xl:grid-cols-[minmax(0,1fr)_minmax(18rem,22rem)]">
                <div className="rounded-2xl border border-[var(--color-border)] bg-[var(--color-surface)] p-4 sm:p-5">
                  <div className="mb-3 text-[12px] font-semibold uppercase tracking-[0.08em] text-[var(--color-fg-subtle)]">
                    {t('requests.stats.filters')}
                  </div>
                  <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
                    <label className="block md:col-span-2 xl:col-span-1">
                      <span className="mb-1.5 block text-xs text-[var(--color-fg-muted)]">{t('requests.stats.period')}</span>
                      <div className="flex items-center gap-2">
                        <input
                          type="date"
                          value={statsFrom}
                          onChange={(e) => setStatsFrom(e.target.value)}
                          className="min-w-0 flex-1 rounded-xl border border-[var(--color-border)] bg-[var(--color-bg)] px-3 py-2 text-sm"
                          title={t('requests.stats.from')}
                        />
                        <span className="text-[var(--color-fg-subtle)]">—</span>
                        <input
                          type="date"
                          value={statsTo}
                          onChange={(e) => setStatsTo(e.target.value)}
                          className="min-w-0 flex-1 rounded-xl border border-[var(--color-border)] bg-[var(--color-bg)] px-3 py-2 text-sm"
                          title={t('requests.stats.to')}
                        />
                      </div>
                    </label>
                    <div>
                      <div className="mb-1.5 text-xs text-[var(--color-fg-muted)]">{t('requests.stats.basis')}</div>
                      <div className="flex rounded-xl bg-[var(--color-bg-muted)] p-1">
                        {(
                          [
                            ['opened', t('requests.stats.basisOpened')],
                            ['last_change', t('requests.stats.basisLastChange')],
                            ['closed', t('requests.stats.basisClosed')],
                          ] as const
                        ).map(([id, label]) => (
                          <button
                            key={id}
                            type="button"
                            onClick={() => setStatsBasis(id)}
                            className={`min-w-0 flex-1 truncate rounded-lg px-2 py-1.5 text-[11px] font-medium transition ${
                              statsBasis === id
                                ? 'bg-[var(--color-surface)] text-[var(--color-fg)] shadow-sm'
                                : 'text-[var(--color-fg-muted)] hover:text-[var(--color-fg)]'
                            }`}
                          >
                            {label}
                          </button>
                        ))}
                      </div>
                    </div>
                    <div>
                      <div className="mb-1.5 text-xs text-[var(--color-fg-muted)]">{t('requests.stats.grouping')}</div>
                      <div className="flex rounded-xl bg-[var(--color-bg-muted)] p-1">
                        {(
                          [
                            ['day', t('requests.stats.groupDay')],
                            ['week', t('requests.stats.groupWeek')],
                          ] as const
                        ).map(([id, label]) => (
                          <button
                            key={id}
                            type="button"
                            onClick={() => setStatsGroup(id)}
                            className={`min-w-0 flex-1 truncate rounded-lg px-2 py-1.5 text-[11px] font-medium transition ${
                              statsGroup === id
                                ? 'bg-[var(--color-surface)] text-[var(--color-fg)] shadow-sm'
                                : 'text-[var(--color-fg-muted)] hover:text-[var(--color-fg)]'
                            }`}
                          >
                            {label}
                          </button>
                        ))}
                      </div>
                    </div>
                    <div>
                      <div className="mb-1.5 text-xs text-[var(--color-fg-muted)]">{t('requests.stats.chart')}</div>
                      <div className="flex rounded-xl bg-[var(--color-bg-muted)] p-1">
                        {(
                          [
                            ['total', t('requests.stats.chartTotal')],
                            ['status', t('requests.stats.chartStatus')],
                          ] as const
                        ).map(([id, label]) => (
                          <button
                            key={id}
                            type="button"
                            onClick={() => setStatsChartMode(id)}
                            className={`min-w-0 flex-1 truncate rounded-lg px-2 py-1.5 text-[11px] font-medium transition ${
                              statsChartMode === id
                                ? 'bg-[var(--color-surface)] text-[var(--color-fg)] shadow-sm'
                                : 'text-[var(--color-fg-muted)] hover:text-[var(--color-fg)]'
                            }`}
                          >
                            {label}
                          </button>
                        ))}
                      </div>
                    </div>
                    <div className="flex flex-wrap items-end gap-2 md:col-span-2">
                      <button
                        type="button"
                        onClick={() => setStatsOnlyWithPlanned((v) => !v)}
                        className={`rounded-full px-3 py-1.5 text-xs font-medium transition ${
                          statsOnlyWithPlanned
                            ? 'bg-[var(--color-fg)] text-[var(--color-surface)]'
                            : 'bg-[var(--color-bg-muted)] text-[var(--color-fg-muted)] hover:text-[var(--color-fg)]'
                        }`}
                      >
                        {t('requests.stats.onlyWithDeadline')}
                      </button>
                      <button
                        type="button"
                        onClick={() => setStatsOnlyOverdue((v) => !v)}
                        className={`rounded-full px-3 py-1.5 text-xs font-medium transition ${
                          statsOnlyOverdue
                            ? 'bg-[var(--color-fg)] text-[var(--color-surface)]'
                            : 'bg-[var(--color-bg-muted)] text-[var(--color-fg-muted)] hover:text-[var(--color-fg)]'
                        }`}
                      >
                        {t('requests.stats.overdueOnly')}
                      </button>
                      <label className="ml-auto flex items-center gap-2 text-xs text-[var(--color-fg-muted)]">
                        {t('requests.stats.topN')}
                        <select
                          value={String(statsTopN)}
                          onChange={(e) => setStatsTopN(Math.max(5, Math.min(15, Number(e.target.value) || 8)))}
                          className="rounded-xl border border-[var(--color-border)] bg-[var(--color-bg)] px-2.5 py-1.5 text-sm text-[var(--color-fg)]"
                        >
                          <option value="6">6</option>
                          <option value="8">8</option>
                          <option value="10">10</option>
                          <option value="12">12</option>
                          <option value="15">15</option>
                        </select>
                      </label>
                    </div>
                  </div>
                </div>

                <div className="rounded-2xl border border-[var(--color-border)] bg-[var(--color-surface)] p-4 sm:p-5">
                  <div className="mb-3 text-[12px] font-semibold uppercase tracking-[0.08em] text-[var(--color-fg-subtle)]">
                    {t('requests.stats.exportLabel')}
                  </div>
                  <div className="grid gap-2">
                    <button
                      type="button"
                      onClick={() => void downloadExecutivePdf()}
                      className="rounded-xl bg-[var(--color-primary)] px-3.5 py-2.5 text-sm font-semibold text-white shadow-sm transition hover:bg-[var(--color-primary-hover)]"
                      title={t('requests.stats.presentationPdfTitle')}
                    >
                      {t('requests.stats.presentationPdf')}
                    </button>
                    <div className="grid grid-cols-2 gap-2">
                      <button
                        type="button"
                        onClick={() => window.print()}
                        className="rounded-xl border border-[var(--color-border)] bg-[var(--color-bg)] px-3 py-2 text-[12px] font-medium hover:bg-[var(--color-bg-muted)]"
                        title={t('requests.stats.printTitle')}
                      >
                        {t('requests.database.printPdf')}
                      </button>
                      <button
                        type="button"
                        onClick={() => void downloadPdf()}
                        disabled={pdfBusy}
                        className="rounded-xl border border-[var(--color-border)] bg-[var(--color-bg)] px-3 py-2 text-[12px] font-medium hover:bg-[var(--color-bg-muted)] disabled:opacity-50"
                        title={t('requests.stats.tablePdfTitle')}
                      >
                        {pdfBusy ? 'PDF…' : t('requests.stats.tablePdf')}
                      </button>
                    </div>
                  </div>

                  <details className="group mt-4 overflow-hidden rounded-xl border border-[var(--color-border)] bg-[var(--color-bg)]/40">
                    <summary className="cursor-pointer list-none px-3.5 py-2.5 text-[12.5px] font-semibold text-[var(--color-fg)] select-none [&::-webkit-details-marker]:hidden">
                      <span className="flex min-h-7 items-center justify-between gap-3">
                        <span>{t('requests.stats.pdfOptionsToggle')}</span>
                        <span
                          aria-hidden
                          className="text-[var(--color-fg-subtle)] transition-transform duration-150 group-open:rotate-180"
                        >
                          <svg viewBox="0 0 20 20" className="h-4 w-4" fill="none" stroke="currentColor" strokeWidth="1.8">
                            <path d="M5 7.5 10 12.5 15 7.5" strokeLinecap="round" strokeLinejoin="round" />
                          </svg>
                        </span>
                      </span>
                    </summary>
                    <div className="grid gap-3 border-t border-[var(--color-border)] px-3.5 py-3">
                      <label className="block text-sm">
                        <span className="mb-1 block text-xs text-[var(--color-fg-subtle)]">{t('requests.stats.reportName')}</span>
                        <input type="text" value={execReportTitle} onChange={(e) => setExecReportTitle(e.target.value)} className="w-full rounded-xl border border-[var(--color-border)] bg-[var(--color-surface)] px-3 py-2 text-sm" />
                      </label>
                      <label className="block text-sm">
                        <span className="mb-1 block text-xs text-[var(--color-fg-subtle)]">{t('requests.stats.audience')}</span>
                        <input type="text" value={execReportAudience} onChange={(e) => setExecReportAudience(e.target.value)} className="w-full rounded-xl border border-[var(--color-border)] bg-[var(--color-surface)] px-3 py-2 text-sm" />
                      </label>
                      <label className="block text-sm">
                        <span className="mb-1 block text-xs text-[var(--color-fg-subtle)]">{t('requests.stats.author')}</span>
                        <input
                          type="text"
                          value={execReportAuthor}
                          onChange={(e) => setExecReportAuthor(e.target.value)}
                          placeholder={user?.full_name || user?.username || t('requests.stats.authorPlaceholder')}
                          className="w-full rounded-xl border border-[var(--color-border)] bg-[var(--color-surface)] px-3 py-2 text-sm"
                        />
                      </label>
                      <div className="grid grid-cols-1 gap-1.5">
                        {(
                          [
                            [execIncludeNarrative, setExecIncludeNarrative, t('requests.stats.includeNarrative')],
                            [execIncludeChart, setExecIncludeChart, t('requests.stats.includeChart')],
                            [execIncludeDistributions, setExecIncludeDistributions, t('requests.stats.includeDistributions')],
                            [execIncludeAssigneeLoad, setExecIncludeAssigneeLoad, t('requests.stats.includeAssigneeLoad')],
                          ] as const
                        ).map(([checked, setChecked, label], i) => (
                          <label
                            key={i}
                            className="inline-flex items-center gap-2.5 rounded-xl px-2 py-1.5 text-[12px] text-[var(--color-fg)] hover:bg-[var(--color-bg-muted)]"
                          >
                            <input
                              type="checkbox"
                              checked={checked}
                              onChange={(e) => setChecked(e.target.checked)}
                              className="rounded border-[var(--color-border)]"
                            />
                            {label}
                          </label>
                        ))}
                      </div>
                    </div>
                  </details>
                </div>
              </div>
            </div>

            <div className="grid gap-4 lg:grid-cols-12">
              {statsSeries.items.length > 0 ? (
              <div className="stats-report rounded-xl border border-[var(--color-border)] bg-[var(--color-surface)] p-4 shadow-sm lg:col-span-12 sm:p-5">
                <h3 className="mb-3 text-sm font-semibold text-[var(--color-fg)]">{t('requests.stats.dynamics')}</h3>
                <div className="h-[300px]">
                  <Suspense fallback={<div className="h-[300px]" aria-hidden />}>
                    <RequestsStatsLineChart data={statsLineChart.data} options={statsLineChart.options} />
                  </Suspense>
                </div>
              </div>
              ) : null}

              {statsStatusItems.some((i) => i.count > 0) ? (
                <div className="rounded-xl border border-[var(--color-border)] bg-[var(--color-surface)] p-4 shadow-sm lg:col-span-6 sm:p-5">
                  <div className="mb-3 text-[13px] font-semibold text-[var(--color-fg-muted)]">
                    {t('requests.stats.byStatuses')}
                  </div>
                  <DonutDistribution
                    items={topNWithOther(statsStatusItems, 8, t('requests.statsData.otherStatuses'))}
                    emptyText={t('requests.charts.noData')}
                    compact
                  />
                </div>
              ) : null}

              {statsPriorityItems.some((i) => i.count > 0) ? (
                <div className="rounded-xl border border-[var(--color-border)] bg-[var(--color-surface)] p-4 shadow-sm lg:col-span-6 sm:p-5">
                  <div className="mb-3 text-[13px] font-semibold text-[var(--color-fg-muted)]">
                    {t('requests.stats.byPriorities')}
                  </div>
                  <DonutDistribution
                    items={topNWithOther(statsPriorityItems, 8, t('requests.statsData.otherPriorities'))}
                    emptyText={t('requests.charts.noData')}
                    compact
                  />
                </div>
              ) : null}

              {statsCategoryItems.some((i) => i.count > 0) ? (
                <div className="rounded-xl border border-[var(--color-border)] bg-[var(--color-surface)] p-4 shadow-sm lg:col-span-6 sm:p-5">
                  <div className="mb-3 text-[13px] font-semibold text-[var(--color-fg-muted)]">
                    {t('requests.stats.byCategoryTop')}
                  </div>
                  <DonutDistribution
                    items={topNWithOther(statsCategoryItems, statsTopN, t('requests.statsData.otherCategories'))}
                    emptyText={t('requests.stats.noCategories')}
                    compact
                  />
                </div>
              ) : null}

              {statsRequesterItems.some((i) => i.count > 0) ? (
                <div className="rounded-xl border border-[var(--color-border)] bg-[var(--color-surface)] p-4 shadow-sm lg:col-span-6 sm:p-5">
                  <div className="mb-3 text-[13px] font-semibold text-[var(--color-fg-muted)]">
                    {t('requests.stats.byRequesterTop')}
                  </div>
                  <DonutDistribution
                    items={topNWithOther(statsRequesterItems, statsTopN, t('requests.statsData.otherUsers'))}
                    emptyText={t('requests.stats.noRequesters')}
                    compact
                  />
                </div>
              ) : null}

              {statsAssigneeItems.some((i) => i.count > 0) ? (
                <div className="rounded-xl border border-[var(--color-border)] bg-[var(--color-surface)] p-4 shadow-sm lg:col-span-5 sm:p-5">
                  <HorizontalBars
                    title={t('requests.stats.assigneeLoadTop')}
                    items={statsAssigneeItems.slice(0, Math.max(statsTopN, 12))}
                    total={Math.max(1, statsAssigneeItems.reduce((acc, r) => acc + r.count, 0))}
                  />
                </div>
              ) : null}

              {statsAssigneeDetail.length > 0 ? (
                <div className="app-table-shell lg:col-span-7">
                  <div className="border-b border-[var(--color-border)] px-4 py-3">
                    <h3 className="text-sm font-semibold text-[var(--color-fg)]">{t('requests.stats.assigneeBoard')}</h3>
                  </div>
                  <table className="app-table min-w-full text-left text-sm">
                    <thead className="app-table-head">
                      <tr>
                        <th className="px-3 py-2.5">{t('requests.stats.assigneeName')}</th>
                        <th className="px-3 py-2.5 text-right">{t('requests.stats.assigneeTickets')}</th>
                        <th className="px-3 py-2.5 text-right">{t('requests.stats.assigneeShare')}</th>
                        <th className="px-3 py-2.5 text-right">{t('requests.stats.assigneeDone')}</th>
                        <th className="px-3 py-2.5 text-right">{t('requests.stats.assigneeActive')}</th>
                        <th className="px-3 py-2.5 text-right">{t('requests.stats.assigneeAvg')}</th>
                      </tr>
                    </thead>
                    <tbody>
                      {statsAssigneeDetail.slice(0, 12).map((row) => {
                        const share = statsAssigneeLoadTotal > 0 ? Math.round((row.count / statsAssigneeLoadTotal) * 100) : 0
                        return (
                          <tr key={row.name} className="border-b border-[var(--color-border)]/70">
                            <td className="max-w-[180px] truncate px-3 py-2.5 font-medium" title={row.name}>
                              {row.name}
                            </td>
                            <td className="px-3 py-2.5 text-right font-mono tabular-nums">{row.count}</td>
                            <td className="px-3 py-2.5 text-right text-xs tabular-nums text-[var(--color-fg-muted)]">{share}%</td>
                            <td className="px-3 py-2.5 text-right font-mono tabular-nums">{row.done}</td>
                            <td className="px-3 py-2.5 text-right font-mono tabular-nums">{row.active}</td>
                            <td className="px-3 py-2.5 text-right text-xs tabular-nums text-[var(--color-fg-muted)]">
                              {row.avgHours != null ? t('requests.stats.pdfHours', { h: row.avgHours }) : '—'}
                            </td>
                          </tr>
                        )
                      })}
                    </tbody>
                  </table>
                </div>
              ) : null}

              <div className="app-table-shell lg:col-span-12">
                <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[var(--color-border)] px-4 py-3">
                  <h3 className="text-sm font-semibold text-[var(--color-fg)]">{t('requests.stats.requestsForPeriod')}</h3>
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="text-xs text-[var(--color-fg-muted)]">
                      {statsRows.length} {requestPluralLabel(statsRows.length)}
                    </span>
                    <select
                      value={sortKey}
                      onChange={(e) => setSortKey(e.target.value as SortKey)}
                      className="rounded-lg border border-[var(--color-border)] bg-[var(--color-surface)] px-2.5 py-1.5 text-xs print:hidden"
                    >
                      <option value="id_desc">{t('requests.stats.sortIdDesc')}</option>
                      <option value="id_asc">{t('requests.stats.sortIdAsc')}</option>
                      <option value="opened_desc">{t('requests.stats.sortOpenedDesc')}</option>
                      <option value="closed_desc">{t('requests.stats.sortClosedDesc')}</option>
                      <option value="priority_desc">{t('requests.stats.sortPriorityDesc')}</option>
                    </select>
                  </div>
                </div>
                {statsRows.length === 0 ? (
                  <p className="px-3 py-10 text-center text-sm text-[var(--color-fg-subtle)]">
                    {t('requests.stats.noRequestsForPeriod')}
                  </p>
                ) : (
                  <table className="app-table min-w-full text-left text-sm">
                    <thead className="app-table-head">
                      <tr>
                        <th className="px-3 py-2.5">ID</th>
                        <th className="px-3 py-2.5">{t('requests.database.table.title')}</th>
                        <th className="px-3 py-2.5">{t('requests.database.table.status')}</th>
                        <th className="app-hide-xs px-3 py-2.5">{t('requests.database.table.requester')}</th>
                        <th className="app-hide-xs px-3 py-2.5">{t('requests.database.table.openedAt')}</th>
                        <th className="app-hide-xs px-3 py-2.5">{t('requests.database.table.closedAt')}</th>
                        <th className="px-3 py-2.5">{t('requests.database.table.priority')}</th>
                        <th className="app-hide-xs px-3 py-2.5">{t('requests.database.table.category')}</th>
                      </tr>
                    </thead>
                    <tbody>
                      {statsRows.map((row) => (
                        <tr
                          key={row.id}
                          data-request-id={row.id}
                          className="cursor-pointer border-b border-[var(--color-border)]/70 hover:bg-[var(--color-bg-muted)]/50"
                          onClick={() => openRequestForEdit(row)}
                          title={t('requests.database.table.editTitle')}
                        >
                          <td className="whitespace-nowrap px-3 py-2.5 font-mono text-xs font-semibold">
                            {requestDisplayNo(row)}
                          </td>
                          <td className="max-w-[240px] px-3 py-2.5">
                            <div className="truncate font-medium" title={row.title}>
                              {displayRequestTitle(row)}
                            </div>
                          </td>
                          <td className="whitespace-nowrap px-3 py-2.5 text-xs">
                            <span
                              className={`inline-flex rounded-md px-2 py-0.5 text-[11px] font-semibold ${
                                STATUS_PILL[row.status] ??
                                'bg-[var(--color-bg-muted)] text-[var(--color-fg-muted)]'
                              }`}
                            >
                              {requestStatusLabel(row.status)}
                            </span>
                          </td>
                          <td className="app-hide-xs max-w-[140px] px-3 py-2.5 text-xs text-[var(--color-fg-muted)]">
                            <span className="line-clamp-2">{row.requester_name || '—'}</span>
                          </td>
                          <td className="app-hide-xs whitespace-nowrap px-3 py-2.5 text-xs text-[var(--color-fg-muted)]">
                            {fmtRuShortDateTime(row.opened_at ?? row.created_at, locale)}
                          </td>
                          <td className="app-hide-xs whitespace-nowrap px-3 py-2.5 text-xs text-[var(--color-fg-muted)]">
                            <RequestCloseDateCell
                              closedAt={row.closed_at}
                              plannedCloseAt={row.planned_close_at}
                              locale={locale}
                            />
                          </td>
                          <td className="whitespace-nowrap px-3 py-2.5 text-xs">
                            {requestPriorityLabel(row.priority)}
                          </td>
                          <td className="app-hide-xs max-w-[180px] px-3 py-2.5 text-xs text-[var(--color-fg-muted)]">
                            <span className="line-clamp-2">{row.category || '—'}</span>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )}
              </div>
            </div>
          </div>
        ) : null}

        {tab === 'templates' ? (
          <RequestsTemplatesPanel
            userDir={userDir}
            categoryTree={categoryTree}
            pcList={pcList}
            tplRows={tplRows}
            tplTotal={tplTotal}
            tplLoading={tplLoading}
            tplBusy={tplBusy}
            tplEditingId={tplEditingId}
            tplTitle={tplTitle}
            tplDescription={tplDescription}
            tplRequesterName={tplRequesterName}
            tplCategory={tplCategory}
            tplStatus={tplStatus}
            tplPriority={tplPriority}
            tplOpenedAtLocal={tplOpenedAtLocal}
            tplPlannedCloseLocal={tplPlannedCloseLocal}
            tplClosedAtLocal={tplClosedAtLocal}
            tplClosedSameAsPlanned={tplClosedSameAsPlanned}
            tplAssigneeIds={tplAssigneeIds}
            tplComputerId={tplComputerId}
            setTplTitle={setTplTitle}
            setTplDescription={setTplDescription}
            setTplRequesterName={setTplRequesterName}
            setTplCategory={setTplCategory}
            setTplStatus={setTplStatus}
            setTplPriority={setTplPriority}
            setTplOpenedAtLocal={setTplOpenedAtLocal}
            setTplPlannedCloseLocal={setTplPlannedCloseLocal}
            setTplClosedAtLocal={setTplClosedAtLocal}
            setTplClosedSameAsPlanned={setTplClosedSameAsPlanned}
            setTplAssigneeIds={setTplAssigneeIds}
            setTplComputerId={setTplComputerId}
            resetTemplateForm={resetTemplateForm}
            saveTemplateFromForm={() => void saveTemplateFromForm()}
            loadTemplates={() => void loadTemplates()}
            applyTemplateToForm={applyTemplateToForm}
            beginEditTemplate={beginEditTemplate}
            deleteTemplate={(id, title) => void deleteTemplate(id, title)}
          />
        ) : null}
        </section>
      </div>
    </div>
    {closeDialog ? (
      <CloseTicketDialog
        title={closeDialog.row.title}
        heading={t('requests.close.heading', { no: requestDisplayNo(closeDialog.row) })}
        hint={t('requests.close.hint')}
        cancelLabel={t('requests.close.cancel')}
        confirmLabel={t('requests.close.confirm')}
        confirmingLabel={t('requests.close.confirming')}
        dialogAria={t('requests.close.dialogAria')}
        saving={closeDialog.saving}
        onCancel={() => setCloseDialog(null)}
        onConfirm={() => void confirmCloseDialog()}
      />
    ) : null}
    {confirmDialog}
  </>
  )
}
