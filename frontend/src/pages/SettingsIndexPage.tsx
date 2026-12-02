import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { api, type SettingsBoardItem } from '../api'
import { useAuth } from '../AuthContext'
import { buildNavSections } from '../components/layout/navConfig'
import { StatusPill, type StatusPillTone } from '../components/ui/StatusPill'
import { KitPage } from '../components/ui/kit'
import { useT, type MessageKey } from '../i18n/LocaleContext'

const STATE_TONE: Record<SettingsBoardItem['state'], StatusPillTone> = {
  ok: 'success',
  error: 'error',
  stale: 'warning',
  off: 'neutral',
  local: 'info',
}

const PURPOSE_KEY: Record<string, MessageKey> = {
  '/settings/llm': 'settingsPurpose.llm',
  '/settings/tags': 'settingsPurpose.tags',
  '/settings/categories': 'settingsPurpose.categories',
  '/users': 'settingsPurpose.users',
  '/settings/ldap': 'settingsPurpose.ldap',
  '/settings/bitrix24': 'settingsPurpose.bitrix24',
  '/settings/zabbix': 'settingsPurpose.zabbix',
  '/settings/database': 'settingsPurpose.database',
  '/settings/glpi': 'settingsPurpose.glpi',
  '/settings/agent-tokens': 'settingsPurpose.agentTokens',
  '/settings/agent-bundle': 'settingsPurpose.agentBundle',
  '/settings/wol': 'settingsPurpose.wol',
  '/settings/https': 'settingsPurpose.https',
}

export function SettingsIndexPage() {
  const t = useT()
  const { user } = useAuth()
  const section = buildNavSections(user).find((s) => s.titleKey === 'nav.settings')
  const items = section?.items ?? []
  const [board, setBoard] = useState<Record<string, SettingsBoardItem>>({})

  useEffect(() => {
    let cancelled = false
    void api
      .settingsBoard()
      .then((payload) => {
        if (cancelled) return
        const next: Record<string, SettingsBoardItem> = {}
        for (const row of payload.items) next[row.path] = row
        setBoard(next)
      })
      .catch(() => {
        if (!cancelled) setBoard({})
      })
    return () => {
      cancelled = true
    }
  }, [])

  return (
    <KitPage wide>
      <h1 className="sr-only">{t('titles.settings')}</h1>
      <p className="text-sm text-[var(--color-fg-muted)]">{t('pages.settingsSubtitle')}</p>
      <div className="grid gap-3 lg:grid-cols-2">
        {items.map((item) => {
          const Icon = item.icon
          const purposeKey = PURPOSE_KEY[item.to]
          const status = board[item.to]
          const codeKey = status ? (`settingsBoard.${status.code}` as MessageKey) : null
          return (
            <Link
              key={item.to}
              to={item.to}
              className="kit-panel kit-panel--hover flex items-center gap-3 px-3.5 py-3 no-underline"
            >
              <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-[var(--radius-md)] bg-[var(--color-primary-muted)] text-[var(--color-primary)]">
                <Icon className="h-4 w-4" />
              </span>
              <span className="min-w-0 flex-1">
                <span className="block truncate text-sm font-semibold text-[var(--color-fg)]">{t(item.labelKey)}</span>
                {purposeKey ? (
                  <span className="block truncate text-[13px] text-[var(--color-fg-muted)]">{t(purposeKey)}</span>
                ) : null}
              </span>
              {status && codeKey ? (
                <StatusPill tone={STATE_TONE[status.state]} className="max-w-[11rem] truncate">
                  {t(codeKey, { count: status.count })}
                </StatusPill>
              ) : null}
            </Link>
          )
        })}
      </div>
    </KitPage>
  )
}
