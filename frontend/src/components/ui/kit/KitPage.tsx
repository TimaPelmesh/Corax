import type { ReactNode } from 'react'
import { cn } from './cn'

/** Page atmosphere from Dashboard + Wiki: soft wash, breathing room. */
export function KitPage({
  children,
  className,
  wide,
}: {
  children: ReactNode
  className?: string
  /** Wider content (network / fleet). Default ~1400px. */
  wide?: boolean
}) {
  return (
    <div className={cn('kit-page', wide && 'kit-page--wide', className)}>
      <div className="kit-page__inner">{children}</div>
    </div>
  )
}
