import { type FormEvent, useEffect, useMemo, useState } from 'react'
import { Navigate } from 'react-router-dom'
import { Link } from 'react-router-dom'
import { api, type AgentBundleProfile, type AgentBundleTarget, type Computer } from '../api'
import { useAuth } from '../AuthContext'
import { CollectHoldPanel } from '../components/CollectHoldPanel'
import { InstallMeter, type InstallRunStatus } from '../components/InstallMeter'
import { PageHeader } from '../components/PageHeader'
import { Skeleton } from '../components/Skeleton'
import { AppFold } from '../components/ui/AppFold'
import { KitSegmented } from '../components/ui/kit/KitSegmented'
import { useT } from '../i18n/LocaleContext'
import { buildAgentServerUrl, schemeFromTls, type AgentUrlScheme } from '../lib/agentServerUrl'
import { useToast } from '../ToastContext'
import { EmployeePortalTabsPanel } from './EmployeePortalTabsPanel'

const MODULE_KEYS = [
  'patches',
  'network',
  'domain_sessions',
  'bitlocker',
  'tpm_secureboot',
  'antivirus',
  'startup',
  'services',
  'storage_health',
  'battery',
  'windows_features',
  'office',
  'usb_history',
  'docker_wsl',
] as const

function privateIpv4(ip: string | null | undefined): boolean {
  const match = /^(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})$/.exec((ip || '').trim())
  if (!match) return false
  const parts = match.slice(1).map(Number)
  if (parts.some((part) => part > 255)) return false
  const [a, b] = parts
  if (a === 10) return true
  if (a === 192 && b === 168) return true
  return a === 172 && b >= 16 && b <= 31
}

/** Prod/Docker = :3000 (UI+API). Dev split uses :3001 for API — take from address bar when possible. */
function defaultAgentPort(): string {
  if (typeof window === 'undefined') return '3000'
  const p = (window.location.port || '').trim()
  if (p) return p
  if (window.location.protocol === 'https:') return '443'
  return '3000'
}

/** Docker / compose bridge pools — unreachable from LAN PCs. */
function isDockerBridgeIp(ip: string): boolean {
  const m = /^172\.(1[7-9]|2\d)\.(\d{1,3})\.(\d{1,3})$/.exec(ip.trim())
  return Boolean(m)
}

/** If admin opened the panel via LAN IP/hostname, that is the URL agents must use (not Docker 172.x). */
function hostFromBrowser(): string {
  if (typeof window === 'undefined') return ''
  const h = (window.location.hostname || '').trim().toLowerCase()
  if (!h || h === 'localhost' || h === '127.0.0.1' || h === '[::1]' || h === '::1') return ''
  if (isDockerBridgeIp(h)) return ''
  return window.location.hostname.trim()
}

function usableLanIp(ip: string | null | undefined): string {
  const v = (ip || '').trim()
  if (!v || isDockerBridgeIp(v)) return ''
  return v
}

export function AgentBundlePage() {
  const t = useT()
  const toast = useToast()
  const { user, loading: authLoading } = useAuth()
  const [serverHost, setServerHost] = useState(() => hostFromBrowser())
  const [lanCandidates, setLanCandidates] = useState<string[]>([])
  const [lanLoading, setLanLoading] = useState(true)
  const [serverPort, setServerPort] = useState(() => defaultAgentPort())
  const [platform, setPlatform] = useState<AgentBundleTarget>('windows')
  const [bundlePane, setBundlePane] = useState<'build' | 'install' | 'fleet' | 'portal'>('build')
  const [level, setLevel] = useState<AgentBundleProfile>('full')
  const [tokenLabel, setTokenLabel] = useState('CORAX deploy')
  const [scheduleEnabled, setScheduleEnabled] = useState(false)
  const [auditIntervalSec, setAuditIntervalSec] = useState(60)
  const [installCommand, setInstallCommand] = useState('')
  const [installToken, setInstallToken] = useState('')
  const [sshHost, setSshHost] = useState('')
  const [sshPort, setSshPort] = useState('22')
  const [sshUser, setSshUser] = useState('root')
  const [sshPassword, setSshPassword] = useState('')
  const [sshBusy, setSshBusy] = useState(false)
  const [sshRun, setSshRun] = useState<InstallRunStatus>('idle')
  const [sshOutput, setSshOutput] = useState('')
  const [winMethod, setWinMethod] = useState<'winrm' | 'smb'>('smb')
  const [installScope, setInstallScope] = useState<'one' | 'selected' | 'all'>('one')
  const [pickedIds, setPickedIds] = useState<number[]>([])
  const [fleetPcs, setFleetPcs] = useState<Computer[]>([])
  const [winHost, setWinHost] = useState('')
  const [winPort, setWinPort] = useState('5985')
  const [winUser, setWinUser] = useState('')
  const [winPassword, setWinPassword] = useState('')
  const [winBusy, setWinBusy] = useState(false)
  const [winRun, setWinRun] = useState<InstallRunStatus>('idle')
  const [winOutput, setWinOutput] = useState('')
  const [scheduleMode, setScheduleMode] = useState<'DAILY' | 'WEEKLY' | 'MONTHLY'>('WEEKLY')
  const [scheduleTime, setScheduleTime] = useState('09:00')
  const [fleetMode, setFleetMode] = useState<'on_demand' | 'daily' | 'weekly'>('on_demand')
  const [fleetTime, setFleetTime] = useState('09:00')
  const [fleetWeekday, setFleetWeekday] = useState(0)
  const [helpdeskShortcut, setHelpdeskShortcut] = useState(false)
  const [fleetBusy, setFleetBusy] = useState(false)
  const [fleetHeld, setFleetHeld] = useState(false)
  const [modules, setModules] = useState<Record<string, boolean>>(() =>
    Object.fromEntries(MODULE_KEYS.map((k) => [k, true])),
  )
  const [fleetModules, setFleetModules] = useState<Record<string, boolean>>(() =>
    Object.fromEntries(MODULE_KEYS.map((k) => [k, k !== 'windows_features'])),
  )
  const [busy, setBusy] = useState(false)
  const [urlScheme, setUrlScheme] = useState<AgentUrlScheme>(() =>
    typeof window !== 'undefined' && window.location.protocol === 'https:' ? 'https' : 'http',
  )

  const serverUrl = useMemo(
    () => buildAgentServerUrl(serverHost, serverPort, urlScheme),
    [serverHost, serverPort, urlScheme],
  )

  useEffect(() => {
    setInstallCommand('')
  }, [serverUrl, auditIntervalSec])

  useEffect(() => {
    if (platform !== 'windows' || installScope === 'one') return
    let cancelled = false
    void api
      .computers({ limit: 500, platform: 'windows', sort: 'host', sort_dir: 'asc' })
      .then((page) => {
        if (!cancelled) setFleetPcs(page.items)
      })
      .catch(() => {
        if (!cancelled) setFleetPcs([])
      })
    return () => {
      cancelled = true
    }
  }, [platform, installScope])

  useEffect(() => {
    if (authLoading || !user?.is_superuser) return
    let cancelled = false
    void api
      .tlsStatus()
      .then((st) => {
        if (cancelled) return
        setUrlScheme(schemeFromTls(st.agent_scheme, st.active, st.enabled))
      })
      .catch(() => {
        /* keep browser protocol fallback */
      })
    return () => {
      cancelled = true
    }
  }, [authLoading, user?.is_superuser])

  useEffect(() => {
    if (authLoading || !user?.is_superuser) return
    let cancelled = false
    void api.agentCollectPolicy().then((policy) => {
      if (cancelled) return
      setFleetMode(policy.mode)
      setFleetTime(policy.time_hhmm || '09:00')
      setFleetWeekday(policy.weekday ?? 0)
      setHelpdeskShortcut(Boolean(policy.helpdesk_shortcut))
      if (policy.modules) {
        setFleetModules((prev) => ({ ...prev, ...policy.modules }))
      }
    }).catch(() => {
      /* policy appears after the API migration; the form keeps defaults */
    })
    return () => {
      cancelled = true
    }
  }, [authLoading, user?.is_superuser])

  useEffect(() => {
    if (authLoading || !user?.is_superuser) return
    let cancelled = false
    setLanLoading(true)
    void api
      .agentBundleLanIp()
      .then((r) => {
        if (cancelled) return
        const fromApi = (r.candidates ?? []).map((x) => usableLanIp(x)).filter(Boolean)
        const browserHost = hostFromBrowser()
        const preferred =
          usableLanIp(browserHost) || usableLanIp(r.ip) || fromApi[0] || ''
        const merged = [
          ...(preferred ? [preferred] : []),
          ...fromApi.filter((ip) => ip !== preferred),
        ]
        setLanCandidates(merged)
        setServerHost(preferred)
      })
      .catch((ex) => {
        if (cancelled) return
        const browserHost = hostFromBrowser()
        if (browserHost) {
          setServerHost(browserHost)
          setLanCandidates([browserHost])
          return
        }
        toast.error(ex instanceof Error ? ex.message : t('agentBundle.lanDetectFailed'))
      })
      .finally(() => {
        if (!cancelled) setLanLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [authLoading, t, toast, user?.is_superuser])

  const showModules = (platform === 'windows' || platform === 'linux') && level === 'custom'
  const showExtended = platform === 'windows' || platform === 'linux'
  const moduleList = useMemo(() => [...MODULE_KEYS], [])

  if (authLoading) {
    return (
      <div className="settings-page settings-page--wide" role="status" aria-busy="true">
        <Skeleton className="h-14 w-full max-w-md rounded-xl" />
        <Skeleton className="h-64 w-full rounded-xl" />
        <span className="sr-only">{t('common.loading')}</span>
      </div>
    )
  }

  if (!user?.is_superuser) {
    return <Navigate to="/" replace />
  }

  function toggleModule(key: string) {
    setModules((prev) => ({ ...prev, [key]: !prev[key] }))
  }

  function linuxPayload() {
    const label = tokenLabel.trim() || t('agentBundle.defaultTokenLabelLinux')
    return {
      server_url: buildAgentServerUrl(serverHost, serverPort, urlScheme),
      target: 'linux' as const,
      profile: showExtended ? level : ('full' as const),
      create_token: true,
      token_label: label,
      existing_token: installToken || null,
      modules: showModules ? modules : undefined,
      schedule: {
        enabled: scheduleEnabled,
        mode: scheduleMode,
        time: scheduleTime,
        weekday: 'MON' as const,
        task_name: 'CORAX-Agent-Linux',
      },
      audit_interval_seconds: auditIntervalSec,
    }
  }

  function requireServer(): boolean {
    if (!serverHost.trim()) {
      toast.error(t('agentBundle.serverHostRequired'))
      return false
    }
    if (isDockerBridgeIp(serverHost)) {
      toast.error(t('agentBundle.dockerBridgeIp'))
      return false
    }
    return true
  }

  async function onInstallCommand() {
    if (!requireServer()) return
    setBusy(true)
    try {
      const result = await api.linuxInstallCommand(linuxPayload())
      setInstallToken(result.token)
      setInstallCommand(result.command)
    } catch (ex) {
      toast.error(ex instanceof Error ? ex.message : t('agentBundle.buildError'))
    } finally {
      setBusy(false)
    }
  }

  async function onCopyCommand() {
    try {
      await navigator.clipboard.writeText(installCommand)
      toast.ok(t('agentBundle.installCopied'))
    } catch (ex) {
      toast.error(ex instanceof Error ? ex.message : t('agentBundle.buildError'))
    }
  }

  async function onSshInstall() {
    if (!requireServer()) return
    const port = Number(sshPort)
    if (!sshHost.trim() || !sshUser.trim() || !sshPassword || !Number.isInteger(port) || port < 1 || port > 65535) {
      toast.error(t('agentBundle.buildError'))
      return
    }
    setSshBusy(true)
    setSshRun('run')
    setSshOutput('')
    try {
      const result = await api.linuxSshInstall({
        ...linuxPayload(),
        ssh_host: sshHost.trim(),
        ssh_port: port,
        ssh_user: sshUser.trim(),
        ssh_password: sshPassword,
      })
      setSshPassword('')
      if (result.token) setInstallToken(result.token)
      setSshOutput(result.output || String(result.exit_code))
      if (result.ok) {
        setSshRun('ok')
        toast.ok(t('agentBundle.installSshOk'))
      } else {
        setSshRun('fail')
        toast.error((result.output || t('agentBundle.buildError')).split('\n')[0]?.slice(0, 240) || t('agentBundle.buildError'))
      }
    } catch (ex) {
      const message = ex instanceof Error ? ex.message : t('agentBundle.buildError')
      setSshPassword('')
      setSshOutput(message)
      setSshRun('fail')
      toast.error(message.slice(0, 240))
    } finally {
      setSshBusy(false)
    }
  }

  async function onWinrmInstall() {
    if (!requireServer()) return
    const port = Number(winPort)
    const lanPcs = fleetPcs.filter((pc) => privateIpv4(pc.ip_address))
    const scopeReady =
      installScope === 'one'
        ? Boolean(winHost.trim())
        : installScope === 'selected'
          ? pickedIds.length > 0
          : lanPcs.length > 0
    if (!scopeReady || !winUser.trim() || !winPassword || !Number.isInteger(port) || port < 1 || port > 65535) {
      toast.error(t('agentBundle.buildError'))
      return
    }
    if (installScope === 'all' && !window.confirm(t('agentBundle.installScopeConfirm', { n: lanPcs.length }))) {
      return
    }
    setWinBusy(true)
    setWinRun('run')
    setWinOutput('')
    try {
      const result = await api.windowsWinrmInstall({
        server_url: buildAgentServerUrl(serverHost, serverPort, urlScheme),
        target: 'windows',
        profile: showExtended ? level : 'full',
        create_token: true,
        token_label: tokenLabel.trim() || t('agentBundle.defaultTokenLabelWin10'),
        modules: showModules ? modules : undefined,
        schedule: {
          enabled: scheduleEnabled,
          mode: scheduleMode,
          time: scheduleTime,
          weekday: 'MON',
          task_name: 'CORAX-Agent',
        },
        method: winMethod,
        scope: installScope,
        computer_ids: installScope === 'selected' ? pickedIds : undefined,
        winrm_host: installScope === 'one' ? winHost.trim() : undefined,
        winrm_port: port,
        winrm_user: winUser.trim(),
        winrm_password: winPassword,
      })
      setWinPassword('')
      setWinOutput(result.output || String(result.exit_code))
      if (result.ok) {
        setWinRun('ok')
        toast.ok(t('agentBundle.installWinrmOk'))
      } else {
        setWinRun('fail')
        toast.error((result.output || t('agentBundle.buildError')).split('\n')[0]?.slice(0, 240) || t('agentBundle.buildError'))
      }
    } catch (ex) {
      const message = ex instanceof Error ? ex.message : t('agentBundle.buildError')
      setWinPassword('')
      setWinOutput(message)
      setWinRun('fail')
      toast.error(message.slice(0, 240))
    } finally {
      setWinBusy(false)
    }
  }

  async function onSubmit(e: FormEvent) {
    e.preventDefault()
    if (!serverHost.trim()) {
      toast.error(t('agentBundle.serverHostRequired'))
      return
    }
    if (isDockerBridgeIp(serverHost)) {
      toast.error(t('agentBundle.dockerBridgeIp'))
      return
    }
    setBusy(true)
    try {
      const label =
        tokenLabel.trim() ||
        (platform === 'linux' ? t('agentBundle.defaultTokenLabelLinux') : t('agentBundle.defaultTokenLabelWin10'))
      const server = buildAgentServerUrl(serverHost, serverPort, urlScheme)
      const filename = await api.downloadAgentBundle({
            server_url: server,
            target: platform,
            profile: showExtended ? level : 'full',
            create_token: platform === 'linux',
            token_label: label,
            modules: showModules ? modules : undefined,
            schedule:
              platform === 'windows' || platform === 'linux'
                ? {
                    enabled: scheduleEnabled,
                    mode: scheduleMode,
                    time: scheduleTime,
                    weekday: 'MON',
                    task_name: platform === 'linux' ? 'CORAX-Agent-Linux' : 'CORAX-Agent',
                  }
                : { enabled: false },
            audit_interval_seconds: platform === 'linux' ? auditIntervalSec : null,
          })
      toast.ok(t('agentBundle.downloadSuccess', { filename }))
    } catch (ex) {
      let msg = ex instanceof Error ? ex.message : t('agentBundle.buildError')
      if (msg.includes('Method Not Allowed') || msg.includes('405')) {
        msg += t('agentBundle.apiNotRespondingSuffix')
      }
      toast.error(msg)
    } finally {
      setBusy(false)
    }
  }

  const guideHref = `/knowledge-base/guide?section=${platform === 'linux' ? 'agent-linux' : 'agent'}`

  return (
    <div className="settings-page">
      <PageHeader
        title={t('titles.agentBundle')}
        actions={
          <KitSegmented
            size="sm"
            value={platform}
            onChange={(next) => {
              setPlatform(next)
              if (next !== 'windows') setBundlePane((pane) => (pane === 'fleet' ? 'build' : pane))
            }}
            options={[
              { id: 'windows', label: t('agentBundle.platformWin10') },
              { id: 'linux', label: t('agentBundle.platformLinux') },
            ]}
          />
        }
      />

      <div className="flex flex-wrap gap-1" role="tablist" aria-label={t('titles.agentBundle')}>
        {(
          [
            ['build', t('agentBundle.parametersTitle')],
            ['install', t('agentBundle.deploymentTitle')],
            ...(platform === 'windows' ? ([['fleet', t('agentBundle.fleetTitle')]] as const) : []),
            ['portal', t('agentBundle.portalTabs.title')],
          ] as const
        ).map(([id, label]) => {
          const on = bundlePane === id
          return (
            <button
              key={id}
              type="button"
              role="tab"
              aria-selected={on}
              className={`rounded-md px-2.5 py-1 text-xs font-semibold ${
                on
                  ? 'bg-[var(--color-primary-muted)] text-[var(--color-primary)]'
                  : 'text-[var(--color-fg-muted)] hover:bg-[var(--color-surface-muted)] hover:text-[var(--color-fg)]'
              }`}
              onClick={() => setBundlePane(id)}
            >
              {label}
            </button>
          )
        })}
      </div>

      <form
        onSubmit={(e) => void onSubmit(e)}
        className={bundlePane === 'build' ? 'app-panel space-y-5' : 'hidden'}
      >
        <div>
          <h2 className="text-sm font-semibold text-[var(--color-fg)]">{t('agentBundle.parametersTitle')}</h2>
          <p className="mt-1 text-xs leading-relaxed text-[var(--color-fg-muted)]">
            {platform === 'linux' ? (
              t('agentBundle.linuxNotice')
            ) : (
              <>
                {t('agentBundle.windowsZipNotice')}{' '}
                <Link to="/settings/agent-tokens" className="font-medium text-[var(--color-primary)] underline-offset-2 hover:underline">
                  {t('agentBundle.tokenIntroLink')}
                </Link>
              </>
            )}
          </p>
        </div>

        <div className="grid gap-3 sm:grid-cols-[1fr_7rem_6.5rem]">
          <div>
            <label className="app-label">{t('agentBundle.serverIpLabel')}</label>
            {lanCandidates.length > 1 ? (
              <select
                className="app-input font-mono text-sm"
                value={serverHost}
                onChange={(e) => setServerHost(e.target.value)}
                required
              >
                {!serverHost ? <option value="">{t('agentBundle.chooseInterface')}</option> : null}
                {lanCandidates.map((ip) => (
                  <option key={ip} value={ip}>
                    {ip}
                  </option>
                ))}
              </select>
            ) : (
              <input
                className="app-input font-mono text-sm"
                value={serverHost}
                onChange={(e) => setServerHost(e.target.value)}
                placeholder={lanLoading ? t('agentBundle.detectingLanIp') : '192.168.1.10'}
                required
              />
            )}
            <p className="mt-1 text-xs text-[var(--color-fg-muted)]">
              {lanLoading ? t('agentBundle.detectingLanIpHint') : t('agentBundle.serverIpHint')}
            </p>
          </div>
          <div>
            <label className="app-label">{t('agentBundle.portLabel')}</label>
            <input
              className="app-input font-mono text-sm"
              value={serverPort}
              onChange={(e) => setServerPort(e.target.value.replace(/[^\d]/g, ''))}
              placeholder="3000"
              required
            />
          </div>
          <div>
            <label className="app-label">{t('agentBundle.schemeLabel')}</label>
            <select
              className="app-input font-mono text-sm"
              value={urlScheme}
              onChange={(e) => setUrlScheme(e.target.value === 'https' ? 'https' : 'http')}
            >
              <option value="http">http</option>
              <option value="https">https</option>
            </select>
          </div>
        </div>

        <p className="text-xs text-[var(--color-fg-muted)]">
          {t('agentBundle.agentUrl')} <code className="font-mono">{serverUrl}</code>
        </p>
        <p className="text-xs text-[var(--color-fg-subtle)]">{t('agentBundle.schemeHint')}</p>
        {urlScheme === 'http' ? (
          <div className="app-alert app-alert-warning text-xs leading-relaxed">{t('agentBundle.insecureHttpWarning')}</div>
        ) : null}

        {showExtended ? (
          <div>
            <span className="app-label">{t('agentBundle.collectionLevel')}</span>
            <div className="mt-2">
              <KitSegmented
                size="sm"
                value={level}
                onChange={setLevel}
                options={[
                  { id: 'full', label: t('agentBundle.levelFull') },
                  { id: 'custom', label: t('agentBundle.levelCustom') },
                ]}
              />
            </div>
            <p className="mt-2 text-xs leading-relaxed text-[var(--color-fg-muted)]">
              {level === 'full' ? t('agentBundle.levelFullHint') : t('agentBundle.levelCustomHint')}
            </p>
            {showModules ? (
              <div className="mt-3 grid gap-x-4 gap-y-2 sm:grid-cols-2">
                {moduleList.map((key) => (
                  <label key={key} className="flex cursor-pointer items-start gap-2 text-sm text-[var(--color-fg)]">
                    <input
                      type="checkbox"
                      className="mt-1"
                      checked={Boolean(modules[key])}
                      onChange={() => toggleModule(key)}
                    />
                    <span>{t(`agentBundle.modules.${key}` as const)}</span>
                  </label>
                ))}
              </div>
            ) : null}
          </div>
        ) : null}

        {platform === 'linux' ? (
          <div className="space-y-4 border-t border-[var(--color-border)] pt-4">
            <div>
              <label className="app-label">{t('agentBundle.tokenLabelAdmin')}</label>
              <input className="app-input" value={tokenLabel} onChange={(e) => setTokenLabel(e.target.value)} />
            </div>
            <AppFold title={t('agentBundle.tokenTitle')}>
              <div className="space-y-2 text-xs leading-relaxed text-[var(--color-fg-muted)]">
                <p>
                  <strong>{t('agentBundle.tokenNewEachBuild')}</strong> {t('agentBundle.tokenIntroBefore')}{' '}
                  <code className="text-[11px]">public_id.secret</code> {t('agentBundle.tokenIntroMiddle')}{' '}
                  <Link to="/settings/agent-tokens" className="font-medium text-[var(--color-primary)] underline-offset-2 hover:underline">
                    {t('agentBundle.tokenIntroLink')}
                  </Link>
                  ) {t('agentBundle.tokenIntroAfter')}
                </p>
                <p>{t('agentBundle.tokenParagraph2')}</p>
                <p>{t('agentBundle.tokenParagraph3')}</p>
              </div>
            </AppFold>
            <div>
              <label className="app-label">{t('agentBundle.auditInterval')}</label>
              <select
                className="app-input app-select"
                value={auditIntervalSec}
                onChange={(event) => setAuditIntervalSec(Number(event.target.value))}
              >
                {[0, 15, 30, 60, 300, 900, 1800, 3600, 10800, 21600, 43200, 86400].map((seconds) => (
                  <option key={seconds} value={seconds}>
                    {seconds <= 0
                      ? t('serverAudit.manual')
                      : seconds < 60
                        ? t('serverAudit.everySec', { n: seconds })
                        : t('serverAudit.every', { n: Math.round(seconds / 60) })}
                  </option>
                ))}
              </select>
              <p className="mt-1 text-xs leading-relaxed text-[var(--color-fg-muted)]">{t('agentBundle.auditIntervalHint')}</p>
            </div>
            <label className="flex cursor-pointer items-start gap-2 text-sm text-[var(--color-fg)]">
              <input
                type="checkbox"
                className="mt-1"
                checked={scheduleEnabled}
                onChange={(e) => setScheduleEnabled(e.target.checked)}
              />
              <span>
                <span className="font-medium">{t('agentBundle.scheduleEnable')}</span>
                <span className="mt-1 block text-xs leading-relaxed text-[var(--color-fg-muted)]">
                  {t('agentBundle.deployStep3Linux')}
                </span>
              </span>
            </label>
            {scheduleEnabled ? (
              <div className="grid gap-3 sm:grid-cols-2">
                <div>
                  <label className="app-label">{t('agentBundle.scheduleModeLabel')}</label>
                  <select
                    className="app-input"
                    value={scheduleMode}
                    onChange={(e) => setScheduleMode(e.target.value as typeof scheduleMode)}
                  >
                    <option value="DAILY">{t('agentBundle.scheduleDaily')}</option>
                    <option value="WEEKLY">{t('agentBundle.scheduleWeekly')}</option>
                    <option value="MONTHLY">{t('agentBundle.scheduleMonthly')}</option>
                  </select>
                </div>
                <div>
                  <label className="app-label">{t('agentBundle.scheduleTimeLabel')}</label>
                  <input className="app-input" type="time" value={scheduleTime} onChange={(e) => setScheduleTime(e.target.value)} />
                </div>
              </div>
            ) : null}
          </div>
        ) : null}

        <div className="flex flex-col gap-3 border-t border-[var(--color-border)] pt-4 sm:flex-row sm:items-end sm:justify-between">
          <p className="max-w-xl text-xs leading-relaxed text-[var(--color-fg-muted)]">
            {platform === 'linux' ? t('agentBundle.summaryArchiveLinux') : t('agentBundle.summaryArchiveWin10')}{' '}
            <Link to={guideHref} className="font-medium text-[var(--color-primary)] underline-offset-2 hover:underline">
              {t('agentBundle.guideLink')}
            </Link>
          </p>
          <button
            type="submit"
            className="app-btn app-btn-primary shrink-0"
            disabled={busy || lanLoading || !serverHost.trim()}
          >
            {busy
              ? t('agentBundle.building')
              : platform === 'linux'
                ? t('agentBundle.downloadZip')
                : t('agentBundle.downloadExe')}
          </button>
        </div>
      </form>

      <section className={bundlePane === 'install' ? 'app-panel space-y-4' : 'hidden'}>
        <div>
          <h2 className="text-sm font-semibold text-[var(--color-fg)]">{t('agentBundle.deploymentTitle')}</h2>
          <p className="mt-1 text-xs leading-relaxed text-[var(--color-fg-muted)]">
            {platform === 'linux' ? t('agentBundle.summaryArchiveLinux') : t('agentBundle.installWinrmHint')}
          </p>
        </div>
        {platform === 'linux' ? (
          <>
            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                className="app-btn app-btn-secondary"
                disabled={busy || lanLoading || !serverHost.trim()}
                onClick={() => void onInstallCommand()}
              >
                {busy ? t('agentBundle.building') : t('agentBundle.installCommand')}
              </button>
              {installCommand ? (
                <button type="button" className="app-btn app-btn-secondary" onClick={() => void onCopyCommand()}>
                  {t('agentBundle.installCopy')}
                </button>
              ) : null}
            </div>
            {installCommand ? (
              <pre className="overflow-x-auto whitespace-pre-wrap break-all rounded-lg border border-[var(--color-border)] bg-[var(--color-bg)] p-3 font-mono text-[11px] leading-relaxed text-[var(--color-fg)]">
                {installCommand}
              </pre>
            ) : null}
            <div className="grid gap-3 sm:grid-cols-2">
              <div className="sm:col-span-2">
                <label className="app-label" htmlFor="ssh-host">{t('agentBundle.installSshHost')}</label>
                <input id="ssh-host" className="app-input" value={sshHost} onChange={(event) => setSshHost(event.target.value)} autoComplete="off" disabled={sshBusy} onKeyDown={(event) => { if (event.key === 'Enter') event.preventDefault() }} />
              </div>
              <div>
                <label className="app-label" htmlFor="ssh-port">{t('agentBundle.installSshPort')}</label>
                <input id="ssh-port" className="app-input" value={sshPort} onChange={(event) => setSshPort(event.target.value)} inputMode="numeric" disabled={sshBusy} onKeyDown={(event) => { if (event.key === 'Enter') event.preventDefault() }} />
              </div>
              <div>
                <label className="app-label" htmlFor="ssh-user">{t('agentBundle.installSshUser')}</label>
                <input id="ssh-user" className="app-input" value={sshUser} onChange={(event) => setSshUser(event.target.value)} autoComplete="off" disabled={sshBusy} onKeyDown={(event) => { if (event.key === 'Enter') event.preventDefault() }} />
              </div>
              <div className="sm:col-span-2">
                <label className="app-label" htmlFor="ssh-password">{t('agentBundle.installSshPassword')}</label>
                <input
                  id="ssh-password"
                  className="app-input"
                  type="password"
                  value={sshPassword}
                  onChange={(event) => setSshPassword(event.target.value)}
                  autoComplete="new-password"
                  disabled={sshBusy}
                  onKeyDown={(event) => {
                    if (event.key === 'Enter') {
                      event.preventDefault()
                      void onSshInstall()
                    }
                  }}
                />
              </div>
            </div>
            <InstallMeter
              status={sshRun}
              steps={[
                t('agentBundle.installMeterSshPack'),
                t('agentBundle.installMeterSshReach'),
                t('agentBundle.installMeterSshApply'),
              ]}
              doneLabel={t('agentBundle.installMeterSshDone')}
              failLabel={
                sshRun === 'fail' && sshOutput.trim()
                  ? sshOutput.trim().split('\n')[0].slice(0, 220)
                  : t('agentBundle.installMeterFail')
              }
            />
            <div className="flex justify-end">
              <button
                type="button"
                className="app-btn app-btn-primary"
                disabled={sshBusy || lanLoading || !serverHost.trim() || !sshHost.trim() || !sshPassword}
                onClick={() => void onSshInstall()}
              >
                {sshBusy ? t('agentBundle.installSshBusy') : t('agentBundle.installSsh')}
              </button>
            </div>
            {sshOutput ? (
              <pre
                className={`max-h-48 overflow-auto whitespace-pre-wrap break-all rounded-lg border bg-[var(--color-bg)] p-3 font-mono text-[11px] leading-relaxed text-[var(--color-fg)] ${
                  sshRun === 'fail'
                    ? 'border-[var(--color-error-border)]'
                    : sshRun === 'ok'
                      ? 'border-[var(--color-success-border)]'
                      : 'border-[var(--color-border)]'
                }`}
              >
                {sshOutput}
              </pre>
            ) : null}
          </>
        ) : (
          <>
            <div>
              <span className="app-label">{t('agentBundle.installWinMethod')}</span>
              <div className={`mt-2 ${winBusy ? 'pointer-events-none opacity-60' : ''}`}>
                <KitSegmented
                  size="sm"
                  value={winMethod}
                  onChange={setWinMethod}
                  options={[
                    { id: 'smb', label: t('agentBundle.installMethodSmbTitle') },
                    { id: 'winrm', label: t('agentBundle.installMethodWinrmTitle') },
                  ]}
                />
              </div>
              <p className="mt-2 text-xs text-[var(--color-fg-muted)]">
                {winMethod === 'smb' ? t('agentBundle.installMethodSmbHint') : t('agentBundle.installMethodWinrmHint')}
              </p>
            </div>
            <div>
              <span className="app-label">{t('agentBundle.installScope')}</span>
              <div className={`mt-2 ${winBusy ? 'pointer-events-none opacity-60' : ''}`}>
                <KitSegmented
                  size="sm"
                  value={installScope}
                  onChange={setInstallScope}
                  options={[
                    { id: 'one', label: t('agentBundle.installScopeOne') },
                    { id: 'selected', label: t('agentBundle.installScopeSelected') },
                    { id: 'all', label: t('agentBundle.installScopeAll') },
                  ]}
                />
              </div>
              {installScope === 'all' ? (
                <p className="mt-2 text-xs text-[var(--color-fg-muted)]">{t('agentBundle.installScopeAllHint')}</p>
              ) : null}
            </div>
            {installScope === 'selected' ? (
              <div>
                <span className="app-label">{t('agentBundle.installScopePick')}</span>
                <div className="mt-2 max-h-48 space-y-1 overflow-auto rounded-lg border border-[var(--color-border)] p-2">
                  {fleetPcs.map((pc) => {
                    const lan = privateIpv4(pc.ip_address)
                    const on = pickedIds.includes(pc.id)
                    return (
                      <label key={pc.id} className="flex items-center gap-2 text-sm text-[var(--color-fg)]">
                        <input
                          type="checkbox"
                          checked={on}
                          disabled={winBusy || !lan}
                          onChange={() =>
                            setPickedIds((prev) =>
                              prev.includes(pc.id) ? prev.filter((id) => id !== pc.id) : [...prev, pc.id],
                            )
                          }
                        />
                        <span>{pc.hostname}</span>
                        <span className="text-xs text-[var(--color-fg-muted)]">
                          {lan ? pc.ip_address : t('agentBundle.installScopeNoLan')}
                        </span>
                      </label>
                    )
                  })}
                </div>
              </div>
            ) : null}
            <div className="grid gap-3 sm:grid-cols-2">
              {installScope === 'one' ? (
              <div className={winMethod === 'winrm' ? '' : 'sm:col-span-2'}>
                <label className="app-label" htmlFor="win-host">{t('agentBundle.installWinrmHost')}</label>
                <input id="win-host" className="app-input" value={winHost} placeholder="192.168.1.20" onChange={(event) => setWinHost(event.target.value)} autoComplete="off" disabled={winBusy} onKeyDown={(event) => { if (event.key === 'Enter') event.preventDefault() }} />
              </div>
              ) : null}
              {winMethod === 'winrm' ? (
                <div>
                  <label className="app-label" htmlFor="win-port">{t('agentBundle.installWinrmPort')}</label>
                  <input id="win-port" className="app-input" value={winPort} onChange={(event) => setWinPort(event.target.value)} inputMode="numeric" disabled={winBusy} onKeyDown={(event) => { if (event.key === 'Enter') event.preventDefault() }} />
                </div>
              ) : null}
              <div>
                <label className="app-label" htmlFor="win-user">{t('agentBundle.installWinrmUser')}</label>
                <input id="win-user" className="app-input" value={winUser} placeholder="CORP\\admin" onChange={(event) => setWinUser(event.target.value)} autoComplete="off" disabled={winBusy} onKeyDown={(event) => { if (event.key === 'Enter') event.preventDefault() }} />
              </div>
              <div>
                <label className="app-label" htmlFor="win-password">{t('agentBundle.installWinrmPassword')}</label>
                <input
                  id="win-password"
                  className="app-input"
                  type="password"
                  value={winPassword}
                  onChange={(event) => setWinPassword(event.target.value)}
                  autoComplete="new-password"
                  disabled={winBusy}
                  onKeyDown={(event) => {
                    if (event.key === 'Enter') {
                      event.preventDefault()
                      void onWinrmInstall()
                    }
                  }}
                />
              </div>
            </div>
            <InstallMeter
              status={winRun}
              steps={[
                t('agentBundle.installMeterBuild'),
                t('agentBundle.installMeterReach'),
                t('agentBundle.installMeterApply'),
              ]}
              doneLabel={t('agentBundle.installMeterDone')}
              failLabel={
                winRun === 'fail' && winOutput.trim()
                  ? winOutput.trim().split('\n')[0].slice(0, 220)
                  : t('agentBundle.installMeterFail')
              }
            />
            <div className="flex justify-end">
              <button
                type="button"
                className="app-btn app-btn-primary"
                aria-busy={winBusy}
                disabled={
                  winBusy ||
                  lanLoading ||
                  !serverHost.trim() ||
                  !winPassword ||
                  (installScope === 'one'
                    ? !winHost.trim()
                    : installScope === 'selected'
                      ? pickedIds.length === 0
                      : !fleetPcs.some((pc) => privateIpv4(pc.ip_address)))
                }
                onClick={() => void onWinrmInstall()}
              >
                {winBusy ? t('agentBundle.installWinrmBusy') : t('agentBundle.installWinrm')}
              </button>
            </div>
            {winOutput ? (
              <pre
                className={`max-h-48 overflow-auto whitespace-pre-wrap break-all rounded-lg border bg-[var(--color-bg)] p-3 font-mono text-[11px] leading-relaxed text-[var(--color-fg)] ${
                  winRun === 'fail'
                    ? 'border-[var(--color-error-border)]'
                    : winRun === 'ok'
                      ? 'border-[var(--color-success-border)]'
                      : 'border-[var(--color-border)]'
                }`}
              >
                {winOutput}
              </pre>
            ) : null}
            <AppFold title={t('agentBundle.installManualToggle')}>
              <ol className="list-decimal space-y-2 pl-4 text-xs leading-relaxed text-[var(--color-fg-muted)]">
                <li>{t('agentBundle.deployStep1')}</li>
                <li>
                  {t('agentBundle.deployStep2Before')} <code className="text-[11px]">CORAX-Agent.exe</code>
                </li>
                <li>{t('agentBundle.deployStep3Win10')}</li>
                <li>{t('agentBundle.deployStep4')}</li>
              </ol>
            </AppFold>
          </>
        )}
      </section>

      {platform === 'windows' ? (
        <section className={bundlePane === 'fleet' ? 'app-panel space-y-4' : 'hidden'}>
          <div>
            <h2 className="text-sm font-semibold text-[var(--color-fg)]">{t('agentBundle.fleetTitle')}</h2>
            <p className="mt-1 text-xs leading-relaxed text-[var(--color-fg-muted)]">{t('agentBundle.fleetHint')}</p>
          </div>
          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label className="app-label">{t('agentBundle.fleetMode')}</label>
              <select
                className="app-input"
                value={fleetMode}
                onChange={(e) => setFleetMode(e.target.value as typeof fleetMode)}
              >
                <option value="on_demand">{t('agentBundle.fleetOnDemand')}</option>
                <option value="daily">{t('agentBundle.fleetDaily')}</option>
                <option value="weekly">{t('agentBundle.fleetWeekly')}</option>
              </select>
            </div>
            {fleetMode !== 'on_demand' ? (
              <div>
                <label className="app-label">{t('agentBundle.scheduleTimeLabel')}</label>
                <input className="app-input" type="time" value={fleetTime} onChange={(e) => setFleetTime(e.target.value)} />
              </div>
            ) : null}
            {fleetMode === 'weekly' ? (
              <div>
                <label className="app-label">{t('agentBundle.fleetWeekday')}</label>
                <select
                  className="app-input"
                  value={fleetWeekday}
                  onChange={(e) => setFleetWeekday(Number(e.target.value))}
                >
                  <option value={0}>{t('agentBundle.weekdayMon')}</option>
                  <option value={1}>{t('agentBundle.weekdayTue')}</option>
                  <option value={2}>{t('agentBundle.weekdayWed')}</option>
                  <option value={3}>{t('agentBundle.weekdayThu')}</option>
                  <option value={4}>{t('agentBundle.weekdayFri')}</option>
                  <option value={5}>{t('agentBundle.weekdaySat')}</option>
                  <option value={6}>{t('agentBundle.weekdaySun')}</option>
                </select>
              </div>
            ) : null}
          </div>
          <div>
            <div className="app-label">{t('agentBundle.fleetModulesTitle')}</div>
            <p className="mt-1 text-xs leading-relaxed text-[var(--color-fg-muted)]">{t('agentBundle.fleetModulesHint')}</p>
            <div className="mt-3 grid gap-x-4 gap-y-2 sm:grid-cols-2">
              {moduleList.map((key) => (
                <label key={key} className="flex cursor-pointer items-start gap-2 text-sm text-[var(--color-fg)]">
                  <input
                    type="checkbox"
                    className="mt-1"
                    checked={Boolean(fleetModules[key])}
                    onChange={() => setFleetModules((prev) => ({ ...prev, [key]: !prev[key] }))}
                  />
                  <span>{t(`agentBundle.modules.${key}` as const)}</span>
                </label>
              ))}
            </div>
          </div>
          <label className="flex cursor-pointer items-start gap-2 text-sm text-[var(--color-fg)]">
            <input
              type="checkbox"
              className="mt-1"
              checked={helpdeskShortcut}
              onChange={(event) => setHelpdeskShortcut(event.target.checked)}
            />
            <span>
              <span className="font-medium">{t('agentBundle.shortcutLabel')}</span>
              <span className="mt-1 block text-xs leading-relaxed text-[var(--color-fg-muted)]">
                {t('agentBundle.shortcutHint')}
              </span>
            </span>
          </label>
          <div className="flex flex-wrap justify-end gap-2">
            <button
              type="button"
              className="app-btn"
              disabled={fleetBusy}
              onClick={() => {
                setFleetBusy(true)
                void api
                  .saveAgentCollectPolicy({
                    mode: fleetMode,
                    time_hhmm: fleetTime,
                    weekday: fleetWeekday,
                    timezone: 'Europe/Moscow',
                    poll_minutes: 5,
                    helpdesk_shortcut: helpdeskShortcut,
                    modules: fleetModules,
                  })
                  .then(() => toast.ok(t('agentBundle.fleetSaved')))
                  .catch((ex) => toast.error(ex instanceof Error ? ex.message : String(ex)))
                  .finally(() => setFleetBusy(false))
              }}
            >
              {t('agentBundle.fleetSave')}
            </button>
            <button
              type="button"
              className="app-btn app-btn-primary"
              disabled={fleetBusy || fleetHeld}
              title={fleetHeld ? t('agentBundle.holdFleetBanner') : undefined}
              onClick={() => {
                setFleetBusy(true)
                void api
                  .collectAgentsNow()
                  .then(() => toast.ok(t('agentBundle.fleetQueued')))
                  .catch((ex) => toast.error(ex instanceof Error ? ex.message : String(ex)))
                  .finally(() => setFleetBusy(false))
              }}
            >
              {t('agentBundle.fleetCollect')}
            </button>
          </div>
          <div className="border-t border-[var(--color-border)] pt-4">
            <CollectHoldPanel plain onFleet={setFleetHeld} />
          </div>
        </section>
      ) : null}

      {bundlePane === 'portal' ? <EmployeePortalTabsPanel /> : null}
    </div>
  )
}
