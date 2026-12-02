import { useCallback, useId, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { useT } from '../i18n/LocaleContext'
import { useOverlayChrome } from './ui/useOverlayChrome'

export type ConfirmTone = 'primary' | 'danger'

export type ConfirmOptions = {
  title: string
  body: string
  confirmLabel: string
  tone?: ConfirmTone
}

type DialogProps = ConfirmOptions & {
  open: boolean
  onClose: () => void
  onConfirm: () => void
}

export function ConfirmDialog({
  open,
  title,
  body,
  confirmLabel,
  tone = 'primary',
  onClose,
  onConfirm,
}: DialogProps) {
  const t = useT()
  const titleId = useId()
  const bodyId = useId()
  const panelRef = useRef<HTMLDivElement>(null)
  const confirmRef = useRef<HTMLButtonElement>(null)
  const onCloseRef = useRef(onClose)
  onCloseRef.current = onClose

  useOverlayChrome({
    open,
    onClose: () => onCloseRef.current(),
    panelRef,
    initialFocusRef: confirmRef,
  })

  if (!open) return null

  const hasBody = Boolean(body)

  return createPortal(
    <div
      className="app-modal-layer fixed inset-0 z-[200] flex items-end justify-center bg-[color-mix(in_srgb,var(--color-bg)_50%,black)] p-0 backdrop-blur-[2px] sm:items-center sm:p-5"
      role="presentation"
      onClick={onClose}
    >
      <div
        ref={panelRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        aria-describedby={hasBody ? bodyId : undefined}
        tabIndex={-1}
        className="app-modal-panel app-modal-panel--sm"
        onClick={(event) => event.stopPropagation()}
      >
        <div className="app-modal-panel__header">
          <h2 id={titleId} className="app-modal-panel__title">
            {title}
          </h2>
        </div>
        <div className="app-modal-panel__body">
          {hasBody ? (
            <p id={bodyId} className="whitespace-pre-line text-sm leading-6 text-[var(--color-fg-muted)]">
              {body}
            </p>
          ) : null}
          <div className={`${hasBody ? 'mt-4' : ''} flex justify-end gap-2`}>
            <button type="button" onClick={onClose} className="app-btn app-btn-secondary !min-h-9">
              {t('common.cancel')}
            </button>
            <button
              ref={confirmRef}
              type="button"
              onClick={onConfirm}
              className={tone === 'danger' ? 'app-btn app-btn-danger !min-h-9' : 'app-btn app-btn-primary !min-h-9'}
            >
              {confirmLabel}
            </button>
          </div>
        </div>
      </div>
    </div>,
    document.body,
  )
}

export function useConfirmDialog() {
  const resolveRef = useRef<((ok: boolean) => void) | null>(null)
  const [pending, setPending] = useState<ConfirmOptions | null>(null)

  const ask = useCallback((options: ConfirmOptions) => {
    return new Promise<boolean>((resolve) => {
      resolveRef.current?.(false)
      resolveRef.current = resolve
      setPending(options)
    })
  }, [])

  const finish = useCallback((ok: boolean) => {
    const resolve = resolveRef.current
    resolveRef.current = null
    setPending(null)
    resolve?.(ok)
  }, [])

  const dialog = (
    <ConfirmDialog
      open={pending != null}
      title={pending?.title ?? ''}
      body={pending?.body ?? ''}
      confirmLabel={pending?.confirmLabel ?? ''}
      tone={pending?.tone}
      onClose={() => finish(false)}
      onConfirm={() => finish(true)}
    />
  )

  return { ask, dialog }
}
