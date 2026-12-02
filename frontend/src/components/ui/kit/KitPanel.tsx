import type { ReactNode } from 'react'
import { cn } from './cn'

/** Dashboard panel / card — soft radius, quiet shadow, hover border. */
export function KitPanel({
  children,
  className,
  padded = true,
  hover,
}: {
  children: ReactNode
  className?: string
  padded?: boolean
  hover?: boolean
}) {
  return (
    <div className={cn('kit-panel', padded && 'kit-panel--padded', hover && 'kit-panel--hover', className)}>
      {children}
    </div>
  )
}

export function KitSection({
  title,
  description,
  action,
  children,
  className,
  dense,
  bodyClassName,
}: {
  title: string
  description?: string
  action?: ReactNode
  children: ReactNode
  className?: string
  dense?: boolean
  bodyClassName?: string
}) {
  return (
    <KitPanel className={cn(dense && 'kit-panel--dense', className)} hover>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h2 className="kit-section-title">{title}</h2>
          {description ? <p className="kit-section-desc">{description}</p> : null}
        </div>
        {action}
      </div>
      <div className={cn(dense ? 'mt-4' : 'mt-5', bodyClassName)}>{children}</div>
    </KitPanel>
  )
}
