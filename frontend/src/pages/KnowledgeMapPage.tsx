import { type DragEvent as ReactDragEvent, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { api, type WikiRagAtlas, type WikiRagMapLink, type WikiRagMapNode, type WikiRagPassage } from '../api'
import { WikiRagMarkdown } from '../components/wikirag/WikiRagMarkdown'
import { PageHeader } from '../components/PageHeader'
import { StatusPill, type StatusPillTone } from '../components/ui/StatusPill'
import { useT } from '../i18n/LocaleContext'
import { useToast } from '../ToastContext'
import { filesFromDrop, isFileDrag, isWikiFile, mapLimit, WIKI_DROP_ACCEPT } from './knowledge-map/dropFiles'
import { graphDocuments, graphLinks, linkedIds, type GraphDoc } from './knowledge-map/knowledgeGraph'
import { connector, fitBoxes, layoutPoster, type PosterBlock, type PosterLane } from './knowledge-map/posterLayout'

const ATLAS_ORDER = [
  'tickets',
  'departments',
  'hosts',
  'services',
  'network',
  'storage',
  'external',
  'changelog',
  'conflicts',
  'retired',
  'aliases',
]

type Camera = { x: number; y: number; k: number }

type Drag =
  | { kind: 'pan'; px: number; py: number; cx: number; cy: number }
  | { kind: 'node'; id: string; px: number; py: number; ox: number; oy: number }

function clip(text: string, limit: number) {
  const clean = text.trim()
  return clean.length > limit ? `${clean.slice(0, limit - 1)}…` : clean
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
  const [editing, setEditing] = useState(false)
  const [docKind, setDocKind] = useState('')
  const [truncatedDoc, setTruncatedDoc] = useState(false)
  const [passages, setPassages] = useState<WikiRagPassage[]>([])
  const [passagesCut, setPassagesCut] = useState(false)
  const [contentState, setContentState] = useState<'idle' | 'loading' | 'ready' | 'error'>('idle')
  const [saving, setSaving] = useState(false)
  const [savedMark, setSavedMark] = useState(false)
  const baseline = useRef('')
  const [hoverId, setHoverId] = useState<string | null>(null)
  const [size, setSize] = useState({ w: 0, h: 0 })
  const [blocks, setBlocks] = useState<PosterBlock[]>([])
  const [lanes, setLanes] = useState<PosterLane[]>([])
  const [camera, setCamera] = useState<Camera>({ x: 0, y: 0, k: 1 })
  const [atlas, setAtlas] = useState<WikiRagAtlas | null>(null)
  const [exporting, setExporting] = useState(false)
  const [dropOver, setDropOver] = useState(false)
  const [uploading, setUploading] = useState(0)
  const frameRef = useRef<HTMLDivElement>(null)
  const svgRef = useRef<SVGSVGElement>(null)
  const fileRef = useRef<HTMLInputElement>(null)
  const dragRef = useRef<Drag | null>(null)
  const libraryWasOpen = useRef(false)
  const polls = useRef(0)

  const load = useCallback(() => {
    setLoading(true)
    setFailed(false)
    void Promise.all([api.wikiRagMap(), api.wikiRagAtlas()])
      .then(([map, nextAtlas]) => {
        setNodes(map.nodes)
        setRawLinks(map.links ?? [])
        setTruncated(Boolean(map.truncated))
        setAtlas(nextAtlas)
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
  const infraNodes = useMemo(
    () => (atlas?.graph?.nodes ?? []).filter((node) => node.kind !== 'document'),
    [atlas],
  )
  const infraById = useMemo(() => new Map(infraNodes.map((node) => [node.id, node])), [infraNodes])
  const links = useMemo(() => {
    const base = graphLinks(rawLinks, docs)
    const ids = new Set([...docs.map((doc) => doc.id), ...infraNodes.map((node) => node.id)])
    const extra = (atlas?.graph?.edges ?? []).filter((edge) => ids.has(edge.source) && ids.has(edge.target))
    return [...base, ...extra]
  }, [atlas, docs, infraNodes, rawLinks])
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
    const extraIds = new Set(infraNodes.map((node) => node.id))
    const extraEdges = links.filter((edge) => extraIds.has(edge.source) || extraIds.has(edge.target))
    return { rows, edges: [...edges, ...extraEdges] }
  }, [docs, folder, infraNodes, links, showOrphans])

  const posterRows = useMemo(
    () => [
      ...visible.rows.map((doc) => ({ id: doc.id, group: doc.group })),
      ...infraNodes.map((node) => ({ id: node.id, group: node.group || node.section })),
    ],
    [infraNodes, visible.rows],
  )
  const laidOut = useMemo(
    () => layoutPoster(posterRows, [...groups, ...ATLAS_ORDER]),
    [groups, posterRows],
  )
  const fittedLayout = useRef<PosterBlock[] | null>(null)

  useEffect(() => {
    setBlocks(laidOut.blocks)
    setLanes(laidOut.lanes)
    fittedLayout.current = null
  }, [laidOut])

  useEffect(() => {
    if (size.w < 1 || size.h < 1 || fittedLayout.current === laidOut.blocks) return
    setCamera(fitBoxes([...laidOut.lanes, ...laidOut.blocks], size.w, size.h))
    fittedLayout.current = laidOut.blocks
  }, [laidOut, size.h, size.w])

  const pendingIndex = docs.some((doc) => doc.status === 'pending' || doc.status === 'indexing')
  useEffect(() => {
    if (!pendingIndex) {
      polls.current = 0
      return
    }
    const id = window.setInterval(() => {
      polls.current += 1
      if (polls.current > 30) return
      setReloadKey((value) => value + 1)
    }, 4000)
    return () => window.clearInterval(id)
  }, [pendingIndex])

  const byId = useMemo(() => new Map(docs.map((doc) => [doc.id, doc])), [docs])
  const blockById = useMemo(() => new Map(blocks.map((block) => [block.id, block])), [blocks])
  const root = nodes.find((node) => node.kind === 'root')
  const selected = selectedId ? byId.get(selectedId) ?? null : null
  const selectedNode = selectedId ? infraById.get(selectedId) ?? null : null
  const dirty = editable && body !== baseline.current

  useEffect(() => {
    const docId = selected?.documentId
    if (!docId) {
      setBody('')
      setEditable(false)
      setEditing(false)
      setDocKind('')
      setTruncatedDoc(false)
      setPassages([])
      setPassagesCut(false)
      setContentState('idle')
      return
    }
    let dead = false
    setContentState('loading')
    setEditing(false)
    setSavedMark(false)
    void api
      .wikiRagDocumentContent(docId)
      .then((doc) => {
        if (dead) return
        const text = doc.content || ''
        baseline.current = text
        setBody(text)
        setEditable(Boolean(doc.editable))
        setDocKind(doc.kind || '')
        setTruncatedDoc(Boolean(doc.truncated))
        setContentState('ready')
      })
      .catch(() => {
        if (!dead) setContentState('error')
      })
    void api
      .wikiRagDocumentPassages(docId)
      .then((page) => {
        if (dead) return
        setPassages(page.passages || [])
        setPassagesCut(Boolean(page.truncated))
      })
      .catch(() => {
        if (!dead) {
          setPassages([])
          setPassagesCut(false)
        }
      })
    return () => {
      dead = true
    }
  }, [selected?.documentId])
  const needle = query.trim().toLowerCase()
  const matches = useMemo(() => {
    if (!needle) return null
    const ids = visible.rows
      .filter((doc) => `${doc.label} ${doc.path}`.toLowerCase().includes(needle))
      .map((doc) => doc.id)
    for (const node of infraNodes) {
      if (`${node.title} ${node.detail} ${node.section}`.toLowerCase().includes(needle)) ids.push(node.id)
    }
    return new Set(ids)
  }, [infraNodes, needle, visible.rows])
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

  function groupLabel(group: string) {
    if (!group) return t('knowledgeMap.root')
    if ((ATLAS_ORDER as readonly string[]).includes(group)) {
      return t(`knowledgeMap.board.${group}` as 'knowledgeMap.board.hosts')
    }
    return group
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
    setSelectedId(doc.id)
    const next = new URLSearchParams(searchParams)
    next.set('pane', 'map')
    next.set('doc', String(doc.documentId))
    setSearchParams(next)
  }

  async function ingest(files: File[]) {
    const allowed = files.filter(isWikiFile)
    if (!allowed.length) {
      if (files.length) toast.error(t('knowledgeMap.skippedType'))
      return
    }
    setUploading(allowed.length)
    let done = 0
    try {
      await mapLimit(allowed, 4, async (file) => {
        const rel = ((file as File & { webkitRelativePath?: string }).webkitRelativePath || file.name).replace(/\\/g, '/')
        const path = folder ? `${folder}/${rel}` : rel
        await api.uploadWikiRagDocument(file, null, path)
        done += 1
      })
      toast.ok(t('knowledgeMap.uploadedQueued', { n: done }))
      setReloadKey((value) => value + 1)
    } catch (error) {
      toast.error(error instanceof Error ? error.message : t('knowledgeMap.uploadFailed'))
      if (done) setReloadKey((value) => value + 1)
    } finally {
      setUploading(0)
    }
  }

  function dragStaysInside(event: ReactDragEvent) {
    const next = event.relatedTarget
    return next instanceof Node && Boolean(frameRef.current?.contains(next))
  }

  function onCanvasDragEnter(event: ReactDragEvent) {
    if (!isFileDrag(event) || dragStaysInside(event)) return
    event.preventDefault()
    setDropOver(true)
  }

  function onCanvasDragOver(event: ReactDragEvent) {
    if (!isFileDrag(event)) return
    event.preventDefault()
    event.dataTransfer.dropEffect = 'copy'
  }

  function onCanvasDragLeave(event: ReactDragEvent) {
    if (!isFileDrag(event) || dragStaysInside(event)) return
    setDropOver(false)
  }

  async function onCanvasDrop(event: ReactDragEvent) {
    if (!isFileDrag(event)) return
    event.preventDefault()
    setDropOver(false)
    const files = await filesFromDrop(event.dataTransfer)
    await ingest(files)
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

  const inspector = selectedNode ? (
    <div className="flex h-full min-h-0 flex-col gap-3">
      <div>
        <h2 className="truncate text-sm font-semibold text-[var(--color-fg)]">{selectedNode.title}</h2>
        <p className="mt-1 text-xs text-[var(--color-fg-muted)]">{selectedNode.id}</p>
        <p className="mt-2 text-xs text-[var(--color-fg-muted)]">{selectedNode.detail}</p>
        {selectedNode.fields && Object.keys(selectedNode.fields).length ? (
          <ul className="mt-2 space-y-0.5">
            {Object.entries(selectedNode.fields).map(([key, value]) => (
              <li key={key} className="text-xs text-[var(--color-fg)]">
                <span className="text-[var(--color-fg-subtle)]">{key}: </span>
                {value}
              </li>
            ))}
          </ul>
        ) : null}
        {selectedNode.last_change ? <p className="mt-2 text-xs text-[var(--color-fg-muted)]">{selectedNode.last_change}</p> : null}
      </div>
      {selectedNode.doc_id ? (
        <button
          type="button"
          className="app-btn app-btn-secondary !min-h-8 !px-2.5 !py-1 text-xs"
          onClick={() => {
            const doc = docs.find((row) => row.documentId === selectedNode.doc_id)
            if (doc) openDocument(doc)
          }}
        >
          {t('knowledgeMap.openDoc')}
        </button>
      ) : null}
    </div>
  ) : selected ? (
    <div className="flex h-full min-h-0 flex-col gap-3">
      <div>
        <h2 className="truncate text-sm font-semibold text-[var(--color-fg)]">{selected.label}</h2>
        <p className="mt-1 break-all text-xs text-[var(--color-fg-muted)]">
          <span className="text-[var(--color-fg-subtle)]">{t('knowledgeMap.pathLabel')}: </span>
          {selected.path || selected.label}
        </p>
        <div className="mt-2 flex flex-wrap items-center gap-2">
          <StatusPill tone={statusOf(selected.status, t).tone}>{statusOf(selected.status, t).label}</StatusPill>
          <span className="text-[11px] tabular-nums text-[var(--color-fg-subtle)]">
            {t('knowledgeMap.chunksOnCard', { n: selected.chunkCount })}
          </span>
        </div>
        {selected.sections.length ? (
          <div>
            <h3 className="text-[11px] font-semibold uppercase tracking-wide text-[var(--color-fg-subtle)]">
              {t('knowledgeMap.sectionsLabel')}
            </h3>
            <ul className="mt-1 space-y-0.5">
              {selected.sections.map((section, index) => (
                <li key={`${section}-${index}`} className="truncate text-xs text-[var(--color-fg)]">
                  {section}
                </li>
              ))}
            </ul>
          </div>
        ) : null}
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
        <div className="flex items-center justify-between gap-2">
          <p className="text-[11px] font-semibold uppercase tracking-wide text-[var(--color-fg-subtle)]">
            {editing ? t('knowledgeMap.editorLabel') : t('knowledgeMap.reading')}
          </p>
          {editable && contentState === 'ready' ? (
            <button
              type="button"
              className="text-[11px] font-semibold text-[var(--color-primary)]"
              onClick={() => setEditing((value) => !value)}
            >
              {editing ? t('knowledgeMap.reading') : t('knowledgeMap.editNote')}
            </button>
          ) : null}
        </div>
        {contentState === 'loading' ? <p className="text-xs text-[var(--color-fg-muted)]">{t('common.loading')}</p> : null}
        {contentState === 'error' ? <p className="text-xs text-[var(--color-error-fg)]">{t('knowledgeMap.contentError')}</p> : null}
        {contentState === 'ready' ? (
          <div className="km-sheet flex min-h-0 flex-1 flex-col overflow-y-auto">
            {editing ? (
              <textarea
                className="km-sheet-edit min-h-48 flex-1"
                value={body}
                aria-label={t('knowledgeMap.editorLabel')}
                onChange={(event) => {
                  setBody(event.target.value)
                  setSavedMark(false)
                }}
              />
            ) : (
              <div className="km-sheet-read">
                {docKind === 'image' ? (
                  <p>{t('knowledgeMap.readOnly')}</p>
                ) : body.trim() ? (
                  <WikiRagMarkdown text={body} />
                ) : (
                  <p>{t('knowledgeMap.readOnly')}</p>
                )}
                {truncatedDoc ? <p className="km-passage-title mt-4">{t('knowledgeMap.truncatedFile')}</p> : null}
              </div>
            )}
            <p className="km-sheet-kicker">{t('knowledgeMap.passages')}</p>
            {passages.length === 0 ? (
              <p className="km-sheet-read !pt-2 text-[14px]">{t('knowledgeMap.passagesEmpty')}</p>
            ) : (
              passages.map((passage) => (
                <article key={passage.chunk_index} className="km-passage">
                  <h3 className="km-passage-title">
                    {passage.section || t('knowledgeMap.passageN', { n: passage.chunk_index + 1 })}
                  </h3>
                  <div className="km-sheet-read !p-0">
                    <WikiRagMarkdown text={passage.content} />
                  </div>
                </article>
              ))
            )}
            {passagesCut ? <p className="km-sheet-read !pt-2 text-[14px]">{t('knowledgeMap.passagesCut')}</p> : null}
          </div>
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
          <>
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
            {t('knowledgeMap.docsCount', { n: root?.docs ?? visible.rows.length })}
            {' · '}
            {t('knowledgeMap.posterReady', { n: root?.ready ?? 0 })}
            {' · '}
            {t('knowledgeMap.posterPending', { n: root?.pending ?? 0 })}
            {root?.error ? ` · ${t('knowledgeMap.posterError', { n: root.error })}` : ''}
          </span>
          <button type="button" className="app-btn app-btn-secondary !min-h-8 !px-2 !py-1 text-[11px]" onClick={() => zoomBy(1 / 1.15)}>
            {t('knowledgeMap.zoomOut')}
          </button>
          <button type="button" className="app-btn app-btn-secondary !min-h-8 !px-2 !py-1 text-[11px]" onClick={() => zoomBy(1.15)}>
            {t('knowledgeMap.zoomIn')}
          </button>
          <button type="button" className="app-btn app-btn-secondary !min-h-8 !px-2 !py-1 text-[11px]" onClick={() => setCamera(fitBoxes([...lanes, ...blocks], size.w, size.h))}>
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
          <input
            ref={fileRef}
            type="file"
            multiple
            accept={WIKI_DROP_ACCEPT}
            className="sr-only"
            aria-label={t('knowledgeMap.dropPick')}
            onChange={(event) => {
              const list = Array.from(event.target.files || [])
              event.target.value = ''
              void ingest(list)
            }}
          />
          <button
            type="button"
            className="app-btn app-btn-primary !min-h-8 !px-2.5 !py-1 text-[11px]"
            disabled={uploading > 0}
            onClick={() => fileRef.current?.click()}
          >
            {uploading > 0 ? t('knowledgeMap.uploading', { n: uploading }) : t('knowledgeMap.dropPick')}
          </button>
          {onOpenLibrary ? (
            <button type="button" className="app-btn app-btn-secondary !min-h-8 !px-2.5 !py-1 text-[11px]" onClick={onOpenLibrary}>
              {t('knowledgeMap.addDocs')}
            </button>
          ) : null}
          <button
            type="button"
            className="app-btn app-btn-secondary !min-h-8 !px-2.5 !py-1 text-[11px]"
            disabled={exporting}
            onClick={() => {
              setExporting(true)
              void api
                .wikiRagBoardRebuild()
                .then(() => api.wikiRagAtlas())
                .then(setAtlas)
                .catch(() => toast.error(t('knowledgeMap.loadError')))
                .finally(() => setExporting(false))
            }}
          >
            {exporting ? t('knowledgeMap.boardBusy') : t('knowledgeMap.boardRebuild')}
          </button>
          <button
            type="button"
            className="app-btn app-btn-secondary !min-h-8 !px-2.5 !py-1 text-[11px]"
            disabled={exporting}
            onClick={() => {
              setExporting(true)
              void api
                .exportWikiRagAtlas('md')
                .catch(() => toast.error(t('knowledgeMap.loadError')))
                .finally(() => setExporting(false))
            }}
          >
            {t('knowledgeMap.exportMd')}
          </button>
          <button
            type="button"
            className="app-btn app-btn-secondary !min-h-8 !px-2.5 !py-1 text-[11px]"
            disabled={exporting}
            onClick={() => {
              setExporting(true)
              void api
                .exportWikiRagAtlas('docx')
                .catch(() => toast.error(t('knowledgeMap.loadError')))
                .finally(() => setExporting(false))
            }}
          >
            {t('knowledgeMap.exportDocx')}
          </button>
          </>
        </header>
        <>
        <p className="shrink-0 border-b border-[var(--color-border)] px-3 py-1.5 text-[11px] leading-snug text-[var(--color-fg-muted)]">
          {t('knowledgeMap.hint')}
          {truncated ? ` ${t('knowledgeMap.truncatedWiki')}` : ''}
        </p>
        <div className="flex min-h-0 flex-1">
          <div
            ref={frameRef}
            className="relative min-w-0 flex-1 bg-[var(--color-bg)]"
            onDragEnter={onCanvasDragEnter}
            onDragOver={onCanvasDragOver}
            onDragLeave={onCanvasDragLeave}
            onDrop={(event) => void onCanvasDrop(event)}
            style={{
              backgroundImage:
                'radial-gradient(circle, color-mix(in srgb, var(--color-border-strong) 55%, transparent) 1px, transparent 1px)',
              backgroundSize: '22px 22px',
            }}
          >
            {loading ? (
              <p className="absolute left-3 top-3 z-10 text-xs text-[var(--color-fg-muted)]">{t('common.loading')}</p>
            ) : null}
            {failed ? (
              <p className="absolute left-3 top-3 z-10 text-xs text-[var(--color-error-fg)]">{t('knowledgeMap.loadError')}</p>
            ) : null}
            {!loading && !failed && docs.length === 0 && infraNodes.length === 0 && !dropOver ? (
              <div className="pointer-events-none absolute inset-0 z-10 flex flex-col items-center justify-center gap-2 px-6 text-center">
                <p className="max-w-sm text-sm text-[var(--color-fg-muted)]">{t('knowledgeMap.emptyLibrary')}</p>
                <p className="max-w-sm text-xs text-[var(--color-fg-subtle)]">{t('knowledgeMap.dropHint')}</p>
              </div>
            ) : null}
            {dropOver ? (
              <div className="pointer-events-none absolute inset-3 z-20 flex items-center justify-center rounded-2xl border border-[var(--color-primary)] bg-[var(--color-primary-muted)]">
                <p className="text-sm font-semibold text-[var(--color-fg)]">{t('knowledgeMap.dropActive')}</p>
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
                  const block = blockById.get(id)
                  if (!block) return
                  dragRef.current = { kind: 'node', id, px: event.clientX, py: event.clientY, ox: block.x, oy: block.y }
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
                setBlocks((prev) => prev.map((block) => (block.id === drag.id ? { ...block, x: drag.ox + dx, y: drag.oy + dy } : block)))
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
                {lanes.map((lane) => (
                  <g key={lane.id}>
                    <rect
                      x={lane.x}
                      y={lane.y}
                      width={lane.w}
                      height={lane.h}
                      rx={16}
                      fill="var(--color-surface-muted)"
                      stroke="var(--color-border)"
                    />
                    <text x={lane.x + 16} y={lane.y + 22} fill="var(--color-fg)" fontSize={12} fontWeight={600}>
                      {clip(groupLabel(lane.label), 22)}
                    </text>
                  </g>
                ))}
                {visible.edges.map((edge) => {
                  const a = blockById.get(edge.source)
                  const b = blockById.get(edge.target)
                  if (!a || !b) return null
                  const hot = highlight ? highlight.has(edge.source) && highlight.has(edge.target) : false
                  return (
                    <path
                      key={`${edge.source}-${edge.target}`}
                      d={connector(a, b)}
                      fill="none"
                      stroke={hot ? 'var(--color-primary)' : 'var(--color-border-strong)'}
                      strokeWidth={hot ? 1.6 : 1}
                      opacity={highlight && !hot ? 0.15 : 0.85}
                    />
                  )
                })}
                {blocks.map((block) => {
                  const doc = byId.get(block.id)
                  const node = infraById.get(block.id)
                  if (!doc && !node) return null
                  const on = selectedId === block.id
                  const hot = !highlight || highlight.has(block.id)
                  const title = doc ? doc.label : node?.title || block.id
                  const line2 = doc
                    ? `${statusOf(doc.status, t).label} · ${t('knowledgeMap.chunksOnCard', { n: doc.chunkCount })}`
                    : node?.status || ''
                  const line3 = doc ? doc.sections[0] || doc.path : node?.detail || ''
                  return (
                    <g
                      key={block.id}
                      data-node={block.id}
                      opacity={hot ? 1 : 0.2}
                      style={{ cursor: 'pointer' }}
                      onPointerEnter={() => setHoverId(block.id)}
                      onPointerLeave={() => setHoverId((current) => (current === block.id ? null : current))}
                    >
                      <rect
                        x={block.x}
                        y={block.y}
                        width={block.w}
                        height={block.h}
                        rx={12}
                        fill="var(--color-surface)"
                        stroke={on ? 'var(--color-primary)' : 'var(--color-border-strong)'}
                        strokeWidth={on ? 1.6 : 1}
                      />
                      <rect x={block.x} y={block.y + 10} width={3} height={block.h - 20} rx={1.5} fill="var(--color-primary)" />
                      <text x={block.x + 14} y={block.y + 22} fill="var(--color-fg)" fontSize={12} fontWeight={600}>
                        {clip(title, 22)}
                      </text>
                      <text x={block.x + 14} y={block.y + 40} fill="var(--color-fg-muted)" fontSize={10}>
                        {clip(line2, 30)}
                      </text>
                      <text x={block.x + 14} y={block.y + 56} fill="var(--color-fg-subtle)" fontSize={10}>
                        {clip(line3, 28)}
                      </text>
                      <title>{doc ? doc.path || doc.label : node?.detail || title}</title>
                    </g>
                  )
                })}
              </g>
            </svg>
          </div>
          <aside className="hidden min-h-0 w-[min(36rem,46%)] shrink-0 flex-col overflow-hidden border-l border-[var(--color-border)] bg-[var(--color-surface)] md:flex">
            <div className="flex min-h-0 flex-1 flex-col px-3 py-3">{inspector}</div>
          </aside>
        </div>
        {selected || selectedNode ? <div className="shrink-0 border-t border-[var(--color-border)] px-3 py-3 md:hidden">{inspector}</div> : null}
        </>
      </section>
    </div>
  )
}
