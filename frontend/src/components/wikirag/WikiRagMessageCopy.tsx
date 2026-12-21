import { useState } from 'react'
import { useT } from '../../i18n/LocaleContext'

function writeClipboard(value: string): boolean {
  const area = document.createElement('textarea')
  area.value = value
  area.style.position = 'fixed'
  area.style.top = '0'
  area.style.left = '-9999px'
  document.body.appendChild(area)
  area.focus()
  area.select()
  area.setSelectionRange(0, area.value.length)
  let ok = false
  try {
    ok = document.execCommand('copy')
  } catch {
    ok = false
  }
  document.body.removeChild(area)
  return ok
}

export function WikiRagMessageCopy({
  text,
  tone = 'muted',
}: {
  text: string
  tone?: 'muted' | 'onPrimary'
}) {
  const t = useT()
  const [done, setDone] = useState(false)
  const value = text.trim()
  if (!value) return null

  const onPrimary = tone === 'onPrimary'

  return (
    <button
      type="button"
      onClick={() => {
        const mark = () => {
          setDone(true)
          window.setTimeout(() => setDone(false), 1400)
        }
        if (writeClipboard(value)) {
          mark()
          return
        }
        const clip = navigator.clipboard
        if (!clip?.writeText) return
        void clip.writeText(value).then(mark).catch(() => {})
      }}
      title={done ? t('wikirag.chat.copied') : t('wikirag.chat.copy')}
      aria-label={done ? t('wikirag.chat.copied') : t('wikirag.chat.copy')}
      className={`inline-flex h-7 shrink-0 items-center justify-center gap-1 rounded-lg px-1.5 transition ${
        done
          ? 'bg-[var(--color-primary-muted)] text-[var(--color-primary)]'
          : onPrimary
            ? 'bg-white/15 text-white/90 hover:bg-white/25 hover:text-white'
            : 'text-[var(--color-fg-muted)] hover:bg-[var(--color-bg-muted)] hover:text-[var(--color-fg)]'
      }`}
    >
      {done ? (
        <>
          <svg viewBox="0 0 16 16" className="h-3.5 w-3.5" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden>
            <path d="M3.5 8.2 6.4 11l6.1-6.5" strokeLinecap="round" strokeLinejoin="round" />
          </svg>
          <span className="pr-0.5 text-[11px] font-semibold">{t('wikirag.chat.copied')}</span>
        </>
      ) : (
        <svg viewBox="0 0 16 16" className="h-3.5 w-3.5" fill="none" stroke="currentColor" strokeWidth="1.6" aria-hidden>
          <rect x="5.2" y="5.2" width="7.2" height="7.2" rx="1.4" />
          <path d="M10.2 5.2V3.9A1.2 1.2 0 0 0 9 2.7H3.9A1.2 1.2 0 0 0 2.7 3.9V9A1.2 1.2 0 0 0 3.9 10.2h1.3" strokeLinecap="round" />
        </svg>
      )}
    </button>
  )
}
