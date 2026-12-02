import { useId, useRef, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { IconClose } from '../icons'
import { useT } from '../../i18n/LocaleContext'
import { useOverlayChrome } from './useOverlayChrome'

export type AppDrawerWidth = 'sm' | 'md' | 'lg' | 'xl' | 'full'

export type AppDrawerProps = {
  open: boolean
  title: ReactNode
  onClose: () => void
  children: ReactNode
  /** Optional subtitle under the title. */
  subtitle?: ReactNode
  /** Extra header content before the close button. */
  headerExtra?: ReactNode
  width?: AppDrawerWidth
  side?: 'right' | 'left'
  closeLabel?: string
  className?: string
  zIndexClass?: string
  /** Drop default body padding. */
  flushBody?: boolean
}

const WIDTH_CLASS: Record<AppDrawerWidth, string> = {
  sm: 'app-drawer-panel--sm',
  md: 'app-drawer-panel--md',
  lg: 'app-drawer-panel--lg',
  xl: 'app-drawer-panel--xl',
  full: 'app-drawer-panel--full',
}

/** Shared side drawer: portal, Escape, backdrop, focus trap, soft left radius. */
export function AppDrawer({
  open,
  title,
  onClose,
  children,
  subtitle,
  headerExtra,
  width = 'md',
  side = 'right',
  closeLabel,
  className = '',
  zIndexClass = 'z-[200]',
  flushBody,
}: AppDrawerProps) {
  const t = useT()
  const titleId = useId()
  const panelRef = useRef<HTMLElement>(null)
  const closeRef = useRef<HTMLButtonElement>(null)
  const onCloseRef = useRef(onClose)
  onCloseRef.current = onClose
  const resolvedClose = closeLabel ?? t('common.close')

  useOverlayChrome({
    open,
    onClose: () => onCloseRef.current(),
    panelRef,
    initialFocusRef: closeRef,
  })

  if (!open) return null

  return createPortal(
    <div
      className={`app-modal-layer app-drawer-layer fixed inset-0 ${zIndexClass} flex ${
        side === 'left' ? 'justify-start' : 'justify-end'
      } bg-[color-mix(in_srgb,var(--color-bg)_50%,black)] backdrop-blur-[2px]`}
      role="presentation"
      onClick={onClose}
    >
      <aside
        ref={panelRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        tabIndex={-1}
        className={`app-drawer-panel ${WIDTH_CLASS[width]} ${
          side === 'left' ? 'app-drawer-panel--left' : 'app-drawer-panel--right'
        } ${className}`.trim()}
        onClick={(event) => event.stopPropagation()}
      >
        <header className="app-drawer-panel__header">
          <div className="min-w-0 flex-1">
            <h2 id={titleId} className="app-drawer-panel__title">
              {title}
            </h2>
            {subtitle ? <div className="app-drawer-panel__subtitle">{subtitle}</div> : null}
          </div>
          {headerExtra}
          <button
            ref={closeRef}
            type="button"
            className="app-modal-panel__close"
            onClick={onClose}
            aria-label={resolvedClose}
          >
            <IconClose className="h-5 w-5" />
          </button>
        </header>
        <div className={`app-drawer-panel__body ${flushBody ? 'app-drawer-panel__body--flush' : ''}`}>{children}</div>
      </aside>
    </div>,
    document.body,
  )
}
