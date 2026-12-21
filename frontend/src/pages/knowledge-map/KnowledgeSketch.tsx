import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { api, type WikiRagSketch, type WikiRagSketchBlock } from '../../api'
import { useT } from '../../i18n/LocaleContext'
import { useToast } from '../../ToastContext'
import { loadWikiRagLmSettings } from '../../lib/wikiragLmSettings'
import { connector, fitBoxes, layoutPoster, type PosterBlock } from './posterLayout'

const LANE_ORDER = ['servers', 'network', 'printers', 'computers', 'services'] as const

type Camera = { x: number; y: number; k: number }

const EMPTY: WikiRagSketch = { title: '', note: '', blocks: [], links: [] }

export function KnowledgeSketch() {
  const t = useT()
  const toast = useToast()
  const [board, setBoard] = useState<WikiRagSketch>(EMPTY)
  const [busy, setBusy] = useState(false)
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [size, setSize] = useState({ w: 0, h: 0 })
  const [camera, setCamera] = useState<Camera>({ x: 40, y: 40, k: 1 })
  const frameRef = useRef<HTMLDivElement>(null)
  const drag = useRef<{ px: number; py: number; cx: number; cy: number } | null>(null)

  const laneLabel = useCallback(
    (lane: string) => {
      if (lane === 'servers') return t('knowledgeMap.laneServers')
      if (lane === 'network') return t('knowledgeMap.laneNetwork')
      if (lane === 'printers') return t('knowledgeMap.lanePrinters')
      if (lane === 'computers') return t('knowledgeMap.laneComputers')
      return t('knowledgeMap.laneServices')
    },
    [t],
  )

  const load = useCallback(() => {
    void api
      .wikiRagSketch()
      .then((next) => setBoard(next))
      .catch(() => toast.error(t('knowledgeMap.loadError')))
  }, [t, toast])

  useEffect(() => {
    load()
  }, [load])

  useEffect(() => {
    const el = frameRef.current
    if (!el) return
    const apply = () => setSize({ w: el.clientWidth, h: el.clientHeight })
    apply()
    const observer = new ResizeObserver(apply)
    observer.observe(el)
    return () => observer.disconnect()
  }, [])

  const laid = useMemo(
    () =>
      layoutPoster(
        board.blocks.map((block) => ({ id: block.id, group: block.lane || 'services' })),
        [...LANE_ORDER],
      ),
    [board.blocks],
  )

  useEffect(() => {
    if (size.w < 1 || size.h < 1 || laid.blocks.length === 0) return
    setCamera(fitBoxes([...laid.lanes, ...laid.blocks], size.w, size.h))
  }, [laid, size.h, size.w])

  const blockById = useMemo(() => new Map(laid.blocks.map((block) => [block.id, block])), [laid.blocks])
  const cardById = useMemo(() => new Map(board.blocks.map((block) => [block.id, block])), [board.blocks])
  const selected = selectedId ? cardById.get(selectedId) ?? null : null

  function build() {
    const lm = loadWikiRagLmSettings()
    setBusy(true)
    void api
      .wikiRagSketchBuild({ lm_base_url: lm.baseUrl, lm_model: lm.model || null })
      .then((next) => {
        setBoard(next)
        if (next.warning) toast.error(next.warning)
      })
      .catch((error: unknown) => {
        toast.error(error instanceof Error ? error.message : t('knowledgeMap.loadError'))
      })
      .finally(() => setBusy(false))
  }

  function zoomBy(factor: number) {
    setCamera((cam) => {
      const next = Math.min(2.4, Math.max(0.35, cam.k * factor))
      const mx = size.w / 2
      const my = size.h / 2
      const wx = (mx - cam.x) / cam.k
      const wy = (my - cam.y) / cam.k
      return { k: next, x: mx - wx * next, y: my - wy * next }
    })
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="flex shrink-0 flex-wrap items-center gap-2 border-b border-[var(--color-border)] px-3 py-1.5">
        <button type="button" className="app-btn app-btn-primary !min-h-8 !px-2.5 !py-1 text-[11px]" disabled={busy} onClick={build}>
          {busy ? t('knowledgeMap.sketchBusy') : t('knowledgeMap.sketchBuild')}
        </button>
        <button type="button" className="app-btn app-btn-secondary !min-h-8 !px-2.5 !py-1 text-[11px]" disabled={busy} onClick={build}>
          {t('knowledgeMap.sketchRecheck')}
        </button>
        <button type="button" className="app-btn app-btn-secondary !min-h-8 !px-2 !py-1 text-[11px]" onClick={() => zoomBy(1 / 1.15)}>
          {t('knowledgeMap.zoomOut')}
        </button>
        <button type="button" className="app-btn app-btn-secondary !min-h-8 !px-2 !py-1 text-[11px]" onClick={() => zoomBy(1.15)}>
          {t('knowledgeMap.zoomIn')}
        </button>
        <button
          type="button"
          className="app-btn app-btn-secondary !min-h-8 !px-2 !py-1 text-[11px]"
          onClick={() => setCamera(fitBoxes([...laid.lanes, ...laid.blocks], size.w, size.h))}
        >
          {t('knowledgeMap.fit')}
        </button>
      </div>
      <div className="flex min-h-0 flex-1">
        <div
          ref={frameRef}
          className="relative min-w-0 flex-1 bg-[var(--color-bg)]"
          style={{
            backgroundImage:
              'radial-gradient(circle, color-mix(in srgb, var(--color-border-strong) 55%, transparent) 1px, transparent 1px)',
            backgroundSize: '22px 22px',
          }}
        >
          {board.blocks.length === 0 && !busy ? (
            <p className="pointer-events-none absolute inset-0 z-10 flex items-center justify-center px-6 text-center text-sm text-[var(--color-fg-muted)]">
              {t('knowledgeMap.sketchEmpty')}
            </p>
          ) : null}
          <svg
            className="h-full w-full touch-none"
            role="img"
            aria-label={board.title || t('knowledgeMap.sketchMode')}
            onPointerDown={(event) => {
              const node = (event.target as Element).closest('[data-node]')
              const id = node?.getAttribute('data-node')
              if (id) {
                setSelectedId(id)
                return
              }
              drag.current = { px: event.clientX, py: event.clientY, cx: camera.x, cy: camera.y }
              event.currentTarget.setPointerCapture(event.pointerId)
            }}
            onPointerMove={(event) => {
              const pan = drag.current
              if (!pan) return
              setCamera((cam) => ({
                ...cam,
                x: pan.cx + event.clientX - pan.px,
                y: pan.cy + event.clientY - pan.py,
              }))
            }}
            onPointerUp={() => {
              drag.current = null
            }}
          >
            <g transform={`translate(${camera.x} ${camera.y}) scale(${camera.k})`}>
              {laid.lanes.map((lane) => (
                <g key={lane.id}>
                  <rect x={lane.x} y={lane.y} width={lane.w} height={lane.h} rx={16} fill="var(--color-surface-muted)" stroke="var(--color-border)" />
                  <text x={lane.x + 16} y={lane.y + 22} fill="var(--color-fg)" fontSize={12} fontWeight={600}>
                    {laneLabel(lane.label)}
                  </text>
                </g>
              ))}
              {board.links.map((link) => {
                const a = blockById.get(link.source)
                const b = blockById.get(link.target)
                if (!a || !b) return null
                return (
                  <path
                    key={`${link.source}-${link.target}-${link.label}`}
                    d={arrow(a, b)}
                    fill="none"
                    stroke="var(--color-border-strong)"
                    strokeWidth={1.2}
                  />
                )
              })}
              {laid.blocks.map((block) => {
                const card = cardById.get(block.id)
                if (!card) return null
                const on = selectedId === block.id
                return (
                  <g key={block.id} data-node={block.id} style={{ cursor: 'pointer' }}>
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
                    <text x={block.x + 12} y={block.y + 26} fill="var(--color-fg)" fontSize={12} fontWeight={600}>
                      {clip(card.title, 24)}
                    </text>
                    <text x={block.x + 12} y={block.y + 46} fill="var(--color-fg-muted)" fontSize={10}>
                      {clip(card.detail || laneLabel(card.lane), 32)}
                    </text>
                    <title>{card.detail || card.title}</title>
                  </g>
                )
              })}
            </g>
          </svg>
        </div>
        <aside className="hidden min-h-0 w-[min(22rem,34%)] shrink-0 flex-col gap-3 overflow-y-auto border-l border-[var(--color-border)] bg-[var(--color-surface)] px-3 py-3 md:flex">
          <SketchAside note={board.note} selected={selected} laneLabel={laneLabel} empty={t('knowledgeMap.sketchNote')} />
        </aside>
      </div>
    </div>
  )
}

function SketchAside({
  note,
  selected,
  laneLabel,
  empty,
}: {
  note: string
  selected: WikiRagSketchBlock | null
  laneLabel: (lane: string) => string
  empty: string
}) {
  return (
    <>
      {note ? <p className="text-[13px] leading-relaxed text-[var(--color-fg)]">{note}</p> : <p className="text-xs text-[var(--color-fg-muted)]">{empty}</p>}
      {selected ? (
        <div>
          <h2 className="text-sm font-semibold text-[var(--color-fg)]">{selected.title}</h2>
          <p className="mt-1 text-[11px] text-[var(--color-fg-subtle)]">{laneLabel(selected.lane)}</p>
          {selected.detail ? <p className="mt-2 text-[13px] leading-relaxed text-[var(--color-fg-muted)]">{selected.detail}</p> : null}
        </div>
      ) : null}
    </>
  )
}

function clip(text: string, limit: number) {
  const clean = text.trim()
  return clean.length > limit ? `${clean.slice(0, limit - 1)}…` : clean
}

function arrow(source: PosterBlock, target: PosterBlock) {
  return connector(source, target)
}
