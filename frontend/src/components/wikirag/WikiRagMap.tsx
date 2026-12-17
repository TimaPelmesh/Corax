import { useEffect, useMemo, useState } from 'react'
import { api, type WikiRagMapNode } from '../../api'
import { useT } from '../../i18n/LocaleContext'

function statusLabel(node: WikiRagMapNode, t: ReturnType<typeof useT>) {
  if (node.kind === 'folder' || node.kind === 'root') {
    return t('wikirag.map.docs', { n: node.docs })
  }
  if (node.index_status === 'ready') return t('wikirag.map.chunks', { n: node.chunk_count })
  if (node.index_status === 'error') return t('wikirag.map.error')
  return t('wikirag.map.pending')
}

export function WikiRagMap({
  open,
  onOpenDocument,
}: {
  open: boolean
  onOpenDocument: (id: number) => void
}) {
  const t = useT()
  const [nodes, setNodes] = useState<WikiRagMapNode[]>([])
  const [truncated, setTruncated] = useState(false)
  const [focus, setFocus] = useState('root')
  const [selected, setSelected] = useState<string | null>(null)
  const [failed, setFailed] = useState(false)
  const [loading, setLoading] = useState(false)

  useEffect(() => {
    if (!open) return
    let dead = false
    setLoading(true)
    setFailed(false)
    setFocus('root')
    setSelected(null)
    void api
      .wikiRagMap()
      .then((map) => {
        if (dead) return
        setNodes(map.nodes)
        setTruncated(map.truncated)
      })
      .catch(() => {
        if (!dead) setFailed(true)
      })
      .finally(() => {
        if (!dead) setLoading(false)
      })
    return () => {
      dead = true
    }
  }, [open])

  const byId = useMemo(() => new Map(nodes.map((node) => [node.id, node])), [nodes])
  const current = byId.get(focus) ?? byId.get('root') ?? null
  const children = useMemo(
    () => nodes.filter((node) => node.parent === (current?.id ?? 'root')),
    [current?.id, nodes],
  )
  const picked = selected ? byId.get(selected) ?? null : null

  return (
    <div className="flex h-full min-h-0 flex-col">
      <p className="text-xs leading-relaxed text-[var(--color-fg-muted)]">{t('wikirag.map.hint')}</p>
      {truncated ? <p className="mt-2 text-xs text-[var(--color-fg-subtle)]">{t('wikirag.map.truncated')}</p> : null}
      {failed ? <p className="mt-3 text-sm text-[var(--color-error-fg)]">{t('wikirag.map.loadError')}</p> : null}
      {loading ? <p className="mt-4 text-sm text-[var(--color-fg-muted)]">{t('common.loading')}</p> : null}
      {!loading && !failed && current && children.length === 0 && current.kind === 'root' ? (
        <p className="mt-6 text-sm text-[var(--color-fg-muted)]">{t('wikirag.map.empty')}</p>
      ) : null}
      {!loading && !failed && current ? (
        <div className="mt-4 flex min-h-0 flex-1 flex-col gap-4 overflow-auto">
          <div className="flex min-w-0 items-stretch gap-3">
            <button
              type="button"
              className="w-40 shrink-0 self-start rounded-lg border border-[var(--color-border)] bg-[var(--color-surface)] px-3 py-3 text-left"
              onClick={() => {
                if (current.parent) setFocus(current.parent)
                setSelected(current.id)
              }}
            >
              <span className="block text-sm font-semibold text-[var(--color-fg)]">
                {current.kind === 'root' ? t('wikirag.map.root') : current.label}
              </span>
              <span className="mt-1 block text-xs text-[var(--color-fg-muted)]">{statusLabel(current, t)}</span>
              {current.parent ? (
                <span className="mt-2 block text-[11px] text-[var(--color-fg-subtle)]">{t('wikirag.map.up')}</span>
              ) : null}
            </button>
            {children.length > 0 ? (
              <div className="min-w-0 flex-1 border-l border-[var(--color-border)] pl-3">
                <ul className="grid gap-2 sm:grid-cols-2">
                  {children.map((node) => {
                    const on = selected === node.id
                    return (
                      <li key={node.id}>
                        <button
                          type="button"
                          className={`w-full rounded-lg border px-3 py-2.5 text-left transition ${
                            on
                              ? 'border-[var(--color-primary)] bg-[var(--color-primary-muted)]'
                              : 'border-[var(--color-border)] bg-[var(--color-surface)] hover:bg-[var(--color-surface-muted)]'
                          }`}
                          onClick={() => {
                            setSelected(node.id)
                            if (node.kind === 'folder') setFocus(node.id)
                          }}
                        >
                          <span className="block truncate text-sm font-medium text-[var(--color-fg)]">{node.label}</span>
                          <span className="mt-0.5 block truncate text-xs text-[var(--color-fg-muted)]">
                            {statusLabel(node, t)}
                            {node.kind === 'folder' && node.ready > 0
                              ? ` · ${t('wikirag.map.ready', { n: node.ready })}`
                              : ''}
                          </span>
                        </button>
                      </li>
                    )
                  })}
                </ul>
              </div>
            ) : null}
          </div>
          {picked && picked.kind === 'document' ? (
            <div className="rounded-lg border border-[var(--color-border)] bg-[var(--color-surface)] px-3 py-3">
              <p className="break-all font-mono text-xs text-[var(--color-fg)]">{picked.path}</p>
              <p className="mt-2 text-xs leading-relaxed text-[var(--color-fg-muted)]">{t('wikirag.map.agentSees')}</p>
              <p className="mt-1 text-xs text-[var(--color-fg-subtle)]">{statusLabel(picked, t)}</p>
              {picked.document_id ? (
                <button
                  type="button"
                  className="app-btn mt-3"
                  onClick={() => onOpenDocument(picked.document_id as number)}
                >
                  {t('wikirag.map.openDoc')}
                </button>
              ) : null}
            </div>
          ) : null}
        </div>
      ) : null}
    </div>
  )
}
