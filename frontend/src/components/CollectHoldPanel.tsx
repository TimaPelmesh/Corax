import { useEffect, useMemo, useState } from 'react'
import { api, type Computer } from '../api'
import { useT } from '../i18n/LocaleContext'
import { useToast } from '../ToastContext'

function hostLabels(hostname: string): Set<string> {
  const raw = hostname.trim().toLowerCase().replace(/\.$/, '')
  if (!raw) return new Set()
  const short = raw.split('.')[0]
  return new Set([raw, short].filter(Boolean))
}

function sameHost(left: string, right: string): boolean {
  const a = hostLabels(left)
  const b = hostLabels(right)
  for (const name of a) if (b.has(name)) return true
  return false
}

export function CollectHoldPanel({
  onFleet,
  plain = false,
}: {
  onFleet?: (paused: boolean) => void
  /** Drop the outer frame when the panel already sits inside one. */
  plain?: boolean
}) {
  const t = useT()
  const toast = useToast()
  const [fleet, setFleet] = useState(false)
  const [hosts, setHosts] = useState<string[]>([])
  const [query, setQuery] = useState('')
  const [hits, setHits] = useState<Computer[]>([])
  const [searching, setSearching] = useState(false)
  const [busy, setBusy] = useState(false)

  function apply(next: { fleet: boolean; hosts: string[] }) {
    setFleet(next.fleet)
    setHosts(next.hosts)
    onFleet?.(next.fleet)
  }

  useEffect(() => {
    let dead = false
    void api
      .agentCollectHolds()
      .then((row) => {
        if (!dead) apply(row)
      })
      .catch(() => undefined)
    return () => {
      dead = true
    }
  }, [])

  useEffect(() => {
    const q = query.trim()
    if (q.length < 1) {
      setHits([])
      setSearching(false)
      return
    }
    let dead = false
    setSearching(true)
    const timer = window.setTimeout(() => {
      void api
        .computers({ q, limit: 8, sort: 'host' })
        .then((res) => {
          if (!dead) setHits(res.items)
        })
        .catch(() => {
          if (!dead) setHits([])
        })
        .finally(() => {
          if (!dead) setSearching(false)
        })
    }, 180)
    return () => {
      dead = true
      window.clearTimeout(timer)
    }
  }, [query])

  const pausedNames = useMemo(() => hosts, [hosts])

  async function save(body: Parameters<typeof api.saveAgentCollectHolds>[0]) {
    setBusy(true)
    try {
      const next = await api.saveAgentCollectHolds(body)
      apply(next)
      toast.ok(t('agentBundle.holdSaved'))
    } catch (ex) {
      toast.error(ex instanceof Error ? ex.message : String(ex))
    } finally {
      setBusy(false)
    }
  }

  function isPaused(hostname: string) {
    return fleet || pausedNames.some((name) => sameHost(name, hostname))
  }

  const typed = query.trim()

  return (
    <section className={plain ? 'space-y-3' : 'space-y-3 rounded-xl border border-[var(--color-border)] bg-[var(--color-surface)] p-4'}>
      <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
        <div className="min-w-0">
          <h3 className="text-sm font-semibold text-[var(--color-fg)]">{t('agentBundle.holdTitle')}</h3>
          <p className="mt-1 text-xs leading-relaxed text-[var(--color-fg-muted)]">{t('agentBundle.holdHint')}</p>
        </div>
        <button
          type="button"
          role="switch"
          aria-checked={!fleet}
          disabled={busy}
          onClick={() => void save({ fleet: !fleet })}
          className={`inline-flex shrink-0 items-center gap-2 rounded-full border px-3 py-1.5 text-xs font-medium transition ${
            fleet
              ? 'border-[var(--color-warning-fg)] bg-[var(--color-warning-bg)] text-[var(--color-warning-fg)]'
              : 'border-[var(--color-border)] bg-[var(--color-surface-muted)] text-[var(--color-fg)]'
          }`}
        >
          <span
            className={`relative h-4 w-7 rounded-full ${fleet ? 'bg-[var(--color-warning-fg)]' : 'bg-[var(--color-primary)]'}`}
            aria-hidden="true"
          >
            <span
              className={`absolute top-0.5 h-3 w-3 rounded-full bg-white transition ${fleet ? 'left-0.5' : 'left-3.5'}`}
            />
          </span>
          {fleet ? t('agentBundle.holdFleetOff') : t('agentBundle.holdFleetOn')}
        </button>
      </div>

      {fleet ? (
        <p className="rounded-lg bg-[var(--color-warning-bg)] px-3 py-2 text-xs leading-relaxed text-[var(--color-warning-fg)]">
          {t('agentBundle.holdFleetBanner')}
        </p>
      ) : null}

      <label className="block">
        <span className="app-label">{t('agentBundle.holdSearch')}</span>
        <input
          className="app-input"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
        />
      </label>

      {searching ? <p className="text-xs text-[var(--color-fg-muted)]">{t('agentBundle.holdSearching')}</p> : null}

      {hits.length > 0 ? (
        <ul className="divide-y divide-[var(--color-border)] overflow-hidden rounded-lg border border-[var(--color-border)]">
          {hits.map((row) => {
            const paused = isPaused(row.hostname)
            return (
              <li key={row.id} className="flex items-center justify-between gap-3 px-3 py-2">
                <div className="min-w-0">
                  <p className="truncate text-sm font-medium text-[var(--color-fg)]">{row.hostname}</p>
                  <p className="truncate text-xs text-[var(--color-fg-muted)]">
                    {[row.ip_address, row.os_name].filter(Boolean).join(' · ') || (paused ? t('agentBundle.holdPaused') : t('agentBundle.holdLive'))}
                  </p>
                </div>
                <button
                  type="button"
                  className={`app-btn shrink-0 ${paused ? '' : 'app-btn-primary'}`}
                  disabled={busy || (fleet && !paused)}
                  onClick={() =>
                    void save(paused ? { resume: [row.hostname] } : { pause: [row.hostname] })
                  }
                >
                  {paused ? t('agentBundle.holdResume') : t('agentBundle.holdStop')}
                </button>
              </li>
            )
          })}
        </ul>
      ) : null}

      {typed && !searching && hits.length === 0 ? (
        <div className="flex flex-col gap-2 rounded-lg border border-dashed border-[var(--color-border)] px-3 py-2 sm:flex-row sm:items-center sm:justify-between">
          <p className="text-xs text-[var(--color-fg-muted)]">{t('agentBundle.holdSearchEmpty')}</p>
          <button
            type="button"
            className="app-btn shrink-0"
            disabled={busy || fleet || isPaused(typed)}
            onClick={() => void save({ pause: [typed] })}
          >
            {t('agentBundle.holdPauseNamed', { name: typed })}
          </button>
        </div>
      ) : null}

      <div className="flex flex-wrap items-center gap-2">
        {hosts.length === 0 ? (
          <p className="text-xs text-[var(--color-fg-muted)]">{t('agentBundle.holdNone')}</p>
        ) : (
          <>
            <span className="text-xs font-medium text-[var(--color-fg-muted)]">
              {t('agentBundle.holdCount', { n: hosts.length })}
            </span>
            {hosts.map((name) => (
              <button
                key={name}
                type="button"
                disabled={busy}
                className="rounded-full border border-[var(--color-border)] bg-[var(--color-surface-muted)] px-2.5 py-1 text-xs text-[var(--color-fg)]"
                onClick={() => void save({ resume: [name] })}
              >
                {name} · {t('agentBundle.holdResume')}
              </button>
            ))}
            <button type="button" className="app-btn" disabled={busy} onClick={() => void save({ resume_all: true })}>
              {t('agentBundle.holdResumeAll')}
            </button>
          </>
        )}
      </div>
    </section>
  )
}
