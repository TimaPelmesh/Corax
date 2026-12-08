import { useMemo, useState } from 'react'
import type { WikiRagAgentStep } from '../../api'
import { useT } from '../../i18n/LocaleContext'

function byIteration(steps: WikiRagAgentStep[], kind: string) {
  const map = new Map<number, WikiRagAgentStep>()
  for (const step of steps) {
    if (step.kind !== kind) continue
    const key = step.iteration || map.size + 1
    map.set(key, step)
  }
  return map
}

export function WikiRagAgentTrace({
  steps,
  streaming,
}: {
  steps: WikiRagAgentStep[]
  streaming?: boolean
  defaultOpen?: boolean
}) {
  const t = useT()
  const [openId, setOpenId] = useState<string | null>(null)
  const running = steps.some((s) => s.status === 'running')
  const live = Boolean(streaming || running)

  const view = useMemo(() => {
    const plans = steps.filter((s) => s.kind === 'plan')
    const tools = byIteration(steps, 'tool')
    const notes = byIteration(steps, 'observe')
    const checks = byIteration(steps, 'critique')
    const goal = steps.find((s) => s.kind === 'goal')
    const rows = plans.length
      ? plans
      : steps.filter((s) => s.kind === 'tool' || s.kind === 'critique')
    return { goal, rows, tools, notes, checks }
  }, [steps])

  if (!steps.length) return null

  const current = steps.find((s) => s.status === 'running')

  return (
    <div className={`wikirag-trace ${live ? 'wikirag-trace--live' : ''}`}>
      <div className="wikirag-trace-head">
        <p className="wikirag-trace-title">{live ? current?.title || t('wikirag.chat.traceLive') : t('wikirag.chat.traceDoneTitle')}</p>
        {view.goal?.detail ? <p className="wikirag-trace-goal">{view.goal.detail}</p> : null}
      </div>

      {!view.rows.length ? (
        <ol className="wikirag-trace-block wikirag-trace-plain">
          {steps
            .filter((step) => step.kind !== 'goal')
            .map((step, index) => (
              <li key={step.id}>
                <span className={`wikirag-step-num ${step.status === 'running' ? 'wikirag-step-num--run' : ''}`}>{index + 1}</span>
                <span>{step.title}</span>
              </li>
            ))}
        </ol>
      ) : null}

      {view.rows.length ? (
        <section className="wikirag-trace-block" aria-label={t('wikirag.chat.tracePlan')}>
          <h3>{t('wikirag.chat.tracePlan')}</h3>
          <ol>
            {view.rows.map((step, index) => (
              <li key={`plan-${step.id}`}>
                <span className="wikirag-step-num">{index + 1}</span>
                <span>{step.title}</span>
              </li>
            ))}
          </ol>
        </section>
      ) : null}

      {view.rows.length ? (
        <section className="wikirag-trace-block" aria-label={t('wikirag.chat.traceRun')}>
          <h3>{t('wikirag.chat.traceRun')}</h3>
          <ol className="wikirag-trace-run">
            {view.rows.map((step, index) => {
              const key = step.iteration || index + 1
              const tool = view.tools.get(key)
              const note = view.notes.get(key)
              const check = view.checks.get(key)
              const run = tool || check
              const status = !run ? 'wait' : run.status === 'failed' ? 'fail' : run.status === 'running' ? 'run' : 'done'
              const detail = (run?.detail || note?.detail || '').trim()
              const opened = openId === step.id
              return (
                <li key={`run-${step.id}`} className={status === 'run' ? 'is-run' : ''}>
                  <div className="wikirag-run-row">
                    <span className={`wikirag-step-num wikirag-step-num--${status}`}>{index + 1}</span>
                    <div className="min-w-0 flex-1">
                      <p>{step.title}</p>
                      <p className="wikirag-run-status">
                        {status === 'wait'
                          ? t('wikirag.chat.traceWait')
                          : status === 'run'
                            ? t('wikirag.chat.traceRunNow')
                            : status === 'fail'
                              ? t('wikirag.chat.traceFail')
                              : note?.title || t('wikirag.chat.traceReady')}
                      </p>
                    </div>
                    {detail ? (
                      <button type="button" className="wikirag-run-more" onClick={() => setOpenId(opened ? null : step.id)}>
                        {opened ? t('wikirag.chat.traceHide') : t('wikirag.chat.traceMore')}
                      </button>
                    ) : null}
                  </div>
                  {opened && detail ? <pre className="wikirag-run-detail">{detail}</pre> : null}
                </li>
              )
            })}
          </ol>
        </section>
      ) : null}

      {steps.some((step) => step.kind === 'critique') ? (
        <section className="wikirag-trace-block" aria-label={t('wikirag.chat.traceCheck')}>
          <h3>{t('wikirag.chat.traceCheck')}</h3>
          <ol>
            {steps
              .filter((step) => step.kind === 'critique')
              .map((step, index) => (
                <li key={`check-${step.id}`}>
                  <span className="wikirag-step-num wikirag-step-num--done">{index + 1}</span>
                  <span>
                    {step.title}
                    {step.detail ? (
                      <span className="mt-0.5 block text-[12px] leading-snug text-[var(--color-fg-muted)]">{step.detail}</span>
                    ) : null}
                  </span>
                </li>
              ))}
          </ol>
        </section>
      ) : null}
    </div>
  )
}
