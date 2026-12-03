import { Fragment, useCallback, useEffect, useMemo, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import {
  api,
  type RiskHistoryPoint,
  type RiskOverview,
  type RiskProblemGroup,
} from '../api'
import { useAuth } from '../AuthContext'
import { ComputerDetailModal } from '../components/ComputerDetailModal'
import { PageHeader } from '../components/PageHeader'
import { Skeleton } from '../components/Skeleton'
import { KitPage, KitPanel, KitSegmented, KitStatChip, KitTable, KitTableShell } from '../components/ui/kit'
import { useLocale } from '../i18n/LocaleContext'
import { peekCache, putCache } from '../lib/viewCache'
import { RISK_OVERVIEW_KEY } from '../tabWarm'
import { useToast } from '../ToastContext'
import {
  countByFindingStatus,
  filterRiskProblems,
  groupStatus,
  severityDot,
  severityTone,
  type FindingFilter,
  type SeverityFilter,
} from './riskCenterModel'

const COPY = {
  ru: {
    title: 'Центр рисков',
    subtitle: 'Актуальные проблемы парка: антивирус, обновления Windows, диски и остальные правила',
    loading: 'Анализируем состояние парка…',
    health: 'Здоровье парка',
    healthHint: 'Чем выше, тем меньше подтверждённых рисков',
    critical: 'Критические',
    high: 'Высокий риск',
    medium: 'Требуют внимания',
    low: 'Низкий',
    healthy: 'Без заметных рисков',
    problems: 'Актуальные проблемы',
    problemsHint:
      'Сортировка по типу проблемы, не по компьютеру. Игнор действует на весь тип — новые ПК с той же проблемой тоже скрываются.',
    search: 'Поиск по проблеме или компьютеру',
    all: 'Все уровни',
    level: 'Уровень',
    noItems: 'По выбранному фильтру ничего не найдено',
    recommendation: 'Что сделать',
    score: 'вес',
    pcs: 'ПК',
    openFleet: 'Открыть парк',
    updated: 'Рассчитано',
    total: 'Всего ПК',
    antivirus: 'Антивирус подтверждён',
    antivirusAttention: 'Антивирус требует внимания',
    antivirusUnknown: 'Нет данных об антивирусе',
    history: 'История здоровья парка',
    historyHint: 'Снимки оценки. Подтверждённые и игнорируемые проблемы не снижают балл.',
    historyEmpty: 'История появится после нескольких расчётов.',
    historyScore: 'здоровье',
    openFindings: 'Открытые',
    acknowledged: 'Подтверждённые',
    ignored: 'Игнорируемые',
    acknowledge: 'Подтвердить проблему',
    ignore: 'Игнорировать проблему',
    reopen: 'Вернуть проблему',
    actionBusy: 'Сохраняем…',
    actionSaved: 'Статус проблемы обновлён',
    openComputer: 'Открыть карточку ПК',
    createTicket: 'Создать заявку',
    ticketBusy: 'Создаём заявку…',
    ticketDone: 'Заявка №{id} создана',
    ticketFailed: 'Не удалось создать заявку',
    showPcs: 'Показать компьютеры',
    hidePcs: 'Скрыть компьютеры',
    managedHint: 'Игнор относится к конкретной проблеме во всём парке, а не к одному ПК.',
  },
  en: {
    title: 'Risk center',
    subtitle: 'Live fleet problems: antivirus, Windows updates, disks, and the rest of the rules',
    loading: 'Analyzing fleet health…',
    health: 'Fleet health',
    healthHint: 'Higher means fewer confirmed risks',
    critical: 'Critical',
    high: 'High risk',
    medium: 'Needs attention',
    low: 'Low',
    healthy: 'No notable risks',
    problems: 'Current problems',
    problemsHint:
      'Grouped by problem type, not by computer. Ignoring a type hides it fleet-wide, including new PCs with the same issue.',
    search: 'Search problem or computer',
    all: 'All levels',
    level: 'Level',
    noItems: 'Nothing matches the selected filter',
    recommendation: 'Recommended action',
    score: 'weight',
    pcs: 'PCs',
    openFleet: 'Open fleet',
    updated: 'Calculated',
    total: 'Total computers',
    antivirus: 'Antivirus confirmed',
    antivirusAttention: 'Antivirus needs attention',
    antivirusUnknown: 'No antivirus data',
    history: 'Fleet health history',
    historyHint: 'Score snapshots. Acknowledged and ignored problems do not reduce the score.',
    historyEmpty: 'History will appear after a few calculations.',
    historyScore: 'health',
    openFindings: 'Open',
    acknowledged: 'Acknowledged',
    ignored: 'Ignored',
    acknowledge: 'Acknowledge problem',
    ignore: 'Ignore problem',
    reopen: 'Reopen problem',
    actionBusy: 'Saving…',
    actionSaved: 'Problem status updated',
    openComputer: 'Open computer card',
    createTicket: 'Create ticket',
    ticketBusy: 'Creating ticket…',
    ticketDone: 'Ticket #{id} created',
    ticketFailed: 'Could not create the ticket',
    showPcs: 'Show computers',
    hidePcs: 'Hide computers',
    managedHint: 'Ignore applies to this problem across the fleet, not to a single PC.',
  },
} as const

function RiskSkeleton({ text }: { text: string }) {
  return (
    <KitPage wide>
      <div role="status" aria-busy="true">
        <span className="sr-only">{text}</span>
        <Skeleton className="h-10 w-full rounded-[var(--radius-lg)]" />
        <Skeleton className="mt-3 h-24 rounded-[var(--radius-lg)]" />
        <Skeleton className="mt-3 h-64 rounded-[var(--radius-lg)]" />
      </div>
    </KitPage>
  )
}

function HistoryChart({ items, label }: { items: RiskHistoryPoint[]; label: string }) {
  if (items.length === 0) return null
  const width = 720
  const height = 128
  const padX = 8
  const padY = 10
  const maxScore = 100
  const xs = items.map((_, index) =>
    items.length === 1 ? width / 2 : padX + (index / (items.length - 1)) * (width - padX * 2),
  )
  const ys = items.map(
    (point) => height - padY - (Math.min(maxScore, Math.max(0, point.fleet_health_score)) / maxScore) * (height - padY * 2),
  )
  const line = xs.map((x, index) => `${x.toFixed(1)},${ys[index].toFixed(1)}`).join(' ')
  const area = `${padX},${height - padY} ${line} ${width - padX},${height - padY}`
  return (
    <svg viewBox={`0 0 ${width} ${height}`} className="h-32 w-full" aria-label={label} preserveAspectRatio="none">
      <defs>
        <linearGradient id="risk-health-fill" x1="0" x2="0" y1="0" y2="1">
          <stop offset="0%" stopColor="var(--color-primary)" stopOpacity="0.28" />
          <stop offset="100%" stopColor="var(--color-primary)" stopOpacity="0.02" />
        </linearGradient>
      </defs>
      <polygon points={area} fill="url(#risk-health-fill)" />
      <polyline
        points={line}
        fill="none"
        stroke="var(--color-primary)"
        strokeWidth="2.4"
        strokeLinejoin="round"
        strokeLinecap="round"
      />
    </svg>
  )
}

export function RiskCenterPage() {
  const { locale } = useLocale()
  const { user } = useAuth()
  const c = locale === 'ru' ? COPY.ru : COPY.en
  const toast = useToast()
  const cachedOverview = peekCache<RiskOverview>(RISK_OVERVIEW_KEY)
  const [overview, setOverview] = useState<RiskOverview | null>(cachedOverview ?? null)
  const [history, setHistory] = useState<RiskHistoryPoint[]>([])
  const [loading, setLoading] = useState(!cachedOverview)
  const [severity, setSeverity] = useState<SeverityFilter>('all')
  const [query, setQuery] = useState('')
  const [findingFilter, setFindingFilter] = useState<FindingFilter>('open')
  const [detailComputerId, setDetailComputerId] = useState<number | null>(null)
  const [actionId, setActionId] = useState<string | null>(null)
  const [expandedRule, setExpandedRule] = useState<string | null>(null)
  const canManage = Boolean(user?.is_superuser || user?.role === 'editor')
  const navigate = useNavigate()
  const [ticketId, setTicketId] = useState<string | null>(null)

  const loadOverview = useCallback(async () => {
    const [nextOverview, nextHistory] = await Promise.all([
      api.riskOverview(),
      api.riskHistory(90).catch(() => ({ items: [] as RiskHistoryPoint[] })),
    ])
    putCache(RISK_OVERVIEW_KEY, nextOverview)
    setOverview(nextOverview)
    setHistory(nextHistory.items)
  }, [])

  useEffect(() => {
    let cancelled = false
    if (!peekCache<RiskOverview>(RISK_OVERVIEW_KEY)) setLoading(true)
    void loadOverview()
      .catch((error) => {
        if (!cancelled) toast.error(error instanceof Error ? error.message : 'Risk analysis failed')
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [loadOverview, toast])

  const problemGroups = overview?.problem_groups ?? []

  const statusCounts = useMemo(() => countByFindingStatus(problemGroups), [problemGroups])

  const filteredProblems = useMemo(
    () => filterRiskProblems(problemGroups, { findingFilter, severity, query }),
    [findingFilter, problemGroups, query, severity],
  )

  async function createTicket(group: RiskProblemGroup) {
    if (!canManage || ticketId) return
    setTicketId(group.finding_id)
    const hosts = group.computers.slice(0, 12).map((pc) => pc.hostname).filter(Boolean)
    const extra = group.computers.length > hosts.length ? ` (+${group.computers.length - hosts.length})` : ''
    const priority = group.severity === 'critical' || group.severity === 'high' ? 'high' : group.severity === 'low' ? 'low' : 'normal'
    try {
      const row = await api.createServiceRequest({
        title: group.title.slice(0, 255),
        description: [group.description, group.recommendation, hosts.length ? `${c.pcs}: ${hosts.join(', ')}${extra}` : '']
          .filter(Boolean)
          .join('\n\n'),
        priority,
        status: 'open',
        computer_id: group.computers.length === 1 ? group.computers[0].id : null,
      })
      toast.ok(c.ticketDone.replace('{id}', String(row.id)))
      navigate(`/requests/database?edit=${row.id}`)
    } catch (error) {
      toast.error(error instanceof Error ? error.message : c.ticketFailed)
    } finally {
      setTicketId(null)
    }
  }

  async function applyProblemAction(group: RiskProblemGroup, status: FindingFilter) {
    if (!canManage) return
    setActionId(group.finding_id)
    try {
      await api.riskFindingAction({ finding_id: group.finding_id, status })
      await loadOverview()
      toast.ok(c.actionSaved)
    } catch (error) {
      toast.error(error instanceof Error ? error.message : 'Risk action failed')
    } finally {
      setActionId(null)
    }
  }

  if (loading) return <RiskSkeleton text={c.loading} />
  if (!overview) return null

  const antivirusPercent = overview.computers_total
    ? Math.round((overview.antivirus_protected / overview.computers_total) * 100)
    : 0
  const latestHistory = history.at(-1)
  const previousHistory = history.length > 1 ? history.at(-2) : undefined
  const healthDelta =
    latestHistory && previousHistory
      ? latestHistory.fleet_health_score - previousHistory.fleet_health_score
      : null

  return (
    <KitPage wide>
      <PageHeader title={c.title} subtitle={c.subtitle} />

      <KitPanel className="flex flex-col gap-3" padded>
        <div className="flex flex-wrap items-center gap-2">
          <input
            className="app-input min-w-[12rem] flex-1 !py-2 sm:max-w-xs"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder={c.search}
          />
          <select
            className="app-input app-select w-full sm:w-44 !py-2"
            value={severity}
            onChange={(event) => setSeverity(event.target.value as SeverityFilter)}
          >
            <option value="all">{c.all}</option>
            <option value="critical">{c.critical}</option>
            <option value="high">{c.high}</option>
            <option value="medium">{c.medium}</option>
            <option value="low">{c.low}</option>
          </select>
          <KitSegmented
            size="sm"
            tone="inverse"
            value={findingFilter}
            onChange={setFindingFilter}
            options={[
              { id: 'open', label: `${c.openFindings} · ${statusCounts.open}` },
              { id: 'acknowledged', label: `${c.acknowledged} · ${statusCounts.acknowledged}` },
              { id: 'ignored', label: `${c.ignored} · ${statusCounts.ignored}` },
            ]}
          />
          <Link to="/computers" className="ml-auto text-sm font-medium text-[var(--color-primary)] no-underline hover:underline">
            {c.openFleet}
          </Link>
        </div>

        <div className="flex flex-wrap gap-2">
          <KitStatChip
            label={c.health}
            value={
              healthDelta != null
                ? `${overview.fleet_health_score} (${healthDelta > 0 ? `+${healthDelta}` : healthDelta})`
                : overview.fleet_health_score
            }
            tone={overview.fleet_health_score >= 80 ? 'success' : overview.fleet_health_score >= 50 ? 'warning' : 'danger'}
          />
          <KitStatChip label={c.total} value={overview.computers_total} />
          <KitStatChip label={c.openFindings} value={statusCounts.open} tone={statusCounts.open > 0 ? 'danger' : 'success'} />
          <KitStatChip label={c.critical} value={overview.computers_critical} tone={overview.computers_critical > 0 ? 'danger' : 'neutral'} />
          <KitStatChip label={c.antivirus} value={`${antivirusPercent}%`} tone="info" />
          <KitStatChip label={c.healthy} value={overview.computers_healthy} tone="success" />
        </div>
        <p className="text-xs text-[var(--color-fg-subtle)]">
          {c.updated} · {new Date(overview.generated_at).toLocaleString()}
          {latestHistory ? ` · ${c.historyScore}: ${latestHistory.fleet_health_score}` : ''}
        </p>
      </KitPanel>

      <KitPanel padded>
        <h2 className="kit-section-title">{c.history}</h2>
        <p className="kit-section-desc">{c.historyHint}</p>
        <div className="mt-4">
          {history.length > 0 ? (
            <HistoryChart items={history} label={c.history} />
          ) : (
            <p className="text-sm text-[var(--color-fg-muted)]">{c.historyEmpty}</p>
          )}
        </div>
      </KitPanel>

      <KitPanel className="flex flex-col gap-3" padded>
        <div>
          <h2 className="kit-section-title">{c.problems}</h2>
          <p className="kit-section-desc">{c.problemsHint}</p>
        </div>
        <KitTableShell>
          <KitTable>
            <thead className="app-table-head">
              <tr>
                <th>{c.problems}</th>
                <th>{c.level}</th>
                <th>{c.pcs}</th>
                <th className="app-hide-xs">{c.recommendation}</th>
                <th className="app-table-actions">{c.createTicket}</th>
              </tr>
            </thead>
            <tbody>
              {filteredProblems.length === 0 ? (
                <tr>
                  <td colSpan={5} className="px-3 py-10 text-center text-[var(--color-fg-subtle)]">
                    {c.noItems}
                  </td>
                </tr>
              ) : (
                filteredProblems.map((group) => {
                  const expanded = expandedRule === group.rule
                  const level =
                    group.severity === 'critical'
                      ? c.critical
                      : group.severity === 'high'
                        ? c.high
                        : group.severity === 'medium'
                          ? c.medium
                          : c.low
                  return (
                    <Fragment key={group.rule}>
                      <tr>
                        <td className="app-table-sticky-col">
                          <button
                            type="button"
                            className="flex min-w-0 items-start gap-2 text-left"
                            onClick={() => setExpandedRule(expanded ? null : group.rule)}
                            aria-expanded={expanded}
                          >
                            <span className={`mt-1.5 h-2 w-2 shrink-0 rounded-full ${severityDot[group.severity]}`} />
                            <span className="min-w-0">
                              <span className="block font-semibold text-[var(--color-fg)]">{group.title}</span>
                              <span className="mt-0.5 block text-xs text-[var(--color-fg-muted)]">{group.description}</span>
                            </span>
                          </button>
                        </td>
                        <td>
                          <span className={`inline-flex rounded-full border px-2 py-0.5 text-[11px] font-semibold ${severityTone[group.severity]}`}>
                            {level}
                          </span>
                        </td>
                        <td className="tabular-nums">{group.affected_computers}</td>
                        <td className="app-hide-xs app-table-cell-muted max-w-[22rem]">
                          <span className="line-clamp-2">{group.recommendation}</span>
                        </td>
                        <td className="app-table-actions">
                          {canManage ? (
                            <div className="flex flex-wrap justify-end gap-1.5">
                              <button
                                type="button"
                                className="app-btn app-btn-primary app-btn--sm !min-h-8"
                                disabled={ticketId === group.finding_id || actionId === group.finding_id}
                                onClick={() => void createTicket(group)}
                              >
                                {ticketId === group.finding_id ? c.ticketBusy : c.createTicket}
                              </button>
                              {groupStatus(group) === 'open' ? (
                                <>
                                  <button
                                    type="button"
                                    className="app-btn app-btn-secondary app-btn--sm !min-h-8"
                                    disabled={actionId === group.finding_id}
                                    onClick={() => void applyProblemAction(group, 'acknowledged')}
                                  >
                                    {actionId === group.finding_id ? c.actionBusy : c.acknowledge}
                                  </button>
                                  <button
                                    type="button"
                                    className="app-btn app-btn-secondary app-btn--sm !min-h-8"
                                    disabled={actionId === group.finding_id}
                                    onClick={() => void applyProblemAction(group, 'ignored')}
                                  >
                                    {c.ignore}
                                  </button>
                                </>
                              ) : (
                                <button
                                  type="button"
                                  className="app-btn app-btn-secondary app-btn--sm !min-h-8"
                                  disabled={actionId === group.finding_id}
                                  onClick={() => void applyProblemAction(group, 'open')}
                                >
                                  {actionId === group.finding_id ? c.actionBusy : c.reopen}
                                </button>
                              )}
                            </div>
                          ) : null}
                        </td>
                      </tr>
                      {expanded ? (
                        <tr>
                          <td colSpan={5} className="bg-[var(--color-surface-muted)]/50">
                            <div className="grid gap-2 py-1 sm:grid-cols-2">
                              {group.computers.map((pc) => (
                                <button
                                  key={pc.finding_id}
                                  type="button"
                                  className="rounded-lg border border-[var(--color-border)] bg-[var(--color-surface)] px-3 py-2 text-left text-sm hover:bg-[var(--color-bg-muted)]/60"
                                  onClick={() => setDetailComputerId(pc.id)}
                                  title={c.openComputer}
                                >
                                  <div className="font-medium text-[var(--color-fg)]">{pc.hostname}</div>
                                  <div className="mt-0.5 text-xs text-[var(--color-fg-muted)]">
                                    {[pc.ip_address, pc.os_name, pc.evidence].filter(Boolean).join(' · ') || '—'}
                                  </div>
                                </button>
                              ))}
                            </div>
                          </td>
                        </tr>
                      ) : null}
                    </Fragment>
                  )
                })
              )}
            </tbody>
          </KitTable>
        </KitTableShell>
        <p className="text-xs text-[var(--color-fg-subtle)]">{c.managedHint}</p>
      </KitPanel>

      {detailComputerId != null ? (
        <ComputerDetailModal computerId={detailComputerId} onClose={() => setDetailComputerId(null)} />
      ) : null}
    </KitPage>
  )
}
