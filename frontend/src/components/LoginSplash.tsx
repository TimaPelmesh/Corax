import type { CSSProperties } from 'react'
import { useT } from '../i18n/LocaleContext'

const BARS = [
  { id: 'computers', labelKey: 'login.splashComputers', slot: 'computers' },
  { id: 'network', labelKey: 'login.splashNetwork', slot: 'network' },
  { id: 'tickets', labelKey: 'login.splashTickets', slot: 'tickets' },
  { id: 'knowledge', labelKey: 'login.splashKnowledge', slot: 'knowledge' },
  { id: 'printers', labelKey: 'login.splashPrinters', slot: 'printers' },
  { id: 'agents', labelKey: 'login.splashAgents', slot: 'agents' },
] as const

export function LoginSplash() {
  const t = useT()
  return (
    <div className="login-splash">
      <p className="login-splash-mark">Corax</p>
      <p className="login-welcome">{t('login.welcome')}</p>
      <div className="login-crate" aria-hidden>
        <div className="login-crate-pack">
          <span className="login-crate-lid" />
          <div className="login-crate-box">
            <span className="login-crate-mouth" />
          </div>
        </div>
        {BARS.map((bar, index) => (
          <span
            key={bar.id}
            className="login-chip"
            data-slot={bar.slot}
            style={{ '--i': index } as CSSProperties}
          >
            {t(bar.labelKey)}
          </span>
        ))}
      </div>
    </div>
  )
}
