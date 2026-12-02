import type { ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { cn } from './cn'

type Tone = 'neutral' | 'success' | 'warning' | 'danger' | 'info' | 'primary'

/** Compact network-style chip or dashboard mini-stat. */
export function KitStatChip({
  label,
  value,
  tone = 'neutral',
  className,
}: {
  label: string
  value: ReactNode
  tone?: Tone
  className?: string
}) {
  return (
    <span className={cn('kit-stat-chip', `kit-stat-chip--${tone}`, className)}>
      <span className="kit-stat-chip__label">{label}</span>
      <strong className="kit-stat-chip__value">{value}</strong>
    </span>
  )
}

export function KitStatCard({
  label,
  value,
  sub,
  icon,
  to,
  className,
}: {
  label: string
  value: string | number
  sub?: ReactNode
  icon?: ReactNode
  to?: string
  className?: string
}) {
  const body = (
    <div className={cn('kit-stat-card', className)}>
      <div className="flex items-start gap-2.5">
        {icon ? <div className="kit-stat-card__icon">{icon}</div> : null}
        <div className="min-w-0 flex-1">
          <div className="kit-stat-card__label">{label}</div>
          <div className="kit-stat-card__value">{value}</div>
          {sub ? <div className="kit-stat-card__sub">{sub}</div> : null}
        </div>
      </div>
    </div>
  )
  if (to) {
    return (
      <Link
        to={to}
        className="block h-full rounded-[inherit] no-underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-primary)]"
      >
        {body}
      </Link>
    )
  }
  return body
}
