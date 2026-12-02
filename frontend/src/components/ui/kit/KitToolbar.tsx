import type { ReactNode } from 'react'
import { cn } from './cn'

/** Action row: title/meta left, buttons right (Network / Wiki header rhythm). */
export function KitToolbar({
  children,
  leading,
  className,
}: {
  children?: ReactNode
  leading?: ReactNode
  className?: string
}) {
  return (
    <header className={cn('kit-toolbar', className)}>
      {leading ? <div className="kit-toolbar__leading">{leading}</div> : null}
      <div className="kit-toolbar__actions">{children}</div>
    </header>
  )
}
