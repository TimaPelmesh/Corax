import type { ReactNode } from 'react'
import { cn } from './cn'

/** Soft workspace shell (Wiki Ask vibe): large radius, light glass, quiet border. */
export function KitShell({
  children,
  className,
  header,
}: {
  children: ReactNode
  className?: string
  header?: ReactNode
}) {
  return (
    <section className={cn('kit-shell', className)}>
      {header ? <div className="kit-shell__header">{header}</div> : null}
      <div className="kit-shell__body">{children}</div>
    </section>
  )
}
