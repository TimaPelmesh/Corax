import { useLocale } from '../i18n/LocaleContext'
import { useApiHealth } from '../hooks/useApiHealth'

export function ApiOfflineBanner() {
  const { t } = useLocale()
  const online = useApiHealth()
  if (online) return null
  return (
    <div className="px-4 pb-2 pt-1 sm:px-6" role="status">
      <div className="inline-flex max-w-full items-center gap-2.5 rounded-full border border-[var(--color-warning-border)] bg-[var(--color-warning-bg)] px-3.5 py-1.5 text-[12.5px] text-[var(--color-warning-fg)] shadow-sm">
        <span
          className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-[color-mix(in_srgb,var(--color-warning-fg)_16%,transparent)]"
          aria-hidden
        >
          <svg viewBox="0 0 16 16" className="h-3 w-3" fill="none" stroke="currentColor" strokeWidth="1.8">
            <path d="M2.5 8a5.5 5.5 0 0 1 9.4-3.9M13.5 8a5.5 5.5 0 0 1-9.4 3.9" strokeLinecap="round" />
            <path d="M8 6.2v2.4M8 11h.01" strokeLinecap="round" />
          </svg>
        </span>
        <span className="min-w-0 truncate font-semibold tracking-tight">{t('chrome.offlineTitle')}</span>
        <span className="hidden h-3 w-px shrink-0 bg-[color-mix(in_srgb,var(--color-warning-fg)_28%,transparent)] sm:block" aria-hidden />
        <span className="hidden min-w-0 truncate opacity-85 sm:inline">{t('chrome.offlineBody')}</span>
      </div>
    </div>
  )
}
