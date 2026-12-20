import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { api, type WikiRagMapLink, type WikiRagMapNode } from '../api'
import { PageHeader } from '../components/PageHeader'
import { StatusPill, type StatusPillTone } from '../components/ui/StatusPill'
import { useT } from '../i18n/LocaleContext'
import { useToast } from '../ToastContext'
import {
  graphDocuments,
  graphLinks,
  linkedIds,
  settleGraph,
  type GraphDoc,
  type GraphPoint,
} from './knowledge-map/knowledgeGraph'

const GROUP_COLORS = [
  'var(--color-primary)',
  'var(--color-info-fg)',
  'var(--color-success-fg)',
  'var(--color-warning-fg)',
]

type Camera = { x: number; y: number; k: number }

type Drag =
  | { kind: 'pan'; px: number; py: number; cx: number; cy: number }
  | { kind: 'node'; id: string; px: number; py: number; ox: number; oy: number }

function fitCamera(points: GraphPoint[], width: number, height: number): Camera {
  if (points.length === 0 || width < 1 || height < 1) return { x: 0, y: 0, k: 1 }
  const minX = Math.min(...points.map((point) => point.x))
  const maxX = Math.max(...points.map((point) => point.x))
  const minY = Math.min(...points.map((point) => point.y))
  const maxY = Math.max(...points.map((point) => point.y))
  const spanX = Math.max(48, maxX - minX)
  const spanY = Math.max(48, maxY - minY)
  const k = Math.min(1.7, Math.max(0.35, Math.min((width - 80) / spanX, (height - 80) / spanY)))
  return {
    k,
    x: width / 2 - ((minX + maxX) / 2) * k,
    y: height / 2 - ((minY + maxY) / 2) * k,
  }
}

function statusOf(status: string | null, t: ReturnType<typeof useT>) {
  if (status === 'ready') return { tone: 'success' as StatusPillTone, label: t('knowledgeMap.statusIndexed') }
  if (status === 'error') return { tone: 'error' as StatusPillTone, label: t('knowledgeMap.statusIndexError') }
  if (status === 'pending' || status === 'indexing') {
    return { tone: 'warning' as StatusPillTone, label: t('knowledgeMap.statusPending') }
  }
  return { tone: 'neutral' as StatusPillTone, label: t('knowledgeMap.statusUnknown') }
}

export function KnowledgeMapPage({
  embedded = false,
  libraryOpen = false,
  onOpenLibrary,
}: {
  embedded?: boolean
  libraryOpen?: boolean
  onOpenLibrary?: () => void
}) {
  const t = useT()
  const toast = useToast()
  const [searchParams, setSearchParams] = useSearchParams()
  const [nodes, setNodes] = useState<WikiRagMapNode[]>([])
  const [rawLinks, setRawLinks] = useState<WikiRagMapLink[]>([])
  const [truncated, setTruncated] = useState(false)
  const [loading, setLoading] = useState(true)
  const [failed, setFailed] = useState(false)
  const [reloadKey, setReloadKey] = useState(0)
  const [query, setQuery] = useState('')
  const [folder, setFolder] = useState<string | null>(null)
  const [showOrphans, setShowOrphans] = useState(true)
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [noteName, setNoteName] = useState('')
  const [creating, setCreating] = useState(false)
  const [body, setBody] = useState('')
  const [editable, setEditable] = useState(false)
  const [contentState, setContentState] = useState<'idle' | 'loading' | 'ready' | 'error'>('idle')
  const [saving, setSaving] = useState(false)
  const [savedMark, setSavedMark] = useState(false)
  const baseline = useRef('')
  const [hoverId, setHoverId] = useState<string | null>(null)
  const [size, setSize] = useState({ w: 0, h: 0 })
  const [points, setPoints] = useState<GraphPoint[]>([])
  const [camera, setCamera] = useState<Camera>({ x: 0, y: 0, k: 1 })
  const frameRef = useRef<HTMLDivElement>(null)
  const svgRef = useRef<SVGSVGElement>(null)
  const dragRef = useRef<Drag | null>(null)
  const libraryWasOpen = useRef(false)

  const load = useCallback(() => {
    setLoading(true)
    setFailed(false)
    void api
      .wikiRagMap()
      .then((map) => {
        setNodes(map.nodes)
        setRawLinks(map.links ?? [])
        setTruncated(Boolean(map.truncated))
      })
      .catch(() => setFailed(true))
      .finally(() => setLoading(false))
  }, [])

  useEffect(() => {
    load()
  }, [load, reloadKey])

  useEffect(() => {
    if (libraryWasOpen.current && !libraryOpen) setReloadKey((value) => value + 1)
    libraryWasOpen.current = libraryOpen
  }, [libraryOpen])

  useEffect(() => {
    const el = frameRef.current
    if (!el) return
    const apply = () => setSize({ w: el.clientWidth, h: el.clientHeight })
    apply()
    const observer = new ResizeObserver(apply)
    observer.observe(el)
    return () => observer.disconnect()
  }, [])

  const docs = useMemo(() => graphDocuments(nodes), [nodes])
  const links = useMemo(() => graphLinks(rawLinks, docs), [docs, rawLinks])
  const groups = useMemo(() => [...new Set(docs.map((doc) => doc.group))].sort(), [docs])

  const visible = useMemo(() => {
    let rows = folder === null ? docs : docs.filter((doc) => doc.group === folder)
    const ids = new Set(rows.map((doc) => doc.id))
    let edges = links.filter((link) => ids.has(link.source) && ids.has(link.target))
    if (!showOrphans) {
      const tied = new Set<string>()
      for (const edge of edges) {
        tied.add(edge.source)
        tied.add(edge.target)
      }
      rows = rows.filter((doc) => tied.has(doc.id))
      const keep = new Set(rows.map((doc) => doc.id))
      edges = edges.filter((edge) => keep.has(edge.source) && keep.has(edge.target))
    }
    return { rows, edges }
  }, [docs, folder, links, showOrphans])

  const laidOut = useMemo(() => settleGraph(visible.rows, visible.edges, 1200, 800), [visible.edges, visible.rows])
  const fittedLayout = useRef<GraphPoint[] | null>(null)

  useEffect(() => {
    setPoints(laidOut)
    fittedLayout.current = null
  }, [laidOut])

  useEffect(() => {
    if (size.w < 1 || size.h < 1 || fittedLayout.current === laidOut) return
    setCamera(fitCamera(laidOut, size.w, size.h))
    fittedLayout.current = laidOut
  }, [laidOut, size.h, size.w])

  const byId = useMemo(() => new Map(docs.map((doc) => [doc.id, doc])), [docs])
  const pointById = useMemo(() => new Map(points.map((point) => [point.id, point])), [points])
  const selected = selectedId ? byId.get(selectedId) ?? null : null
  const dirty = editable && body !== baseline.current

  useEffect(() => {
    const docId = selected?.documentId
    if (!docId) {
      setBody('')
      setEditable(false)
      setContentState('idle')
      return
    }
    let dead = false
    setContentState('loading')
    setSavedMark(false)
    void api
      .wikiRagDocumentContent(docId)
      .then((doc) => {
        if (dead) return
        const text = doc.content || ''
        baseline.current = text
        setBody(text)
        setEditable(Boolean(doc.editable))
        setContentState('ready')
      })
      .catch(() => {
        if (!dead) setContentState('error')
      })
    return () => {
      dead = true
    }
  }, [selected?.documentId])
  const needle = query.trim().toLowerCase()
  const matches = useMemo(() => {
    if (!needle) return null
    return new Set(
      visible.rows
        .filter((doc) => `${doc.label} ${doc.path}`.toLowerCase().includes(needle))
        .map((doc) => doc.id),
    )
  }, [needle, visible.rows])
  const focusId = hoverId || selectedId
  const highlight = focusId ? linkedIds(focusId, links) : matches

  useEffect(() => {
    const svg = svgRef.current
    if (!svg) return
    const onWheel = (event: WheelEvent) => {
      event.preventDefault()
      const rect = svg.getBoundingClientRect()
      const mx = event.clientX - rect.left
      const my = event.clientY - rect.top
      setCamera((cam) => {
        const next = Math.min(3.2, Math.max(0.28, cam.k * (event.deltaY < 0 ? 1.1 : 0.9)))
        const wx = (mx - cam.x) / cam.k
        const wy = (my - cam.y) / cam.k
        return { k: next, x: mx - wx * next, y: my - wy * next }
      })
    }
    svg.addEventListener('wheel', onWheel, { passive: false })
    return () => svg.removeEventListener('wheel', onWheel)
  }, [])

  function colorFor(group: string) {
    const index = Math.max(0, groups.indexOf(group))
    return GROUP_COLORS[index % GROUP_COLORS.length]
  }

  function groupLabel(group: string) {
    return group || t('knowledgeMap.root')
  }

  async function saveNote() {
    if (!selected || !editable || saving || !dirty) return
    setSaving(true)
    try {
      const doc = await api.saveWikiRagDocumentContent(selected.documentId, body)
      const text = doc.content || body
      baseline.current = text
      setBody(text)
      setSavedMark(true)
      setReloadKey((value) => value + 1)
      toast.ok(t('knowledgeMap.savedIndex'))
    } catch (error) {
      toast.error(error instanceof Error ? error.message : t('common.error'))
    } finally {
      setSaving(false)
    }
  }

  async function createNote() {
    const raw = noteName.trim().replace(/[\\/]/g, '')
    if (!raw || creating) return
    const filename = raw.toLowerCase().endsWith('.md') ? raw : `${raw}.md`
    const rel = folder ? `${folder}/${filename}` : filename
    setCreating(true)
    try {
      const row = await api.uploadWikiRagDocument(
        new File([`# ${raw}\n\n`], filename, { type: 'text/markdown' }),
        null,
        rel,
      )
      setNoteName('')
      setSelectedId(`d:${row.id}`)
      setReloadKey((value) => value + 1)
    } catch (error) {
      toast.error(error instanceof Error ? error.message : t('common.error'))
    } finally {
      setCreating(false)
    }
  }

  function openDocument(doc: GraphDoc) {
    const next = new URLSearchParams(searchParams)
    next.set('pane', 'map')
    next.set('doc', String(doc.documentId))
    setSearchParams(next)
  }

  function zoomBy(factor: number) {
    setCamera((cam) => {
      const next = Math.min(3.2, Math.max(0.28, cam.k * factor))
      const mx = size.w / 2
      const my = size.h / 2
      const wx = (mx - cam.x) / cam.k
      const wy = (my - cam.y) / cam.k
      return { k: next, x: mx - wx * next, y: my - wy * next }
    })
  }

  const outgoing = selected ? links.filter((link) => link.source === selected.id) : []
  const incoming = selected ? links.filter((link) => link.target === selected.id) : []

  const inspector = selected ? (
    <div className="flex h-full min-h-0 flex-col gap-3">
      <div>
        <h2 className="truncate text-sm font-semibold text-[var(--color-fg)]">{selected.label}</h2>
        <p className="mt-1 break-all text-xs text-[var(--color-fg-muted)]">
          <span className="text-[var(--color-fg-subtle)]">{t('knowledgeMap.pathLabel')}: </span>
          {selected.path || selected.label}
        </p>
        <div className="mt-2">
          <StatusPill tone={statusOf(selected.status, t).tone}>{statusOf(selected.status, t).label}</StatusPill>
        </div>
      </div>
      <div className="max-h-28 shrink-0 space-y-2 overflow-y-auto">
        <div>
          <h3 className="text-[11px] font-semibold uppercase tracking-wide text-[var(--color-fg-subtle)]">
            {t('knowledgeMap.linksOut')}
          </h3>
          {outgoing.length === 0 ? (
            <p className="mt-1 text-xs text-[var(--color-fg-muted)]">
              {selected.status === 'ready' ? t('knowledgeMap.noLinks') : t('knowledgeMap.linksAfterIndex')}
            </p>
          ) : (
            <ul className="mt-1 space-y-1">
              {outgoing.map((link) => {
                const doc = byId.get(link.target)
                if (!doc) return null
                return (
                  <li key={`${link.source}-${link.target}`}>
                    <button type="button" className="truncate text-xs font-medium text-[var(--color-primary)]" onClick={() => setSelectedId(doc.id)}>
                      {doc.label}
                    </button>
                  </li>
                )
              })}
            </ul>
          )}
        </div>
        <div>
          <h3 className="text-[11px] font-semibold uppercase tracking-wide text-[var(--color-fg-subtle)]">
            {t('knowledgeMap.linksIn')}
          </h3>
          {incoming.length === 0 ? (
            <p className="mt-1 text-xs text-[var(--color-fg-muted)]">{t('knowledgeMap.noLinks')}</p>
          ) : (
            <ul className="mt-1 space-y-1">
              {incoming.map((link) => {
                const doc = byId.get(link.source)
                if (!doc) return null
                return (
                  <li key={`${link.source}-${link.target}-in`}>
                    <button type="button" className="truncate text-xs font-medium text-[var(--color-primary)]" onClick={() => setSelectedId(doc.id)}>
                      {doc.label}
                    </button>
                  </li>
                )
              })}
            </ul>
          )}
        </div>
      </div>
      <div className="flex min-h-0 flex-1 flex-col gap-2">
        <p className="text-[11px] font-semibold uppercase tracking-wide text-[var(--color-fg-subtle)]">
          {t('knowledgeMap.editorLabel')}
        </p>
        {contentState === 'loading' ? <p className="text-xs text-[var(--color-fg-muted)]">{t('common.loading')}</p> : null}
        {contentState === 'error' ? <p className="text-xs text-[var(--color-error-fg)]">{t('knowledgeMap.contentError')}</p> : null}
        {contentState === 'ready' ? (
          <textarea
            className="app-input min-h-40 w-full flex-1 resize-none font-mono text-xs leading-relaxed"
            value={body}
            readOnly={!editable}
            aria-label={t('knowledgeMap.editorLabel')}
            onChange={(event) => {
              setBody(event.target.value)
              setSavedMark(false)
            }}
          />
        ) : null}
        {contentState === 'ready' && !editable ? (
          <p className="text-[11px] text-[var(--color-fg-muted)]">{t('knowledgeMap.readOnly')}</p>
        ) : null}
        {savedMark ? <p className="text-[11px] text-[var(--color-fg-muted)]">{t('knowledgeMap.savedIndex')}</p> : null}
      </div>
      <div className="flex flex-wrap gap-2">
        {editable ? (
          <button
            type="button"
            className="app-btn app-btn-primary !min-h-8 !px-2.5 !py-1 text-xs"
            disabled={!dirty || saving}
            onClick={() => void saveNote()}
          >
            {saving ? t('common.saving') : t('common.save')}
          </button>
        ) : null}
        <button type="button" className="app-btn app-btn-secondary !min-h-8 !px-2.5 !py-1 text-xs" onClick={() => openDocument(selected)}>
          {t('knowledgeMap.openDoc')}
        </button>
        <Link
          className="app-btn app-btn-secondary !min-h-8 !px-2.5 !py-1 text-xs"
          to={`/knowledge-base/wikirag?ask=${encodeURIComponent(t('knowledgeMap.askDoc', { name: selected.label }))}`}
        >
          {t('knowledgeMap.ask')}
        </Link>
      </div>
    </div>
  ) : (
    <p className="text-xs leading-relaxed text-[var(--color-fg-muted)]">{t('knowledgeMap.pickDoc')}</p>
  )

  return (
    <div className="flex h-full min-h-0 flex-1 flex-col overflow-hidden">
      {embedded ? <h1 className="sr-only">{t('knowledgeMap.title')}</h1> : <PageHeader title={t('knowledgeMap.title')} />}
      <section className="flex min-h-0 flex-1 flex-col" aria-label={t('knowledgeMap.title')}>
        <header className="flex shrink-0 flex-wrap items-center gap-2 border-b border-[var(--color-border)] px-3 py-1.5">
          <input
            className="app-input min-w-[10rem] flex-1 !min-h-8 text-xs"
            value={query}
            placeholder={t('knowledgeMap.searchPh')}
            aria-label={t('knowledgeMap.searchAria')}
            onChange={(event) => setQuery(event.target.value)}
          />
          <select
            className="app-input w-auto !min-h-8 max-w-[12rem] text-xs"
            value={folder === null ? '__all' : folder === '' ? '__root' : folder}
            aria-label={t('knowledgeMap.folderAll')}
            onChange={(event) => {
              const value = event.target.value
              setFolder(value === '__all' ? null : value === '__root' ? '' : value)
            }}
          >
            <option value="__all">{t('knowledgeMap.folderAll')}</option>
            {groups.map((group) => (
              <option key={group || '__root'} value={group || '__root'}>
                {groupLabel(group)}
              </option>
            ))}
          </select>
          <label className="inline-flex items-center gap-1.5 text-[11px] font-medium text-[var(--color-fg-muted)]">
            <input
              type="checkbox"
              checked={showOrphans}
              onChange={(event) => setShowOrphans(event.target.checked)}
            />
            {t('knowledgeMap.orphans')}
          </label>
          <span className="text-[11px] tabular-nums text-[var(--color-fg-subtle)]">
            {t('knowledgeMap.docsCount', { n: visible.rows.length })} · {t('knowledgeMap.linksCount', { n: visible.edges.length })}
          </span>
          <button type="button" className="app-btn app-btn-secondary !min-h-8 !px-2 !py-1 text-[11px]" onClick={() => zoomBy(1 / 1.15)}>
            {t('knowledgeMap.zoomOut')}
          </button>
          <button type="button" className="app-btn app-btn-secondary !min-h-8 !px-2 !py-1 text-[11px]" onClick={() => zoomBy(1.15)}>
            {t('knowledgeMap.zoomIn')}
          </button>
          <button type="button" className="app-btn app-btn-secondary !min-h-8 !px-2 !py-1 text-[11px]" onClick={() => setCamera(fitCamera(points, size.w, size.h))}>
            {t('knowledgeMap.fit')}
          </button>
          <button type="button" className="app-btn app-btn-secondary !min-h-8 !px-2 !py-1 text-[11px]" onClick={() => setReloadKey((value) => value + 1)}>
            {t('knowledgeMap.refresh')}
          </button>
          <form
            className="flex items-center gap-1"
            onSubmit={(event) => {
              event.preventDefault()
              void createNote()
            }}
          >
            <input
              className="app-input w-36 !min-h-8 text-xs"
              value={noteName}
              placeholder={t('knowledgeMap.newNotePh')}
              aria-label={t('knowledgeMap.newNote')}
              onChange={(event) => setNoteName(event.target.value)}
            />
            <button type="submit" className="app-btn app-btn-primary !min-h-8 !px-2.5 !py-1 text-[11px]" disabled={creating || !noteName.trim()}>
              {t('knowledgeMap.createNote')}
            </button>
          </form>
          {onOpenLibrary ? (
            <button type="button" className="app-btn app-btn-secondary !min-h-8 !px-2.5 !py-1 text-[11px]" onClick={onOpenLibrary}>
              {t('knowledgeMap.addDocs')}
            </button>
          ) : null}
        </header>
        <p className="shrink-0 border-b border-[var(--color-border)] px-3 py-1.5 text-[11px] leading-snug text-[var(--color-fg-muted)]">
          {t('knowledgeMap.hint')}
          {truncated ? ` ${t('knowledgeMap.truncatedWiki')}` : ''}
        </p>
        <div className="flex min-h-0 flex-1">
          <div
            ref={frameRef}
            className="relative min-w-0 flex-1 bg-[var(--color-bg)]"
            style={{
              backgroundImage:
                'radial-gradient(circle, color-mix(in srgb, var(--color-border-strong) 75%, transparent) 1px, transparent 1px)',
              backgroundSize: '22px 22px',
            }}
          >
            {loading ? (
              <p className="absolute left-3 top-3 z-10 text-xs text-[var(--color-fg-muted)]">{t('common.loading')}</p>
            ) : null}
            {failed ? (
              <p className="absolute left-3 top-3 z-10 text-xs text-[var(--color-error-fg)]">{t('knowledgeMap.loadError')}</p>
            ) : null}
            {!loading && !failed && docs.length === 0 ? (
              <div className="absolute inset-0 z-10 flex flex-col items-center justify-center gap-3 px-6 text-center">
                <p className="max-w-sm text-sm text-[var(--color-fg-muted)]">{t('knowledgeMap.emptyLibrary')}</p>
                {onOpenLibrary ? (
                  <button type="button" className="app-btn app-btn-primary" onClick={onOpenLibrary}>
                    {t('knowledgeMap.addDocs')}
                  </button>
                ) : null}
              </div>
            ) : null}
            {!loading && docs.length > 0 && needle && matches && matches.size === 0 ? (
              <p className="absolute left-3 top-3 z-10 text-xs text-[var(--color-fg-muted)]">{t('knowledgeMap.filteredEmpty')}</p>
            ) : null}
            <svg
              ref={svgRef}
              className="h-full w-full touch-none"
              role="img"
              aria-label={t('knowledgeMap.title')}
              onPointerDown={(event) => {
                const node = (event.target as Element).closest('[data-node]')
                const id = node?.getAttribute('data-node')
                if (id) {
                  const point = pointById.get(id)
                  if (!point) return
                  dragRef.current = { kind: 'node', id, px: event.clientX, py: event.clientY, ox: point.x, oy: point.y }
                  setSelectedId(id)
                } else {
                  dragRef.current = { kind: 'pan', px: event.clientX, py: event.clientY, cx: camera.x, cy: camera.y }
                  setHoverId(null)
                }
                event.currentTarget.setPointerCapture(event.pointerId)
              }}
              onPointerMove={(event) => {
                const drag = dragRef.current
                if (!drag) return
                if (drag.kind === 'pan') {
                  setCamera((cam) => ({
                    ...cam,
                    x: drag.cx + event.clientX - drag.px,
                    y: drag.cy + event.clientY - drag.py,
                  }))
                  return
                }
                const dx = (event.clientX - drag.px) / camera.k
                const dy = (event.clientY - drag.py) / camera.k
                setPoints((prev) => prev.map((point) => (point.id === drag.id ? { ...point, x: drag.ox + dx, y: drag.oy + dy } : point)))
              }}
              onPointerUp={() => {
                dragRef.current = null
              }}
              onDoubleClick={(event) => {
                const id = (event.target as Element).closest('[data-node]')?.getAttribute('data-node')
                const doc = id ? byId.get(id) : null
                if (doc) openDocument(doc)
              }}
            >
              <g transform={`translate(${camera.x} ${camera.y}) scale(${camera.k})`}>
                {visible.edges.map((edge) => {
                  const a = pointById.get(edge.source)
                  const b = pointById.get(edge.target)
                  if (!a || !b) return null
                  const hot = highlight ? highlight.has(edge.source) && highlight.has(edge.target) : false
                  return (
                    <line
                      key={`${edge.source}-${edge.target}`}
                      x1={a.x}
                      y1={a.y}
                      x2={b.x}
                      y2={b.y}
                      stroke={hot ? 'var(--color-primary)' : 'var(--color-border)'}
                      strokeWidth={hot ? 1.6 : 1}
                      opacity={highlight && !hot ? 0.2 : 0.9}
                    />
                  )
                })}
                {points.map((point) => {
                  const doc = byId.get(point.id)
                  if (!doc) return null
                  const on = selectedId === point.id
                  const hot = !highlight || highlight.has(point.id)
                  const showLabel = points.length <= 36 || camera.k >= 1.15 || on || hoverId === point.id || (matches?.has(point.id) ?? false)
                  return (
                    <g
                      key={point.id}
                      data-node={point.id}
                      opacity={hot ? 1 : 0.16}
                      style={{ cursor: 'pointer' }}
                      onPointerEnter={() => setHoverId(point.id)}
                      onPointerLeave={() => setHoverId((current) => (current === point.id ? null : current))}
                    >
                      <circle
                        cx={point.x}
                        cy={point.y}
                        r={on ? point.r + 2 : point.r}
                        fill={colorFor(doc.group)}
                        stroke={on ? 'var(--color-fg)' : 'var(--color-surface)'}
                        strokeWidth={on ? 1.6 : 1}
                      />
                      {showLabel ? (
                        <text
                          x={point.x + point.r + 4}
                          y={point.y + 3}
                          fill="var(--color-fg)"
                          fontSize={11}
                          style={{ pointerEvents: 'none' }}
                        >
                          {doc.label.length > 28 ? `${doc.label.slice(0, 27)}…` : doc.label}
                        </text>
                      ) : null}
                      <title>{doc.path || doc.label}</title>
                    </g>
                  )
                })}
              </g>
            </svg>
          </div>
          <aside className="hidden min-h-0 w-[min(26rem,40%)] shrink-0 flex-col overflow-hidden border-l border-[var(--color-border)] bg-[var(--color-surface)] md:flex">
            <div className="flex min-h-0 flex-1 flex-col px-3 py-3">{inspector}</div>
          </aside>
        </div>
        {selected ? <div className="shrink-0 border-t border-[var(--color-border)] px-3 py-3 md:hidden">{inspector}</div> : null}
      </section>
    </div>
  )
}
