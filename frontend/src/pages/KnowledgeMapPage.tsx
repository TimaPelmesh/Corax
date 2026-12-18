import { useCallback, useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import {
  api,
  type ComputerMapItem,
  type NetworkDevice,
  type NetworkPrinter,
  type SoftwareCatalogRow,
  type WikiRagMapNode,
} from '../api'
import { PageHeader } from '../components/PageHeader'
import { StatusPill, type StatusPillTone } from '../components/ui/StatusPill'
import { useT } from '../i18n/LocaleContext'
import {
  BOARD_LANES,
  computerCards,
  filterCards,
  knowledgeCards,
  layoutGraph,
  networkCards,
  printerCards,
  softwareCards,
  type BoardCard,
  type BoardLane,
  type BoardStatus,
} from './knowledge-map/boardModel'

const PC_LIMIT = 240
const SOFTWARE_LIMIT = 60
const PRINTER_LIMIT = 160
const NETWORK_LIMIT = 80

type LaneFilter = 'all' | BoardLane

type LaneState = {
  cards: BoardCard[]
  error: boolean
  capped: boolean
  total?: number
}

const EMPTY_LANE: LaneState = { cards: [], error: false, capped: false }

function statusLabel(status: BoardStatus, t: ReturnType<typeof useT>, detail: string) {
  if (status === 'online') return t('knowledgeMap.statusOnline')
  if (status === 'offline') return t('knowledgeMap.statusOffline')
  if (status === 'catalog') return t('knowledgeMap.installs', { n: detail || '0' })
  if (status === 'up') return t('knowledgeMap.statusUp')
  if (status === 'warn') return t('knowledgeMap.statusWarn')
  if (status === 'down') return t('knowledgeMap.statusDown')
  if (status === 'indexed') return t('knowledgeMap.statusIndexed')
  if (status === 'pending') return t('knowledgeMap.statusPending')
  if (status === 'indexError') return t('knowledgeMap.statusIndexError')
  if (status === 'folder') return t('knowledgeMap.statusFolder')
  return t('knowledgeMap.statusUnknown')
}

function laneLabel(lane: BoardLane, t: ReturnType<typeof useT>) {
  if (lane === 'computers') return t('knowledgeMap.laneComputers')
  if (lane === 'software') return t('knowledgeMap.laneSoftware')
  if (lane === 'printers') return t('knowledgeMap.lanePrinters')
  if (lane === 'network') return t('knowledgeMap.laneNetwork')
  return t('knowledgeMap.laneKnowledge')
}

function askFor(card: BoardCard, t: ReturnType<typeof useT>) {
  const name = card.title
  if (card.lane === 'computers') return t('knowledgeMap.askPc', { name })
  if (card.lane === 'software') return t('knowledgeMap.askSoftware', { name })
  if (card.lane === 'printers') return t('knowledgeMap.askPrinter', { name })
  if (card.lane === 'network') return t('knowledgeMap.askNetwork', { name })
  if (card.status === 'folder') return t('knowledgeMap.askFolder', { name })
  return t('knowledgeMap.askDoc', { name })
}

function agentOutline(card: BoardCard, t: ReturnType<typeof useT>) {
  return [laneLabel(card.lane, t), card.title, card.detail, statusLabel(card.status, t, card.detail)]
    .filter(Boolean)
    .join(' | ')
}

export function KnowledgeMapPage({ embedded = false }: { embedded?: boolean }) {
  const t = useT()
  const [query, setQuery] = useState('')
  const [lane, setLane] = useState<LaneFilter>('all')
  const [loading, setLoading] = useState(true)
  const [reloadKey, setReloadKey] = useState(0)
  const [lanes, setLanes] = useState<Record<BoardLane, LaneState>>({
    computers: EMPTY_LANE,
    software: EMPTY_LANE,
    printers: EMPTY_LANE,
    network: EMPTY_LANE,
    knowledge: EMPTY_LANE,
  })
  const [wikiNodes, setWikiNodes] = useState<WikiRagMapNode[]>([])
  const [wikiTruncated, setWikiTruncated] = useState(false)
  const [wikiFailed, setWikiFailed] = useState(false)
  const [wikiFocus, setWikiFocus] = useState('root')
  const [selected, setSelected] = useState<BoardCard | null>(null)

  useEffect(() => {
    let dead = false
    setLoading(true)
    void Promise.allSettled([
      api.computers({ view: 'map', limit: PC_LIMIT, sort: 'host', sort_dir: 'asc' }),
      api.softwareCatalog(undefined, SOFTWARE_LIMIT),
      api.printers({ view: 'map', limit: PRINTER_LIMIT }),
      api.networkDevices({ limit: NETWORK_LIMIT, sync: false }),
      api.wikiRagMap(),
    ]).then((results) => {
      if (dead) return
      const [pcs, software, printers, network, wiki] = results
      const next: Record<BoardLane, LaneState> = {
        computers: EMPTY_LANE,
        software: EMPTY_LANE,
        printers: EMPTY_LANE,
        network: EMPTY_LANE,
        knowledge: EMPTY_LANE,
      }
      if (pcs.status === 'fulfilled') {
        const items = pcs.value.items as ComputerMapItem[]
        next.computers = {
          cards: computerCards(items),
          error: false,
          capped: items.length < pcs.value.total,
          total: pcs.value.total,
        }
      } else {
        next.computers = { ...EMPTY_LANE, error: true }
      }
      if (software.status === 'fulfilled') {
        const rows = software.value as SoftwareCatalogRow[]
        next.software = {
          cards: softwareCards(rows),
          error: false,
          capped: rows.length >= SOFTWARE_LIMIT,
        }
      } else {
        next.software = { ...EMPTY_LANE, error: true }
      }
      if (printers.status === 'fulfilled') {
        const rows = printers.value as NetworkPrinter[]
        next.printers = {
          cards: printerCards(rows),
          error: false,
          capped: rows.length >= PRINTER_LIMIT,
        }
      } else {
        next.printers = { ...EMPTY_LANE, error: true }
      }
      if (network.status === 'fulfilled') {
        const rows = network.value as NetworkDevice[]
        next.network = {
          cards: networkCards(rows),
          error: false,
          capped: rows.length >= NETWORK_LIMIT,
        }
      } else {
        next.network = { ...EMPTY_LANE, error: true }
      }
      if (wiki.status === 'fulfilled') {
        setWikiNodes(wiki.value.nodes)
        setWikiTruncated(wiki.value.truncated)
        setWikiFailed(false)
      } else {
        setWikiNodes([])
        setWikiTruncated(false)
        setWikiFailed(true)
      }
      setLanes(next)
      setLoading(false)
    })
    return () => {
      dead = true
    }
  }, [reloadKey])

  const knowledge = useMemo(
    () => ({
      cards: knowledgeCards(wikiNodes, wikiFocus, query),
      error: wikiFailed,
      capped: wikiTruncated,
    }),
    [query, wikiFailed, wikiFocus, wikiNodes, wikiTruncated],
  )

  const board = useMemo(() => {
    const merged = BOARD_LANES.flatMap((key) => (key === 'knowledge' ? knowledge.cards : lanes[key].cards))
    const matched = filterCards(merged, query)
    return lane === 'all' ? matched : matched.filter((card) => card.lane === lane)
  }, [knowledge.cards, lane, lanes, query])

  const wikiParent = wikiNodes.find((node) => node.id === wikiFocus)?.parent || null

  const openCard = useCallback((card: BoardCard) => {
    setSelected(card)
    if (card.drillId) {
      setWikiFocus(card.drillId)
      setQuery('')
    }
  }, [])

  const inspector = selected ? (
    <div className="flex min-h-0 flex-col gap-3">
      <div className="min-w-0">
        <p className="text-[11px] font-semibold text-[var(--color-fg-subtle)]">{laneLabel(selected.lane, t)}</p>
        <p className="mt-1 break-words text-sm font-semibold text-[var(--color-fg)]">{selected.title}</p>
        {selected.detail ? (
          <p className="mt-1 break-words text-xs text-[var(--color-fg-muted)]">{selected.detail}</p>
        ) : null}
        <div className="mt-2">
          <StatusPill tone={selected.tone as StatusPillTone}>
            {statusLabel(selected.status, t, selected.detail)}
          </StatusPill>
        </div>
      </div>
      <div>
        <p className="text-[11px] font-semibold text-[var(--color-fg-subtle)]">{t('knowledgeMap.agentLabel')}</p>
        <p className="mt-1 break-words font-mono text-[11px] leading-relaxed text-[var(--color-fg)]">
          {agentOutline(selected, t)}
        </p>
        <p className="mt-2 text-[11px] leading-relaxed text-[var(--color-fg-muted)]">{t('knowledgeMap.agentHint')}</p>
      </div>
      <div className="flex flex-wrap gap-2">
        {selected.href ? (
          <Link to={selected.href} className="app-btn app-btn-secondary">
            {t('knowledgeMap.openRecord')}
          </Link>
        ) : null}
        <Link
          to={`/knowledge-base/wikirag?ask=${encodeURIComponent(askFor(selected, t))}`}
          className="app-btn app-btn-primary"
        >
          {t('knowledgeMap.ask')}
        </Link>
      </div>
    </div>
  ) : (
    <p className="text-sm leading-relaxed text-[var(--color-fg-muted)]">{t('knowledgeMap.agentEmpty')}</p>
  )

  const graph = useMemo(() => layoutGraph(board, lane), [board, lane])
  const pointById = useMemo(() => new Map(graph.points.map((point) => [point.id, point])), [graph.points])

  return (
    <div className="flex h-full min-h-0 flex-1 flex-col overflow-hidden">
      {embedded ? <h1 className="sr-only">{t('knowledgeMap.title')}</h1> : <PageHeader title={t('knowledgeMap.title')} />}
      <section
        className={embedded ? 'flex min-h-0 flex-1 flex-col' : 'kit-shell flex min-h-0 flex-1 flex-col'}
        aria-label={t('knowledgeMap.title')}
      >
        <header className="kit-shell__header flex-wrap">
          <div
            className="grid grid-cols-3 overflow-hidden rounded-xl border border-[var(--color-border)] bg-[var(--color-surface)] sm:flex"
            role="group"
            aria-label={t('knowledgeMap.title')}
          >
            {(['all', ...BOARD_LANES] as LaneFilter[]).map((key) => {
              const on = lane === key
              const label = key === 'all' ? t('knowledgeMap.all') : laneLabel(key, t)
              return (
                <button
                  key={key}
                  type="button"
                  className={`inline-flex min-h-0 items-center justify-center px-2 py-1 text-[11px] font-medium transition ${
                    on
                      ? 'bg-[var(--color-primary-muted)] text-[var(--color-fg)]'
                      : 'text-[var(--color-fg-muted)] hover:bg-[var(--color-surface-muted)] hover:text-[var(--color-fg)]'
                  }`}
                  aria-pressed={on}
                  onClick={() => setLane(key)}
                >
                  {label}
                </button>
              )
            })}
          </div>
          <input
            className="app-input min-w-[12rem] flex-1"
            value={query}
            placeholder={t('knowledgeMap.searchPh')}
            aria-label={t('knowledgeMap.searchAria')}
            onChange={(event) => setQuery(event.target.value)}
          />
          <button
            type="button"
            className="app-btn app-btn-secondary"
            onClick={() => setReloadKey((value) => value + 1)}
          >
            {t('knowledgeMap.refresh')}
          </button>
        </header>
        <p className="shrink-0 border-b border-[var(--color-border)] px-3.5 py-2 text-xs leading-relaxed text-[var(--color-fg-muted)]">
          {t('knowledgeMap.hint')}
        </p>
        {selected ? (
          <div className="shrink-0 border-b border-[var(--color-border)] px-3.5 py-3 lg:hidden">{inspector}</div>
        ) : null}
        <div className="flex min-h-0 flex-1">
          <div className="relative min-w-0 flex-1">
            {loading ? (
              <p className="absolute left-3 top-3 text-xs text-[var(--color-fg-muted)]">{t('common.loading')}</p>
            ) : null}
            {wikiFocus !== 'root' ? (
              <button
                type="button"
                className="absolute left-3 top-3 z-10 text-[11px] font-semibold text-[var(--color-primary)]"
                onClick={() => setWikiFocus(wikiParent || 'root')}
              >
                {t('knowledgeMap.up')}
              </button>
            ) : null}
            <svg viewBox="0 0 1000 640" className="h-full w-full" role="img" aria-label={t('knowledgeMap.title')}>
              {graph.edges.map(([from, to]) => {
                const a = pointById.get(from)
                const b = pointById.get(to)
                if (!a || !b) return null
                return (
                  <line
                    key={`${from}-${to}`}
                    x1={a.x}
                    y1={a.y}
                    x2={b.x}
                    y2={b.y}
                    stroke="var(--color-border)"
                    strokeWidth={from === 'core' ? 1.6 : 1}
                  />
                )
              })}
              {graph.points.map((point) => {
                const card = point.cardId ? board.find((item) => item.id === point.cardId) : null
                const on = Boolean(card && selected?.id === card.id)
                const laneOn = point.role === 'lane' && point.lane != null && lane === point.lane
                const label =
                  point.role === 'lane' && point.lane
                    ? laneLabel(point.lane, t)
                    : point.role === 'core'
                      ? 'CORAX'
                      : point.label
                const short = label.length > 22 ? `${label.slice(0, 21)}…` : label
                const toneFill =
                  card?.tone === 'success'
                    ? 'var(--color-success-fg)'
                    : card?.tone === 'warning'
                      ? 'var(--color-warning-fg)'
                      : card?.tone === 'error'
                        ? 'var(--color-error-fg)'
                        : card?.tone === 'info'
                          ? 'var(--color-info-fg)'
                          : 'var(--color-fg-subtle)'
                const fill =
                  point.role === 'core' || laneOn || on
                    ? 'var(--color-primary)'
                    : point.role === 'lane'
                      ? 'var(--color-primary-muted)'
                      : 'var(--color-surface)'
                const stroke =
                  point.role === 'card' ? toneFill : on || point.role === 'lane' || point.role === 'core' ? 'var(--color-primary)' : 'var(--color-border)'
                const interactive = point.role === 'card' || point.role === 'lane'
                const activate = () => {
                  if (card) openCard(card)
                  else if (point.lane) setLane(lane === point.lane ? 'all' : point.lane)
                }
                return (
                  <g
                    key={point.id}
                    role={interactive ? 'button' : undefined}
                    tabIndex={interactive ? 0 : undefined}
                    style={{ cursor: interactive ? 'pointer' : undefined }}
                    onClick={interactive ? activate : undefined}
                    onKeyDown={
                      interactive
                        ? (event) => {
                            if (event.key !== 'Enter' && event.key !== ' ') return
                            event.preventDefault()
                            activate()
                          }
                        : undefined
                    }
                  >
                    <circle
                      cx={point.x}
                      cy={point.y}
                      r={on ? point.r + 3 : point.r}
                      fill={fill}
                      stroke={stroke}
                      strokeWidth={point.role === 'card' ? 2.4 : 1.4}
                    />
                    {point.role === 'core' ? (
                      <text
                        x={point.x}
                        y={point.y + 4}
                        textAnchor="middle"
                        fill="var(--color-on-primary)"
                        fontSize={11}
                        fontWeight={700}
                      >
                        CORAX
                      </text>
                    ) : null}
                    {point.role === 'lane' ? (
                      <text
                        x={point.x}
                        y={point.y + point.r + 16}
                        textAnchor="middle"
                        fill={laneOn ? 'var(--color-primary)' : 'var(--color-fg)'}
                        fontSize={12}
                        fontWeight={600}
                      >
                        {short}
                      </text>
                    ) : null}
                    {point.role === 'card' ? (
                      <text
                        x={point.x}
                        y={point.y - point.r - 6}
                        textAnchor="middle"
                        fill="var(--color-fg-muted)"
                        fontSize={10}
                      >
                        {short}
                      </text>
                    ) : null}
                    {card ? <title>{card.title}</title> : null}
                  </g>
                )
              })}
            </svg>
          </div>
          <aside className="hidden w-[20rem] shrink-0 overflow-y-auto border-l border-[var(--color-border)] px-4 py-3 lg:block">
            {inspector}
          </aside>
        </div>
      </section>
    </div>
  )
}
