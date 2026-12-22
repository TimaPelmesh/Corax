import { useCallback, useEffect, useMemo, useRef, useState, type CSSProperties } from 'react'
import { createPortal } from 'react-dom'
import { Link } from 'react-router-dom'
import {
  api,
  type Computer,
  type ComputerDetail,
  type ComputerPingResult,
  type SoftwareItem,
  type TagBrief,
  type WolStatus,
} from '../api'
import { useAuth } from '../AuthContext'
import { parseAgentExtras } from '../computerAgentExtras'
import { useT, type MessageKey } from '../i18n/LocaleContext'
import { groupPeripheralsForDisplay } from '../peripheralDisplay'
import { useToast } from '../ToastContext'
import { useConfirmDialog } from './ConfirmDialog'
import { IconClose, IconSearch } from './icons'
import { PcHardwareSketch, type PcSketchSpec } from './PcHardwareSketch'
import { ComputerZabbixStatus } from './ComputerZabbixStatus'
import { RemoteConnectMenu } from './RemoteConnectMenu'

const PERIPHERAL_KINDS = [
  'keyboard',
  'mouse',
  'monitor',
  'camera',
  'audio',
  'printer',
  'biometric',
  'bluetooth',
  'touchpad',
  'net',
  'usb',
  'other',
] as const

type PeripheralKind = (typeof PERIPHERAL_KINDS)[number]

function peripheralKindLabel(
  kind: string,
  t: (key: MessageKey, params?: Record<string, string | number>) => string,
) {
  const key = kind.trim().toLowerCase()
  if ((PERIPHERAL_KINDS as readonly string[]).includes(key)) {
    return t(`computerDetail.kinds.${key as PeripheralKind}`)
  }
  return t('computerDetail.kinds.other')
}

function plateActivation(
  status: string | null,
  t: (key: MessageKey, params?: Record<string, string | number>) => string,
) {
  if (status === 'Licensed') return { text: t('computerDetail.plateActOk'), tone: 'ok' as const }
  if (status === 'Grace') return { text: t('computerDetail.plateActGrace'), tone: 'warn' as const }
  if (status === 'Not genuine') return { text: t('computerDetail.plateActFake'), tone: 'bad' as const }
  if (status === 'Not licensed') return { text: t('computerDetail.plateActOff'), tone: 'bad' as const }
  return { text: '—', tone: 'muted' as const }
}

export function fmtDate(iso: string | null, locale: 'ru' | 'en') {
  if (!iso) return '—'
  try {
    return new Date(iso).toLocaleString(locale === 'en' ? 'en-US' : 'ru-RU')
  } catch {
    return iso
  }
}

export function tagPillProps(t: TagBrief): { className: string; style?: CSSProperties } {
  const c = t.color
  if (c && /^#[0-9A-Fa-f]{6}$/.test(c)) {
    return {
      className:
        'rounded-full px-2 py-0.5 text-xs font-medium text-[var(--color-fg)] ring-1 ring-inset ring-black/[0.08]',
      style: { backgroundColor: `${c}2e`, boxShadow: `inset 0 0 0 1px ${c}55` },
    }
  }
  return {
    className: 'rounded-full bg-zinc-50 px-2 py-0.5 text-xs text-[var(--color-fg)] ring-1 ring-zinc-200/80',
  }
}

type Props = {
  computerId: number | null
  /** List/map-row snapshot so the shell paints before the detail API returns.
   *  Map view may omit tags/disks — detailFromPreview normalizes those fields. */
  preview?: (Computer | (Partial<Computer> & Pick<Computer, 'id' | 'hostname'>)) | null
  onClose: () => void
  onChanged?: () => void
  onDeleted?: (id: number) => void
  overlayZClass?: string
}

function detailFromPreview(p: Computer | Partial<Computer> & Pick<Computer, 'id' | 'hostname'>): ComputerDetail {
  // Map/sitemap preview may be ComputerMapItem (no tags/disks) — normalize arrays
  // so render never calls .map on undefined.
  return {
    id: p.id,
    hostname: p.hostname,
    serial_number: p.serial_number ?? null,
    mac_primary: p.mac_primary ?? null,
    ip_address: p.ip_address ?? null,
    ping_status: p.ping_status ?? null,
    last_ping_at: p.last_ping_at ?? null,
    cpu: p.cpu ?? null,
    ram_gb: p.ram_gb ?? null,
    memory_used_percent: p.memory_used_percent ?? null,
    gpu_name: p.gpu_name ?? null,
    disks: p.disks ?? [],
    os_name: p.os_name ?? null,
    os_version: p.os_version ?? null,
    manufacturer: p.manufacturer ?? null,
    model: p.model ?? null,
    motherboard_manufacturer: p.motherboard_manufacturer ?? null,
    motherboard_product: p.motherboard_product ?? null,
    last_report_at: p.last_report_at ?? null,
    location: p.location ?? null,
    notes: p.notes ?? null,
    assigned_user_id: p.assigned_user_id ?? null,
    software_count: p.software_count ?? 0,
    peripheral_count: p.peripheral_count ?? 0,
    tags: p.tags ?? [],
    software: [],
    peripherals: [],
    agent_extended: null,
  }
}

export function ComputerDetailModal({
  computerId,
  preview = null,
  onClose,
  onChanged,
  onDeleted,
  overlayZClass = 'z-50',
}: Props) {
  const t = useT()
  const toast = useToast()
  const { ask, dialog: confirmDialog } = useConfirmDialog()
  const { user } = useAuth()
  const [detail, setDetail] = useState<ComputerDetail | null>(null)
  const [loading, setLoading] = useState(false)
  const [softwareRows, setSoftwareRows] = useState<SoftwareItem[] | null>(null)
  const [softwareLoading, setSoftwareLoading] = useState(false)
  const [notesDraft, setNotesDraft] = useState('')
  const [locationDraft, setLocationDraft] = useState('')
  const [swFilter, setSwFilter] = useState('')
  const [cardTab, setCardTab] = useState<'hardware' | 'peripherals' | 'software'>('hardware')
  const [allTags, setAllTags] = useState<TagBrief[]>([])
  const [selectedTagIds, setSelectedTagIds] = useState<number[]>([])
  const [wolStatus, setWolStatus] = useState<WolStatus | null>(null)
  const [wolBusy, setWolBusy] = useState(false)
  const [pingResult, setPingResult] = useState<ComputerPingResult | null>(null)
  const [pingBusy, setPingBusy] = useState(false)
  const onChangedRef = useRef(onChanged)
  onChangedRef.current = onChanged
  const previewRef = useRef(preview)
  previewRef.current = preview

  useEffect(() => {
    if (!computerId) {
      setDetail(null)
      setSoftwareRows(null)
      setWolStatus(null)
      setPingResult(null)
      setLoading(false)
      setSoftwareLoading(false)
      return
    }
    let cancelled = false
    setWolStatus(null)
    setPingResult(null)
    setSoftwareRows(null)
    setSwFilter('')
    setCardTab('hardware')

    const snap = previewRef.current?.id === computerId ? previewRef.current : null
    if (snap) {
      const seeded = detailFromPreview(snap)
      setDetail(seeded)
      setNotesDraft(seeded.notes ?? '')
      setLocationDraft(seeded.location ?? '')
      setSelectedTagIds((seeded.tags ?? []).map((tag) => tag.id))
      setLoading(false)
    } else {
      setDetail(null)
      setLoading(true)
    }

    // Hardware card only. The software table waits until that tab is opened,
    // so flipping through several PCs does not pull thousands of rows each time.
    void api
      .computer(computerId, { includeSoftware: false })
      .then((d) => {
        if (cancelled) return
        setDetail(d)
        setNotesDraft(d.notes ?? '')
        setLocationDraft(d.location ?? '')
        setSelectedTagIds((d.tags ?? []).map((tag) => tag.id))
      })
      .catch((e: unknown) => {
        if (cancelled) return
        const message = e instanceof Error ? e.message : t('common.error')
        if (snap && message.includes('недоступна')) return
        toast.error(message)
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })

    return () => {
      cancelled = true
    }
  }, [computerId, t, toast])

  useEffect(() => {
    if (!computerId || cardTab !== 'software' || softwareRows !== null) return
    let cancelled = false
    setSoftwareLoading(true)
    void api
      .computerSoftware(computerId)
      .then((sw) => {
        if (!cancelled) setSoftwareRows(sw)
      })
      .catch(() => {
        if (!cancelled) setSoftwareRows([])
      })
      .finally(() => {
        if (!cancelled) setSoftwareLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [cardTab, computerId, softwareRows])

  useEffect(() => {
    if (!computerId || !user) {
      setWolStatus(null)
      return
    }
    let cancelled = false
    void api
      .computerWolStatus(computerId)
      .then((s) => {
        if (!cancelled) setWolStatus(s)
      })
      .catch(() => {
        if (!cancelled) setWolStatus(null)
      })
    return () => {
      cancelled = true
    }
  }, [computerId, user])

  useEffect(() => {
    void api
      .tags()
      .then(setAllTags)
      .catch(() => setAllTags([]))
  }, [])

  useEffect(() => {
    if (!computerId) return
    const prev = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    return () => {
      document.body.style.overflow = prev
    }
  }, [computerId])

  useEffect(() => {
    if (!computerId) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [computerId, onClose])

  const softwareList = softwareRows ?? detail?.software ?? []
  const softwareSafe = Array.isArray(softwareList) ? softwareList : []
  const softwareTotal = softwareRows?.length ?? detail?.software_count ?? softwareSafe.length

  const filteredSoftware = useMemo(() => {
    const q = swFilter.trim().toLowerCase()
    if (!q) return softwareSafe
    return softwareSafe.filter((s) => s.name.toLowerCase().includes(q))
  }, [softwareSafe, swFilter])

  const agentExtras = useMemo(
    () => parseAgentExtras(detail?.agent_extended ?? null),
    [detail?.agent_extended],
  )

  const hardwarePlate = useMemo(() => {
    if (!detail) return null
    const windows = /windows/i.test(
      `${detail.os_name ?? ''} ${detail.os_version ?? ''} ${agentExtras?.windowsEdition ?? ''}`,
    )
    const laptop =
      agentExtras?.batteryPercent != null ||
      agentExtras?.batteryHealthPercent != null ||
      /laptop|notebook|portable/i.test(`${detail.manufacturer ?? ''} ${detail.model ?? ''}`)
    const fromExtras = agentExtras?.windowsEdition?.trim() || ''
    const fromFields = [detail.os_name, detail.os_version].filter(Boolean).join(' ').trim()
    // Prefer full product line (Windows 11 Pro · 23H2), not bare EditionID like "Standard".
    const osLine =
      (fromExtras && /windows|server/i.test(fromExtras) ? fromExtras : null) ||
      (fromFields || null) ||
      fromExtras ||
      '—'
    const gpuName = agentExtras?.gpus[0] || detail.gpu_name || ''
    const gpuValue = gpuName
      ? agentExtras && agentExtras.gpus.length > 1
        ? `${gpuName} +${agentExtras.gpus.length - 1}`
        : gpuName
      : '—'
    const ramModules = agentExtras?.ramModules.length ?? 0
    const ramValue =
      detail.ram_gb != null
        ? `${t('computerDetail.gb', { n: Math.round(detail.ram_gb) })}${ramModules > 1 ? ` · ${ramModules}` : ''}`
        : '—'
    const diskRows = detail.disks ?? []
    const diskKnown = diskRows.some((d) => d.total_gb != null)
    const diskSum = diskRows.reduce((sum, d) => sum + (d.total_gb ?? 0), 0)
    const diskValue = diskKnown
      ? t('computerDetail.gb', { n: diskSum >= 10 ? Math.round(diskSum) : Math.round(diskSum * 10) / 10 })
      : '—'
    const board =
      [detail.motherboard_manufacturer, detail.motherboard_product].filter(Boolean).join(' ') || '—'
    const act = windows ? plateActivation(agentExtras?.activation ?? null, t) : null
    const specs: PcSketchSpec[] = [
      { id: 'cpu', label: t('computerDetail.plateCpu'), value: detail.cpu || '—', mark: 'cpu' },
      { id: 'ram', label: t('computerDetail.plateRam'), value: ramValue, mark: 'ram' },
      { id: 'gpu', label: t('computerDetail.plateGpu'), value: gpuValue, mark: 'gpu' },
      { id: 'board', label: t('computerDetail.plateBoard'), value: board, mark: 'board' },
      { id: 'disk', label: t('computerDetail.plateDisk'), value: diskValue, mark: 'disk' },
      { id: 'mac', label: t('computerDetail.mac'), value: detail.mac_primary || '—', mark: 'mac' },
    ]
    return { laptop, osLine, activation: act?.text ?? null, activationTone: act?.tone ?? 'muted', specs }
  }, [agentExtras, detail, t])

  const peripheralGroups = useMemo(
    () => groupPeripheralsForDisplay(detail?.peripherals ?? []),
    [detail?.peripherals],
  )

  const metaReadyRef = useRef(false)
  useEffect(() => {
    metaReadyRef.current = false
    if (!detail) return
    const t = window.setTimeout(() => {
      metaReadyRef.current = true
    }, 400)
    return () => window.clearTimeout(t)
  }, [detail?.id])

  const persistMeta = useCallback(
    async (patch: {
      notes?: string | null
      location?: string | null
      tag_ids?: number[]
    }) => {
      if (!detail || !user?.is_superuser) return
      try {
        await api.updateComputer(detail.id, patch)
        onChangedRef.current?.()
      } catch (e) {
        toast.error(e instanceof Error ? e.message : t('computerDetail.saveFailed'))
      }
    },
    [detail, user?.is_superuser, t, toast],
  )

  function addTag(id: number) {
    setSelectedTagIds((prev) => {
      if (prev.includes(id)) return prev
      const next = [...prev, id]
      void persistMeta({ tag_ids: next })
      return next
    })
  }

  function removeTag(id: number) {
    setSelectedTagIds((prev) => {
      const next = prev.filter((x) => x !== id)
      void persistMeta({ tag_ids: next })
      return next
    })
  }

  // Autosave location + notes — no Save button.
  useEffect(() => {
    if (!detail || !user?.is_superuser || !metaReadyRef.current) return
    const notes = notesDraft || null
    const location = locationDraft.trim() || null
    if ((detail.notes ?? null) === notes && (detail.location ?? null) === location) return

    const timer = window.setTimeout(() => {
      void persistMeta({ notes, location }).then(() => {
        setDetail((d) => (d ? { ...d, notes, location } : d))
      })
    }, 650)
    return () => window.clearTimeout(timer)
  }, [notesDraft, locationDraft, detail, user?.is_superuser, persistMeta])

  const deletePc = useCallback(async () => {
    if (!detail || !user?.is_superuser) return
    const ok = await ask({
      title: t('computerDetail.deletePc'),
      body: t('computerDetail.deleteConfirm', { hostname: detail.hostname }),
      confirmLabel: t('common.delete'),
      tone: 'danger',
    })
    if (!ok) return
    const id = detail.id
    toast.busy(t('computerDetail.deleting'))
    onDeleted?.(id)
    onClose()
    try {
      await api.deleteComputer(id)
      toast.ok(t('computerDetail.deleted'))
      if (!onDeleted) onChangedRef.current?.()
    } catch (e) {
      toast.error(e instanceof Error ? e.message : t('computerDetail.deleteFailed'))
      onChangedRef.current?.()
    }
  }, [ask, detail, user?.is_superuser, onDeleted, onClose, t, toast])

  const refreshWol = useCallback(async () => {
    if (!detail || !user) return
    try {
      setWolStatus(await api.computerWolStatus(detail.id))
    } catch {
      /* keep previous */
    }
  }, [detail, user])

  const checkPing = useCallback(async () => {
    if (!detail) return
    // Do not no-op when busy — previous auto-ping used to swallow the button click.
    setPingBusy(true)
    try {
      const r = await api.pingComputer(detail.id)
      setPingResult(r)
      onChangedRef.current?.()
      if (!r.checked) {
        toast.warn(r.message || t('computerDetail.pingUnknown'))
      }
    } catch (e) {
      toast.error(e instanceof Error ? e.message : t('common.error'))
    } finally {
      setPingBusy(false)
    }
  }, [detail, t, toast])

  // Cache is last known only. Never mark it checked — that looked like a live ICMP reply.
  useEffect(() => {
    setPingResult(null)
  }, [detail?.id])

  // Live ping after first paint so ICMP does not compete with the detail request.
  useEffect(() => {
    if (!detail?.id) return
    let cancelled = false
    const tid = window.setTimeout(() => {
      if (cancelled) return
      setPingBusy(true)
      void api
        .pingComputer(detail.id)
        .then((r) => {
          if (cancelled) return
          setPingResult(r)
          onChangedRef.current?.()
        })
        .catch((e: unknown) => {
          if (cancelled) return
          toast.error(e instanceof Error ? e.message : t('common.error'))
        })
        .finally(() => {
          if (!cancelled) setPingBusy(false)
        })
    }, 150)
    return () => {
      cancelled = true
      window.clearTimeout(tid)
    }
  }, [detail?.id, t, toast])

  const cachedOnline = (detail?.ping_status || '').toLowerCase() === 'online'
  const cachedOffline = (detail?.ping_status || '').toLowerCase() === 'offline'
  const liveOnline = pingResult?.checked === true && pingResult.online === true
  const liveOffline = pingResult?.checked === true && pingResult.online === false
  const isOnline = !pingBusy && (liveOnline || (pingResult == null && cachedOnline))
  const isOffline = !pingBusy && (liveOffline || (pingResult == null && cachedOffline))
  const canShowWake =
    Boolean(wolStatus?.user_may_wake) &&
    Boolean(wolStatus?.can_wake) &&
    !wolStatus?.force_disabled &&
    isOffline

  const wakePc = useCallback(async () => {
    if (!detail || !wolStatus?.user_may_wake || wolBusy || !isOffline) return
    const mac = detail.mac_primary ?? '—'
    const ok = await ask({
      title: t('computerDetail.wolWake'),
      body: t('computerDetail.wolWakeConfirm', { hostname: detail.hostname, mac }),
      confirmLabel: t('common.confirm'),
    })
    if (!ok) return
    setWolBusy(true)
    try {
      const res = await api.wakeComputer(detail.id)
      if (res.ok) toast.ok(t('computerDetail.wolOk', { sent: res.sent }))
      else toast.error(res.message || t('computerDetail.wolFailed'))
      await refreshWol()
      void checkPing()
    } catch (e) {
      toast.error(e instanceof Error ? e.message : t('computerDetail.wolFailed'))
      await refreshWol()
    } finally {
      setWolBusy(false)
    }
  }, [ask, detail, wolStatus?.user_may_wake, wolBusy, isOffline, refreshWol, checkPing, t, toast])

  if (!computerId) return null

  return createPortal(
    <div
      className={`fixed inset-0 ${overlayZClass} flex items-stretch justify-center bg-[color-mix(in_srgb,var(--color-bg)_50%,black)] p-0 sm:items-center sm:p-3`}
      role="dialog"
      aria-modal
      onClick={onClose}
    >
      <div
        className="pc-card-shell app-card flex w-full max-w-none flex-col overflow-hidden rounded-none border-0 p-3 pb-[max(0.75rem,env(safe-area-inset-bottom))] pt-[max(0.5rem,env(safe-area-inset-top))] shadow-none sm:rounded-xl sm:border sm:border-[var(--color-border)] sm:p-4"
        onClick={(e) => e.stopPropagation()}
      >
        {loading && !detail ? (
          <div className="py-12 text-center text-[var(--color-fg-muted)]">{t('computerDetail.loading')}</div>
        ) : !detail ? (
          <div className="py-8">
            <p className="text-center text-sm text-[var(--color-fg-muted)]">{t('computerDetail.noData')}</p>
            <button type="button" className="app-btn app-btn-secondary mt-4" onClick={onClose}>
              {t('computerDetail.close')}
            </button>
          </div>
        ) : detail ? (
          <>
            <div className="flex shrink-0 items-start justify-between gap-3 border-b border-[var(--color-border)] pb-2">
              <div className="min-w-0 pr-2">
                <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
                  <h2 className="text-base font-semibold text-[var(--color-fg)]">{detail.hostname}</h2>
                  {(user?.is_superuser ? allTags.filter((tg) => selectedTagIds.includes(tg.id)) : (detail.tags ?? [])).map(
                    (tg) => {
                      const pill = tagPillProps(tg)
                      return (
                        <span key={tg.id} className={`inline-flex items-center gap-1 ${pill.className}`} style={pill.style}>
                          {tg.name}
                          {user?.is_superuser ? (
                            <button
                              type="button"
                              className="leading-none text-[var(--color-fg-muted)] hover:text-[var(--color-fg)]"
                              aria-label={tg.name}
                              onClick={() => removeTag(tg.id)}
                            >
                              ×
                            </button>
                          ) : null}
                        </span>
                      )
                    },
                  )}
                  {user?.is_superuser ? (
                    allTags.length === 0 ? (
                      <span className="text-xs text-[var(--color-fg-muted)]">
                        {t('computerDetail.tagsDirectoryEmpty')}{' '}
                        <Link to="/settings/tags" className="font-medium text-blue-700 underline underline-offset-2">
                          {t('computerDetail.tagsPage')}
                        </Link>
                      </span>
                    ) : (
                      <select
                        className="rounded-md border border-[var(--color-border)] bg-[var(--color-surface)] px-2 py-1 text-xs text-[var(--color-fg)]"
                        value=""
                        aria-label={t('computerDetail.addTag')}
                        onChange={(e) => {
                          const id = Number(e.target.value)
                          if (id) addTag(id)
                        }}
                      >
                        <option value="">{t('computerDetail.addTag')}</option>
                        {allTags
                          .filter((tg) => !selectedTagIds.includes(tg.id))
                          .map((tg) => (
                            <option key={tg.id} value={tg.id}>
                              {tg.name}
                            </option>
                          ))}
                      </select>
                    )
                  ) : null}
                </div>
                <p className="mt-0.5 truncate text-xs text-[var(--color-fg-muted)]">
                  {detail.manufacturer} {detail.model} · {detail.serial_number ?? t('computerDetail.noSerial')}
                  {detail.location ? ` · ${detail.location}` : ''}
                </p>
                <ComputerZabbixStatus hostname={detail.hostname} />
              </div>
              <button
                type="button"
                className="shrink-0 rounded-lg border border-[var(--color-border)] p-1.5 text-[var(--color-fg-muted)] hover:bg-[var(--color-surface-muted)] hover:text-[var(--color-fg)]"
                onClick={onClose}
                aria-label={t('computerDetail.close')}
              >
                <IconClose className="h-4 w-4" />
              </button>
            </div>

            <div
              role="tablist"
              aria-label={t('computerDetail.tabsLabel')}
              className="pc-card-tabs"
            >
              {(
                [
                  ['hardware', t('computerDetail.tabHardware'), null],
                  ['peripherals', t('computerDetail.tabPeripherals'), detail.peripheral_count || 0],
                  ['software', t('computerDetail.tabSoftware'), softwareTotal],
                ] as const
              ).map(([id, label, count]) => {
                const active = cardTab === id
                return (
                  <button
                    key={id}
                    type="button"
                    role="tab"
                    id={`pc-card-tab-${id}`}
                    aria-selected={active}
                    aria-controls={`pc-card-pane-${id}`}
                    className={`pc-card-tab${active ? ' is-active' : ''}`}
                    onClick={() => setCardTab(id)}
                  >
                    <span className="pc-card-tab-label">{label}</span>
                    {count != null ? <span className="pc-card-tab-count">{count}</span> : null}
                  </button>
                )
              })}
            </div>

            {cardTab === 'hardware' ? (
            <div
              key="hardware"
              id="pc-card-pane-hardware"
              role="tabpanel"
              aria-labelledby="pc-card-tab-hardware"
              className="pc-card-pane app-scroll mt-2 min-h-0 flex-1 space-y-2 overflow-y-auto pr-1"
            >
              <div className="pc-hardware-layout">
              <section className="pc-hardware">
                <div className="pc-hardware-lead">
                <h3 className="shrink-0 text-sm font-medium text-[var(--color-fg)]">
                  {t('computerDetail.systemAndHardware')}
                </h3>
                {hardwarePlate ? (
                  <PcHardwareSketch
                    laptop={hardwarePlate.laptop}
                    osLine={hardwarePlate.osLine}
                    activation={hardwarePlate.activation}
                    activationTone={hardwarePlate.activationTone}
                    specs={hardwarePlate.specs}
                  />
                ) : null}
                </div>
                <div className="pc-hardware-rest">
                <dl className="pc-fact-grid">
                  {agentExtras?.bios ? (
                    <div className="pc-fact-wide">
                      <dt>{t('computerDetail.bios')}</dt>
                      <dd>{agentExtras.bios}</dd>
                    </div>
                  ) : null}
                  {agentExtras?.primaryUser ? (
                    <div className="min-w-0 sm:col-span-2">
                      <dt className="text-[var(--color-fg-muted)]">{t('computerDetail.user')}</dt>
                      <dd className="break-words text-[var(--color-fg)]">{agentExtras.primaryUser}</dd>
                    </div>
                  ) : null}
                  {agentExtras?.gateways.length ? (
                    <div className="min-w-0">
                      <dt className="text-[var(--color-fg-muted)]">{t('computerDetail.gateway')}</dt>
                      <dd className="font-mono text-sm text-[var(--color-fg)]">{agentExtras.gateways.join(', ')}</dd>
                    </div>
                  ) : null}
                  {agentExtras?.dnsV4.length ? (
                    <div className="min-w-0 sm:col-span-2">
                      <dt className="text-[var(--color-fg-muted)]">{t('computerDetail.dns')}</dt>
                      <dd className="font-mono text-sm text-[var(--color-fg)]">{agentExtras.dnsV4.join(' · ')}</dd>
                    </div>
                  ) : null}
                  {agentExtras?.wifiSsid ? (
                    <div className="min-w-0 sm:col-span-2">
                      <dt className="text-[var(--color-fg-muted)]">{t('computerDetail.wifi')}</dt>
                      <dd className="text-[var(--color-fg)]">{agentExtras.wifiSsid}</dd>
                    </div>
                  ) : null}
                  {agentExtras?.securityHint ? (
                    <div className="min-w-0 sm:col-span-2">
                      <dt className="text-[var(--color-fg-muted)]">{t('computerDetail.security')}</dt>
                      <dd className="text-[var(--color-fg)]">{agentExtras.securityHint}</dd>
                    </div>
                  ) : null}
                  {agentExtras?.localAdmins.length ? (
                    <div className="min-w-0 sm:col-span-2">
                      <dt className="text-[var(--color-fg-muted)]">{t('computerDetail.localAdmins')}</dt>
                      <dd className="break-words font-mono text-sm text-[var(--color-fg)]">
                        {agentExtras.localAdmins.join(', ')}
                      </dd>
                    </div>
                  ) : null}
                  {agentExtras?.batteryHealthPercent != null ? (
                    <div className="min-w-0">
                      <dt className="text-[var(--color-fg-muted)]">{t('computerDetail.batteryHealth')}</dt>
                      <dd className="text-[var(--color-fg)]">{agentExtras.batteryHealthPercent}%</dd>
                    </div>
                  ) : null}
                  {agentExtras?.uptimeHours != null ? (
                    <div className="min-w-0">
                      <dt className="text-[var(--color-fg-muted)]">{t('computerDetail.uptime')}</dt>
                      <dd className="text-[var(--color-fg)]">{t('computerDetail.uptimeHours', { n: agentExtras.uptimeHours })}</dd>
                    </div>
                  ) : null}
                  {agentExtras?.timezone ? (
                    <div className="min-w-0">
                      <dt className="text-[var(--color-fg-muted)]">{t('computerDetail.timezone')}</dt>
                      <dd className="text-[var(--color-fg)]">{agentExtras.timezone}</dd>
                    </div>
                  ) : null}
                  {agentExtras?.firewall ? (
                    <div className="min-w-0">
                      <dt className="text-[var(--color-fg-muted)]">{t('computerDetail.firewall')}</dt>
                      <dd className="text-[var(--color-fg)]">{agentExtras.firewall}</dd>
                    </div>
                  ) : null}
                  {agentExtras?.defenderHint ? (
                    <div className="min-w-0">
                      <dt className="text-[var(--color-fg-muted)]">{t('computerDetail.defender')}</dt>
                      <dd className="text-[var(--color-fg)]">{agentExtras.defenderHint}</dd>
                    </div>
                  ) : null}
                  {agentExtras?.screenResolution ? (
                    <div className="min-w-0">
                      <dt className="text-[var(--color-fg-muted)]">{t('computerDetail.resolution')}</dt>
                      <dd className="font-mono text-sm text-[var(--color-fg)]">{agentExtras.screenResolution}</dd>
                    </div>
                  ) : null}
                  {agentExtras?.securityPosture ? (
                    <div className="min-w-0 sm:col-span-2">
                      <dt className="text-[var(--color-fg-muted)]">{t('computerDetail.securityPosture')}</dt>
                      <dd className="font-medium text-amber-700">{agentExtras.securityPosture}</dd>
                    </div>
                  ) : null}
                  {agentExtras?.loggedOnUsers.length ? (
                    <div className="min-w-0 sm:col-span-2">
                      <dt className="text-[var(--color-fg-muted)]">{t('computerDetail.loggedOnUsers')}</dt>
                      <dd className="font-mono text-sm text-[var(--color-fg)]">{agentExtras.loggedOnUsers.join(', ')}</dd>
                    </div>
                  ) : null}
                </dl>
                <div className="mt-3 grid grid-cols-1 gap-3 border-t border-[var(--color-border)] pt-3 sm:grid-cols-2">
                  <div className="min-w-0">
                    <div className="text-sm font-medium text-[var(--color-fg)]">
                      {t('computerDetail.windowsPatches')}
                      {agentExtras && agentExtras.patchTotal > agentExtras.patchIds.length
                        ? ` · ${agentExtras.patchTotal}`
                        : ''}
                    </div>
                    <div className="mt-1.5 flex flex-wrap gap-1">
                      {agentExtras && agentExtras.patchIds.length > 0 ? (
                        agentExtras.patchIds.map((kb) => (
                          <span
                            key={kb}
                            className="rounded bg-[var(--color-surface-muted)] px-1.5 py-0.5 font-mono text-xs text-[var(--color-fg)]"
                          >
                            {kb}
                          </span>
                        ))
                      ) : (
                        <span className="text-xs text-[var(--color-fg-muted)]">{t('computerDetail.noData')}</span>
                      )}
                    </div>
                  </div>
                  <div className="min-w-0">
                    <div className="text-sm font-medium text-[var(--color-fg)]">
                      {t('computerDetail.officeVersions')}
                    </div>
                    <div className="mt-1.5 flex flex-wrap gap-1">
                      {agentExtras && agentExtras.office.length > 0 ? (
                        agentExtras.office.map((o, i) => (
                          <span
                            key={i}
                            className="rounded border border-[var(--color-border)] bg-[var(--color-surface)] px-1.5 py-0.5 text-xs text-[var(--color-fg)]"
                            title={o.path ?? undefined}
                          >
                            {o.label}
                          </span>
                        ))
                      ) : (
                        <span className="text-xs text-[var(--color-fg-muted)]">{t('computerDetail.noData')}</span>
                      )}
                    </div>
                  </div>
                </div>
                {user?.is_superuser ? (
                  <div className="mt-2">
                    <div className="grid grid-cols-1 gap-2 sm:grid-cols-[minmax(0,9rem)_1fr] sm:items-start">
                      <div className="min-w-0">
                        <label className="text-xs text-[var(--color-fg-muted)]">
                          {t('computerDetail.locationRoom')}
                        </label>
                        <input
                          className="mt-1.5 w-full rounded-lg border border-[var(--color-border)] bg-[var(--color-surface-muted)]/50 px-2.5 py-1.5 text-sm text-[var(--color-fg)] transition focus:border-zinc-500 focus:bg-[var(--color-surface)] focus:ring-2 focus:ring-blue-500/20"
                          value={locationDraft}
                          onChange={(e) => setLocationDraft(e.target.value)}
                          placeholder={t('computerDetail.locationPlaceholder')}
                        />
                      </div>
                      <div className="min-w-0">
                        <label className="text-xs text-[var(--color-fg-muted)]">
                          {t('computerDetail.note')}
                        </label>
                        <input
                          className="mt-1.5 w-full rounded-lg border border-[var(--color-border)] bg-[var(--color-surface-muted)]/50 px-2.5 py-1.5 text-sm text-[var(--color-fg)] transition focus:border-zinc-500 focus:bg-[var(--color-surface)] focus:ring-2 focus:ring-blue-500/20"
                          value={notesDraft}
                          onChange={(e) => setNotesDraft(e.target.value)}
                          placeholder="…"
                        />
                      </div>
                    </div>
                  </div>
                ) : null}
                </div>
              </section>

              <aside className="pc-disk-rail" aria-label={t('computerDetail.disks')}>
                <h3 className="shrink-0 text-sm font-medium text-[var(--color-fg)]">{t('computerDetail.disks')}</h3>
                {(detail.disks?.length ?? 0) > 0 ? (
                  <div className="pc-disk-list mt-2">
                    {(detail.disks ?? []).map((d, i) => {
                      const pct =
                        d.used_percent != null && Number.isFinite(d.used_percent)
                          ? Math.max(0, Math.min(100, Math.round(d.used_percent)))
                          : null
                      const tone =
                        pct == null ? 'muted' : pct >= 90 ? 'bad' : pct >= 75 ? 'warn' : 'ok'
                      const usedGb =
                        d.total_gb != null && d.free_gb != null
                          ? Math.max(0, d.total_gb - d.free_gb)
                          : null
                      return (
                        <div key={`${d.mount}-${i}`} className="pc-disk-row">
                          <div className="pc-disk-meta">
                            <span className="pc-disk-mount">{d.mount}</span>
                            {d.label ? (
                              <span className="pc-disk-label" title={d.label}>
                                {d.label}
                              </span>
                            ) : null}
                            <span className="pc-disk-stats">
                              {usedGb != null && d.total_gb != null
                                ? `${t('computerDetail.gb', { n: usedGb.toFixed(0) })} / ${t('computerDetail.gb', { n: d.total_gb.toFixed(0) })}`
                                : d.total_gb != null
                                  ? t('computerDetail.gb', { n: d.total_gb.toFixed(1) })
                                  : '—'}
                              {d.free_gb != null
                                ? ` · ${t('computerDetail.free')} ${t('computerDetail.gb', { n: d.free_gb.toFixed(0) })}`
                                : ''}
                              {pct != null ? ` · ${pct}%` : ''}
                            </span>
                          </div>
                          <div
                            className={`pc-disk-bar pc-disk-bar-${tone}`}
                            role="progressbar"
                            aria-valuemin={0}
                            aria-valuemax={100}
                            aria-valuenow={pct ?? undefined}
                            aria-label={d.mount}
                          >
                            <div
                              className="pc-disk-bar-fill"
                              style={{ width: `${pct ?? 0}%` }}
                            />
                          </div>
                        </div>
                      )
                    })}
                  </div>
                ) : (
                  <p className="mt-2 text-sm text-[var(--color-fg-muted)]">
                    {t('computerDetail.noDiskData')}
                  </p>
                )}
                {agentExtras && agentExtras.physicalDisks.length > 0 ? (
                  <div className="pc-disk-life">
                    <div className="pc-disk-life-title">{t('computerDetail.media')}</div>
                    <div className="pc-media-list">
                      {agentExtras.physicalDisks.map((pd, i) => {
                        const life =
                          pd.healthPercent != null && Number.isFinite(pd.healthPercent)
                            ? Math.max(0, Math.min(100, Math.round(pd.healthPercent)))
                            : null
                        const wear =
                          pd.wearPercent != null && Number.isFinite(pd.wearPercent)
                            ? Math.max(0, Math.min(100, Math.round(pd.wearPercent)))
                            : null
                        const remaining = life ?? (wear != null ? Math.max(0, 100 - wear) : null)
                        const tone: 'good' | 'caution' | 'bad' | 'unknown' =
                          pd.health === 'good' ||
                          pd.health === 'caution' ||
                          pd.health === 'bad' ||
                          pd.health === 'unknown'
                            ? pd.health
                            : remaining == null
                              ? 'unknown'
                              : remaining <= 5
                                ? 'bad'
                                : remaining <= 20
                                  ? 'caution'
                                  : 'good'
                        const meterTone =
                          remaining == null
                            ? null
                            : remaining <= 5
                              ? 'bad'
                              : remaining <= 20
                                ? 'caution'
                                : 'good'
                        const healthLabel = {
                          good: t('computerDetail.diskHealth.good'),
                          caution: t('computerDetail.diskHealth.caution'),
                          bad: t('computerDetail.diskHealth.bad'),
                          unknown: t('computerDetail.diskHealth.unknown'),
                        } as const
                        const mediaLine = [pd.media, pd.sizeGb != null ? t('computerDetail.gb', { n: pd.sizeGb }) : '']
                          .filter(Boolean)
                          .join(' · ')
                        return (
                          <article key={`${pd.name}-${i}`} className={`pc-media-card pc-media-card-${tone}`}>
                            <div className="pc-media-head">
                              <div className="pc-media-id">
                                <span className="pc-media-name" title={pd.name}>
                                  {pd.name}
                                </span>
                                {mediaLine ? <span className="pc-media-type">{mediaLine}</span> : null}
                              </div>
                              <div className="pc-media-state">
                                <span className="pc-media-kicker">{t('computerDetail.diskState')}</span>
                                <span className={`pc-media-pill pc-media-pill-${tone}`}>{healthLabel[tone]}</span>
                              </div>
                            </div>
                            {remaining != null ? (
                              <div className="pc-media-meter">
                                <div className="pc-media-meter-meta">
                                  <span>{t('computerDetail.diskLifeCaption')}</span>
                                  <span className={`pc-media-health pc-media-health-${meterTone}`}>{remaining}%</span>
                                </div>
                                <div
                                  className={`pc-disk-bar pc-disk-bar-${meterTone}`}
                                  role="progressbar"
                                  aria-valuemin={0}
                                  aria-valuemax={100}
                                  aria-valuenow={remaining}
                                  aria-label={`${pd.name}: ${t('computerDetail.diskLifeCaption')} ${remaining}%`}
                                >
                                  <div className="pc-disk-bar-fill" style={{ width: `${remaining}%` }} />
                                </div>
                              </div>
                            ) : null}
                            {pd.temperatureC != null || pd.powerOnHours != null ? (
                              <dl className="pc-media-stats">
                                {pd.temperatureC != null ? (
                                  <div>
                                    <dt>{t('computerDetail.diskTemp')}</dt>
                                    <dd>{pd.temperatureC}°C</dd>
                                  </div>
                                ) : null}
                                {pd.powerOnHours != null ? (
                                  <div>
                                    <dt>{t('computerDetail.diskHours')}</dt>
                                    <dd>{t('computerDetail.diskHoursValue', { n: pd.powerOnHours })}</dd>
                                  </div>
                                ) : null}
                              </dl>
                            ) : null}
                          </article>
                        )
                      })}
                    </div>
                    {agentExtras.batteryPercent != null ? (
                      <p className="mt-2 text-xs text-[var(--color-fg-muted)]">
                        {t('computerDetail.battery', { n: agentExtras.batteryPercent })}
                      </p>
                    ) : null}
                  </div>
                ) : null}

              </aside>
              </div>

              {agentExtras &&
              (agentExtras.monitors.length ||
                agentExtras.ramModules.length ||
                agentExtras.listeningPortsCount != null ||
                agentExtras.scheduledTasksCount != null ||
                agentExtras.hardErrorsCount != null ||
                agentExtras.problemDevicesCount != null ||
                agentExtras.sharesCount != null ||
                agentExtras.usbHistoryCount != null ||
                agentExtras.localUsersEnabled != null ||
                agentExtras.deviceDriversCount != null ||
                agentExtras.firewallRulesCount != null ||
                agentExtras.expiringCerts.length) ? (
                <div className="space-y-2 border-t border-[var(--color-border)] pt-3">
                  <div className="text-sm font-medium text-[var(--color-fg)]">{t('computerDetail.fullAudit')}</div>
                  {agentExtras.monitors.length ? (
                    <div className="text-sm">
                      <span className="text-[var(--color-fg-muted)]">{t('computerDetail.monitors')}: </span>
                      <span className="text-[var(--color-fg)]">{agentExtras.monitors.join(' · ')}</span>
                    </div>
                  ) : null}
                  {agentExtras.ramModules.length ? (
                    <div className="text-sm">
                      <span className="text-[var(--color-fg-muted)]">{t('computerDetail.ramModules')}: </span>
                      <span className="font-mono text-sm text-[var(--color-fg)]">{agentExtras.ramModules.join(' · ')}</span>
                    </div>
                  ) : null}
                  <div className="flex flex-wrap gap-2 text-sm">
                    {agentExtras.listeningPortsCount != null ? (
                      <span className="rounded-md bg-[var(--color-surface-muted)] px-2 py-0.5 text-[var(--color-fg)]">
                        {t('computerDetail.listeningPorts', { n: agentExtras.listeningPortsCount })}
                      </span>
                    ) : null}
                    {agentExtras.scheduledTasksCount != null ? (
                      <span className="rounded-md bg-[var(--color-surface-muted)] px-2 py-0.5 text-[var(--color-fg)]">
                        {t('computerDetail.scheduledTasks', { n: agentExtras.scheduledTasksCount })}
                      </span>
                    ) : null}
                    {agentExtras.hardErrorsCount != null ? (
                      <span className="rounded-md bg-amber-50 px-2 py-0.5 text-amber-950">
                        {t('computerDetail.hardErrors', { n: agentExtras.hardErrorsCount })}
                      </span>
                    ) : null}
                    {agentExtras.problemDevicesCount != null ? (
                      <span className="rounded-md bg-amber-50 px-2 py-0.5 text-amber-950">
                        {t('computerDetail.problemDevices', { n: agentExtras.problemDevicesCount })}
                      </span>
                    ) : null}
                    {agentExtras.deviceDriversCount != null ? (
                      <span className="rounded-md bg-[var(--color-surface-muted)] px-2 py-0.5 text-[var(--color-fg)]">
                        {t('computerDetail.deviceDrivers', { n: agentExtras.deviceDriversCount })}
                      </span>
                    ) : null}
                    {agentExtras.firewallRulesCount != null ? (
                      <span className="rounded-md bg-[var(--color-surface-muted)] px-2 py-0.5 text-[var(--color-fg)]">
                        {t('computerDetail.firewallRules', { n: agentExtras.firewallRulesCount })}
                      </span>
                    ) : null}
                    {agentExtras.localUsersEnabled != null ? (
                      <span className="rounded-md bg-[var(--color-surface-muted)] px-2 py-0.5 text-[var(--color-fg)]">
                        {t('computerDetail.localUsers', { n: agentExtras.localUsersEnabled })}
                      </span>
                    ) : null}
                    {agentExtras.sharesCount != null ? (
                      <span className="rounded-md bg-[var(--color-surface-muted)] px-2 py-0.5 text-[var(--color-fg)]">
                        {t('computerDetail.shares', { n: agentExtras.sharesCount })}
                      </span>
                    ) : null}
                    {agentExtras.usbHistoryCount != null ? (
                      <span className="rounded-md bg-[var(--color-surface-muted)] px-2 py-0.5 text-[var(--color-fg)]">
                        {t('computerDetail.usbHistory', { n: agentExtras.usbHistoryCount })}
                      </span>
                    ) : null}
                  </div>
                  {agentExtras.expiringCerts.length ? (
                    <div className="text-sm">
                      <span className="text-[var(--color-fg-muted)]">{t('computerDetail.expiringCerts')}: </span>
                      <span className="text-[var(--color-fg)]">
                        {agentExtras.expiringCerts
                          .map((c) => `${c.subject.replace(/^CN=/, '')} (${c.daysLeft}d)`)
                          .join(', ')}
                      </span>
                    </div>
                  ) : null}
                </div>
              ) : null}
            </div>
            ) : (
            <div
              key={cardTab}
              id={`pc-card-pane-${cardTab}`}
              role="tabpanel"
              aria-labelledby={`pc-card-tab-${cardTab}`}
              className="pc-card-pane mt-2 flex h-0 min-h-0 flex-1 basis-0 overflow-hidden"
            >
              <section
                className={`min-h-0 min-w-0 flex-1 flex-col overflow-hidden ${cardTab === 'software' ? 'flex' : 'hidden'}`}
              >
                <label className="pc-sw-find">
                  <IconSearch className="pc-sw-find-icon" />
                  <input
                    type="search"
                    placeholder={t('computerDetail.softwareSearch')}
                    value={swFilter}
                    onChange={(e) => setSwFilter(e.target.value)}
                    className="pc-sw-find-input"
                    aria-label={t('computerDetail.softwareSearch')}
                  />
                </label>
                <p className="mt-1 shrink-0 text-xs text-[var(--color-fg-muted)]">
                  {softwareLoading
                    ? t('computerDetail.softwareLoading')
                    : t('computerDetail.shownCount', {
                        shown: filteredSoftware.length,
                        total: softwareTotal,
                      })}
                </p>
                <ul className="pc-inv-list">
                  {softwareLoading && softwareSafe.length === 0 ? (
                    <li className="px-3 py-4 text-[var(--color-fg-muted)]">{t('computerDetail.loading')}</li>
                  ) : softwareSafe.length === 0 ? (
                    <li className="px-3 py-4 text-[var(--color-fg-muted)]">{t('computerDetail.noRecords')}</li>
                  ) : filteredSoftware.length === 0 ? (
                    <li className="px-3 py-4 text-[var(--color-fg-muted)]">{t('computerDetail.noSearchMatches')}</li>
                  ) : (
                    filteredSoftware.map((s, i) => (
                      <li key={`${s.name}-${i}`} title={s.version ? `${s.name} ${s.version}` : s.name}>
                        <div className="pc-sw-row">
                          <span className="pc-sw-name">{s.name}</span>
                          {s.version ? <span className="pc-sw-ver">{s.version}</span> : null}
                        </div>
                      </li>
                    ))
                  )}
                </ul>
              </section>

              <section
                className={`min-h-0 min-w-0 flex-1 flex-col overflow-hidden ${cardTab === 'peripherals' ? 'flex' : 'hidden'}`}
              >
                {!peripheralGroups.length ? (
                  <p className="pc-kind-empty">{t('computerDetail.noPeripheralData')}</p>
                ) : (
                  <div className="pc-kind-scroll">
                    {peripheralGroups.map((g) => {
                      const kindLabel = peripheralKindLabel(g.kind, t)
                      return (
                        <section key={g.kind} className="pc-kind-group" aria-label={kindLabel}>
                          <header className="pc-kind-head">
                            <span>{kindLabel}</span>
                            <span className="pc-kind-count">{g.items.length}</span>
                          </header>
                          <ul>
                            {g.items.map((p, i) => (
                              <li key={`${p.kind}-${p.name}-${i}`} title={p.name}>
                                {p.name}
                              </li>
                            ))}
                          </ul>
                        </section>
                      )
                    })}
                  </div>
                )}
              </section>
            </div>
            )}

            <div className="mt-2 flex shrink-0 flex-wrap items-center justify-between gap-2 border-t border-[var(--color-border)] pt-2">
              <div className="flex min-w-0 flex-wrap items-center gap-2 text-sm">
                {pingBusy ? (
                  <span className="text-[var(--color-fg-muted)]">{t('computerDetail.pingChecking')}</span>
                ) : liveOnline ? (
                  <span className="inline-flex items-center gap-1.5 font-medium text-emerald-700">
                    <span className="h-2 w-2 rounded-full bg-emerald-500" aria-hidden />
                    {t('computerDetail.pingOnline')}
                  </span>
                ) : liveOffline ? (
                  <span className="inline-flex items-center gap-1.5 font-medium text-rose-700">
                    <span className="h-2 w-2 rounded-full bg-rose-500" aria-hidden />
                    {t('computerDetail.pingOffline')}
                  </span>
                ) : cachedOnline ? (
                  <span className="inline-flex items-center gap-1.5 text-[var(--color-fg-muted)]">
                    <span className="h-2 w-2 rounded-full bg-emerald-400/70" aria-hidden />
                    {t('computerDetail.pingCachedOnline')}
                  </span>
                ) : cachedOffline ? (
                  <span className="inline-flex items-center gap-1.5 text-[var(--color-fg-muted)]">
                    <span className="h-2 w-2 rounded-full bg-rose-400/70" aria-hidden />
                    {t('computerDetail.pingCachedOffline')}
                  </span>
                ) : (
                  <span className="inline-flex items-center gap-1.5 text-[var(--color-fg-muted)]">
                    <span className="h-2 w-2 rounded-full bg-slate-300" aria-hidden />
                    {detail.ip_address
                      ? t('computerDetail.pingIp', { ip: detail.ip_address })
                      : t('computerDetail.pingUnknown')}
                  </span>
                )}
                {pingResult?.ip_address ? (
                  <span className="font-mono text-sm text-[var(--color-fg-muted)]">{pingResult.ip_address}</span>
                ) : null}
                {user?.is_superuser || user?.role === 'editor' ? (
                  <button
                    type="button"
                    className="app-btn app-btn-secondary shrink-0 text-sm"
                    onClick={() => {
                      if (!detail) return
                      void api
                        .collectAgentsNow(detail.hostname)
                        .then(() => toast.ok(t('agentBundle.fleetQueued')))
                        .catch((ex) => toast.error(ex instanceof Error ? ex.message : String(ex)))
                    }}
                  >
                    {t('computerDetail.collectAgent')}
                  </button>
                ) : null}
                <button
                  type="button"
                  className="app-btn app-btn-secondary shrink-0 text-sm"
                  disabled={pingBusy}
                  onClick={() => void checkPing()}
                >
                  {pingBusy ? t('computerDetail.pingChecking') : t('computerDetail.pingCheck')}
                </button>
                {user?.is_superuser || user?.role === 'editor' ? (
                  <RemoteConnectMenu
                    hostname={detail.hostname}
                    ip={pingResult?.ip_address || detail.ip_address}
                    computerId={detail.id}
                  />
                ) : null}
                {wolStatus?.user_may_wake && wolStatus.force_disabled ? (
                  <span className="text-xs text-amber-800">{t('computerDetail.wolForceOff')}</span>
                ) : null}
                {wolStatus?.user_may_wake && !wolStatus.force_disabled && !isOnline && canShowWake ? (
                  <button
                    type="button"
                    className="app-btn app-btn-primary text-sm"
                    disabled={wolBusy}
                    onClick={() => void wakePc()}
                  >
                    {wolBusy ? t('computerDetail.wolBusy') : t('computerDetail.wolWake')}
                  </button>
                ) : null}
              </div>
              {user?.is_superuser ? (
                <button
                  type="button"
                  onClick={() => void deletePc()}
                  className="app-btn app-btn-danger shrink-0"
                  title={t('computerDetail.deletePcHint')}
                >
                  {t('computerDetail.deletePc')}
                </button>
              ) : null}
            </div>
          </>
        ) : null}
      </div>
      {confirmDialog}
    </div>,
    document.body,
  )
}
