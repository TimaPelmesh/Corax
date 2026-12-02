import type { ReactNode, TableHTMLAttributes } from 'react'
import { cn } from './cn'

/** Unified scroll shell for data tables. */
export function KitTableShell({
  children,
  className,
}: {
  children: ReactNode
  className?: string
}) {
  return <div className={cn('app-table-shell', className)}>{children}</div>
}

/** Prefer this over ad-hoc table class strings. */
export function KitTable({
  className,
  children,
  ...rest
}: TableHTMLAttributes<HTMLTableElement>) {
  return (
    <table className={cn('app-table', className)} {...rest}>
      {children}
    </table>
  )
}
