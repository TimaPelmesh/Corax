import { useEffect, useState } from 'react'
import { api, type FleetEventRow } from '../api'
import { IconActivity } from '../components/icons'
import { PageHeader } from '../components/PageHeader'
import { useT } from '../i18n/LocaleContext'

const KINDS = ['all', 'software', 'hardware', 'printer'] as const

type Kind = (typeof KINDS)[number]

export function EventsPage() {
  const t = useT()
  const [kind, setKind] = useState<Kind>('all')
  const [rows, setRows] = useState<FleetEventRow[]>([])
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    let live = true
    setLoading(true)
    setError('')
    api
      .fleetEvents(kind)
      .then((data) => {
        if (live) setRows(data)
      })
      .catch(() => {
        if (live) {
          setRows([])
          setError(t('events.loadError'))
        }
      })
      .finally(() => {
        if (live) setLoading(false)
      })
    return () => {
      live = false
    }
  }, [kind, t])

  return (
    <div className="flex min-h-0 flex-1 flex-col overflow-hidden">
      <PageHeader icon={<IconActivity className="h-6 w-6" />} title={t('titles.events')} />
      <p className="mb-3 max-w-2xl text-[13px] leading-relaxed text-[var(--color-fg-muted)]">{t('events.lead')}</p>
      <div className="mb-3 inline-flex w-fit flex-wrap gap-1 rounded-xl border border-[var(--color-border)] bg-[var(--color-surface)] p-1">
        {KINDS.map((item) => (
          <button
            key={item}
            type="button"
            className={`rounded-lg px-3 py-1 text-xs font-medium transition-colors ${
              kind === item
                ? 'bg-[var(--color-primary-muted)] text-[var(--color-primary)]'
                : 'text-[var(--color-fg-muted)] hover:bg-[var(--color-bg-muted)] hover:text-[var(--color-fg)]'
            }`}
            onClick={() => setKind(item)}
          >
            {t(`events.${item}`)}
          </button>
        ))}
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto">
        {loading ? <p className="text-sm text-[var(--color-fg-muted)]">…</p> : null}
        {error ? <p className="text-sm text-[var(--color-fg-muted)]">{error}</p> : null}
        {!error && !loading && rows.length === 0 ? (
          <p className="text-sm text-[var(--color-fg-muted)]">{t('events.empty')}</p>
        ) : null}
        {rows.length > 0 ? (
          <ul className="divide-y divide-[var(--color-border)] overflow-hidden rounded-xl border border-[var(--color-border)] bg-[var(--color-surface)]">
            {rows.map((row) => (
              <li key={row.id} className="grid gap-1 px-3.5 py-2.5 sm:grid-cols-[9.5rem_6.5rem_11rem_minmax(0,1fr)] sm:items-baseline sm:gap-3">
                <time className="text-[11px] tabular-nums text-[var(--color-fg-subtle)]">{formatWhen(row.created_at)}</time>
                <span className="text-[11px] font-semibold uppercase tracking-wide text-[var(--color-fg-muted)]">
                  {row.kind === 'software' || row.kind === 'hardware' || row.kind === 'printer'
                    ? t(`events.${row.kind}`)
                    : row.kind}
                </span>
                <span className="truncate text-[13px] font-medium text-[var(--color-fg)]">{row.subject}</span>
                <span className="text-[13px] leading-relaxed text-[var(--color-fg-muted)]">{row.summary}</span>
              </li>
            ))}
          </ul>
        ) : null}
      </div>
    </div>
  )
}

function formatWhen(raw: string): string {
  const date = new Date(raw)
  if (Number.isNaN(date.getTime())) return raw
  return date.toLocaleString()
}
