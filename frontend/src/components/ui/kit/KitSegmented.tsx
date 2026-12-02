import type { ReactNode } from 'react'
import { cn } from './cn'

export type KitSegmentOption<T extends string> = {
  id: T
  label: ReactNode
}

/** Wiki lane / filter pills — soft track, active surface chip. */
export function KitSegmented<T extends string>({
  value,
  options,
  onChange,
  className,
  size = 'md',
  tone = 'default',
}: {
  value: T
  options: KitSegmentOption<T>[]
  onChange: (id: T) => void
  className?: string
  size?: 'sm' | 'md'
  tone?: 'default' | 'accent' | 'inverse'
}) {
  return (
    <div
      className={cn('kit-segmented', size === 'sm' && 'kit-segmented--sm', className)}
      role="group"
    >
      {options.map((opt) => {
        const active = opt.id === value
        return (
          <button
            key={opt.id}
            type="button"
            aria-pressed={active}
            onClick={() => onChange(opt.id)}
            className={cn(
              'kit-segmented__btn',
              active && 'kit-segmented__btn--active',
              active && tone === 'accent' && 'kit-segmented__btn--accent',
              active && tone === 'inverse' && 'kit-segmented__btn--inverse',
            )}
          >
            {opt.label}
          </button>
        )
      })}
    </div>
  )
}
