import { useEffect, useMemo, useState } from 'react'
import type { WikiRagAgentStep } from '../../api'

const KIND_META: Record<
  string,
  { label: string; tone: string; ring: string; icon: string }
> = {
  goal: {
    label: 'Цель',
    tone: 'text-[var(--color-primary)]',
    ring: 'bg-[var(--color-primary-muted)] ring-[var(--color-primary)]/25',
    icon: '◎',
  },
  plan: {
    label: 'План',
    tone: 'text-[var(--color-info-fg)]',
    ring: 'bg-[var(--color-info-bg)] ring-[var(--color-info-border)]',
    icon: '⇢',
  },
  tool: {
    label: 'Инструмент',
    tone: 'text-[var(--color-fg)]',
    ring: 'bg-[var(--color-bg-muted)] ring-[var(--color-border)]',
    icon: '⌁',
  },
  observe: {
    label: 'Наблюдение',
    tone: 'text-[var(--color-fg-muted)]',
    ring: 'bg-[var(--color-surface)] ring-[var(--color-border)]',
    icon: '◉',
  },
  critique: {
    label: 'Проверка',
    tone: 'text-amber-800 dark:text-amber-200',
    ring: 'bg-amber-500/10 ring-amber-500/25',
    icon: '✧',
  },
  answer: {
    label: 'Ответ',
    tone: 'text-[var(--color-success-fg)]',
    ring: 'bg-[var(--color-success-bg)] ring-[var(--color-success-fg)]/20',
    icon: '✓',
  },
}

function isImproveStep(step: WikiRagAgentStep): boolean {
  const blob = `${step.title} ${step.detail || ''}`.toLowerCase()
  return (
    step.kind === 'critique' &&
    (blob.includes('улучш') || blob.includes('повтор') || blob.includes('переспрашив') || blob.includes('отказ'))
  )
}

export function WikiRagAgentTrace({
  steps,
  streaming,
  defaultOpen,
}: {
  steps: WikiRagAgentStep[]
  streaming?: boolean
  defaultOpen?: boolean
}) {
  const running = steps.some((s) => s.status === 'running')
  const live = Boolean(streaming || running)
  const [open, setOpen] = useState(Boolean(defaultOpen || live))
  const [expandedIds, setExpandedIds] = useState<Set<string>>(() => new Set())

  useEffect(() => {
    if (live) setOpen(true)
  }, [live, steps.length])

  useEffect(() => {
    const last = steps[steps.length - 1]
    if (!last) return
    if (last.status === 'running' || isImproveStep(last)) {
      setExpandedIds((prev) => {
        if (prev.has(last.id)) return prev
        const next = new Set(prev)
        next.add(last.id)
        return next
      })
    }
  }, [steps])

  const liveStep = [...steps].reverse().find((s) => s.status === 'running')

  const summary = useMemo(() => {
    const tools = steps.filter((s) => s.kind === 'tool').length
    const checks = steps.filter((s) => s.kind === 'critique').length
    const improves = steps.filter(isImproveStep).length
    const parts: string[] = []
    if (tools) parts.push(`${tools} тул${tools === 1 ? '' : tools < 5 ? 'а' : 'ов'}`)
    if (checks) parts.push(`${checks} провер${checks === 1 ? 'ка' : checks < 5 ? 'ки' : 'ок'}`)
    if (improves) parts.push(`${improves} улучшен${improves === 1 ? 'ие' : 'ия'}`)
    return parts.join(' · ') || `${steps.length} шаг${steps.length === 1 ? '' : steps.length < 5 ? 'а' : 'ов'}`
  }, [steps])

  if (!steps.length) return null

  return (
    <div
      className={`wikirag-trace ${live ? 'wikirag-trace--live' : ''} overflow-hidden rounded-2xl border border-[var(--color-border)]/80 bg-[color-mix(in_srgb,var(--color-surface)_88%,transparent)] backdrop-blur-sm`}
    >
      <button
        type="button"
        className="group flex w-full items-center gap-3 px-3.5 py-2.5 text-left transition hover:bg-[var(--color-bg-muted)]/50"
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
      >
        <span
          className={`flex h-7 w-7 shrink-0 items-center justify-center rounded-xl ${
            live
              ? 'bg-[var(--color-primary-muted)] text-[var(--color-primary)]'
              : 'bg-[var(--color-bg-muted)] text-[var(--color-fg-muted)]'
          }`}
          aria-hidden
        >
          {live ? (
            <span className="wikirag-trace-orb h-2 w-2 rounded-full bg-[var(--color-primary)]" />
          ) : (
            <span className="text-[13px] leading-none">◈</span>
          )}
        </span>
        <span className="min-w-0 flex-1">
          <span className="flex items-center gap-2">
            <span className="text-[12.5px] font-semibold tracking-tight text-[var(--color-fg)]">
              {live ? liveStep?.title || 'Идёт по шагам…' : 'Ход работы'}
            </span>
            <span className="rounded-full bg-[var(--color-bg-muted)] px-2 py-0.5 text-[10px] font-medium tabular-nums text-[var(--color-fg-subtle)]">
              {steps.length}
            </span>
          </span>
          <span className="mt-0.5 block truncate text-[11px] text-[var(--color-fg-subtle)]">{summary}</span>
        </span>
        <span
          className={`shrink-0 text-[var(--color-fg-subtle)] transition-transform duration-100 ${open ? 'rotate-180' : ''}`}
          aria-hidden
        >
          ▾
        </span>
      </button>

      <div
        className={`wikirag-trace-panel grid transition-[grid-template-rows] duration-100 ease-[cubic-bezier(0.22,1,0.36,1)] ${
          open ? 'grid-rows-[1fr]' : 'grid-rows-[0fr]'
        }`}
      >
        <div className="min-h-0 overflow-hidden">
          <ol className="relative m-0 space-y-0 border-t border-[var(--color-border)]/70 px-3.5 py-3">
            <span
              className="pointer-events-none absolute bottom-4 left-[1.55rem] top-4 w-px bg-[linear-gradient(to_bottom,transparent,var(--color-border)_12%,var(--color-border)_88%,transparent)]"
              aria-hidden
            />
            {steps.map((step, index) => {
              const meta = KIND_META[step.kind] || KIND_META.observe
              const improve = isImproveStep(step)
              const detailOpen = expandedIds.has(step.id) || step.status === 'running'
              return (
                <li
                  key={step.id}
                  className="wikirag-trace-step relative flex gap-3 pb-3 last:pb-0"
                  style={{ animationDelay: `${Math.min(index, 12) * 40}ms` }}
                >
                  <span
                    className={`relative z-[1] mt-0.5 flex h-6 w-6 shrink-0 items-center justify-center rounded-full text-[10px] font-bold ring-1 ${
                      step.status === 'running'
                        ? 'wikirag-trace-orb bg-[var(--color-primary-muted)] text-[var(--color-primary)] ring-[var(--color-primary)]/30'
                        : step.status === 'failed'
                          ? 'bg-red-500/15 text-red-600 ring-red-500/30'
                          : improve
                            ? 'bg-amber-500/15 text-amber-700 ring-amber-500/30 dark:text-amber-200'
                            : `${meta.ring} ${meta.tone}`
                    }`}
                    aria-hidden
                  >
                    {meta.icon}
                  </span>
                  <div className="min-w-0 flex-1 pt-0.5">
                    <button
                      type="button"
                      className="flex w-full items-start gap-2 text-left"
                      onClick={() =>
                        setExpandedIds((prev) => {
                          const next = new Set(prev)
                          if (next.has(step.id)) next.delete(step.id)
                          else next.add(step.id)
                          return next
                        })
                      }
                    >
                      <span className="min-w-0 flex-1">
                        <span className={`text-[11px] font-semibold uppercase tracking-[0.04em] ${meta.tone}`}>
                          {improve ? 'Улучшение' : meta.label}
                        </span>
                        <span className="mt-0.5 block text-[12.5px] font-medium leading-snug text-[var(--color-fg)]">
                          {step.title}
                        </span>
                      </span>
                      {step.status === 'running' ? (
                        <span className="wikirag-progress-live mt-1 shrink-0 text-[10px] font-semibold text-[var(--color-primary)]">
                          live
                        </span>
                      ) : null}
                    </button>
                    {step.detail ? (
                      <div
                        className={`wikirag-trace-detail grid transition-[grid-template-rows] duration-100 ease-out ${
                          detailOpen ? 'mt-1.5 grid-rows-[1fr]' : 'grid-rows-[0fr]'
                        }`}
                      >
                        <div className="min-h-0 overflow-hidden">
                          <pre className="m-0 max-h-28 overflow-auto whitespace-pre-wrap break-words rounded-xl bg-[var(--color-bg-muted)]/80 px-2.5 py-2 font-mono text-[10.5px] leading-relaxed text-[var(--color-fg-muted)]">
                            {step.detail}
                          </pre>
                        </div>
                      </div>
                    ) : null}
                  </div>
                </li>
              )
            })}
          </ol>
        </div>
      </div>
    </div>
  )
}
