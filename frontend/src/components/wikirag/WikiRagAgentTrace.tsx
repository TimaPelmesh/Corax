import { useMemo, useState } from 'react'
import type { WikiRagAgentStep, WikiRagChatResponse } from '../../api'
import { useT } from '../../i18n/LocaleContext'

type Acceptance = NonNullable<NonNullable<WikiRagChatResponse['meta']>['acceptance']>
type RowStatus = 'wait' | 'run' | 'done' | 'fail' | 'skip'

function rowStatus(plan: WikiRagAgentStep, run?: WikiRagAgentStep): RowStatus {
  if (plan.status === 'failed' || run?.status === 'failed') return 'fail'
  if (plan.status === 'skipped') return 'skip'
  if (plan.status === 'pending') return 'wait'
  if (plan.status === 'running' || run?.status === 'running') return 'run'
  if (plan.status === 'done' || run?.status === 'done') return 'done'
  if (!run) return 'wait'
  return 'done'
}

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
  acceptance,
}: {
  steps: WikiRagAgentStep[]
  streaming?: boolean
  defaultOpen?: boolean
  acceptance?: Acceptance | null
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
    const thoughts = steps.filter((s) => s.kind === 'critique' && (s.iteration || 0) >= 100)
    return { goal, plans, tools, notes, checks, thoughts }
  }, [steps])

  if (!steps.length) return null

  const current = steps.find((s) => s.status === 'running')

  return (
    <div className={`wikirag-trace ${live ? 'wikirag-trace--live' : ''}`}>
      <div className="wikirag-trace-head">
        <p className="wikirag-trace-title">{live ? current?.title || t('wikirag.chat.traceLive') : t('wikirag.chat.traceDoneTitle')}</p>
        {view.goal?.detail ? <p className="wikirag-trace-goal">{view.goal.detail}</p> : null}
      </div>

      {view.plans.length ? (
        <ol className="wikirag-trace-plan" aria-label={t('wikirag.chat.tracePlan')}>
          {view.plans.map((step, index) => {
            const key = step.iteration || index + 1
            const tool = view.tools.get(key)
            const note = view.notes.get(key)
            const check = view.checks.get(key)
            const run = tool || check
            const status = rowStatus(step, run)
            const detail = (run?.detail || note?.detail || '').trim()
            const opened = openId === step.id
            return (
              <li key={step.id} className={`is-${status === 'wait' ? 'wait' : status}`}>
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
                            : status === 'skip'
                              ? t('wikirag.chat.traceSkip')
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
      ) : (
        <ol className="wikirag-trace-plan">
          {steps
            .filter((step) => step.kind !== 'goal' && !((step.kind === 'critique') && (step.iteration || 0) >= 100))
            .map((step, index) => {
              const status =
                step.status === 'failed' ? 'fail' : step.status === 'skipped' ? 'skip' : step.status === 'pending' ? 'wait' : step.status === 'running' ? 'run' : 'done'
              const label =
                status === 'fail'
                  ? t('wikirag.chat.traceFail')
                  : status === 'skip'
                    ? t('wikirag.chat.traceSkip')
                    : status === 'wait'
                      ? t('wikirag.chat.traceWait')
                      : status === 'run'
                        ? t('wikirag.chat.traceRunNow')
                        : t('wikirag.chat.traceReady')
              return (
                <li key={step.id}>
                  <div className="wikirag-run-row">
                    <span className={`wikirag-step-num wikirag-step-num--${status}`}>{index + 1}</span>
                    <p>
                      {step.title}
                      <span className="wikirag-accept-missing"> {label}</span>
                    </p>
                  </div>
                </li>
              )
            })}
        </ol>
      )}

      {view.thoughts.length ? (
        <ol className="wikirag-thoughts" aria-label={t('wikirag.chat.traceCheck')}>
          {view.thoughts.map((step) => (
            <li key={step.id} className={step.status === 'running' ? 'is-run' : step.status === 'failed' ? 'is-fail' : 'is-done'}>
              <span className="wikirag-thought-dot" />
              <p>{step.title}</p>
            </li>
          ))}
        </ol>
      ) : null}

      {!live && acceptance && typeof acceptance.passed === 'boolean' ? (
        <div className={acceptance.passed ? 'wikirag-accept wikirag-accept--ok' : 'wikirag-accept wikirag-accept--gap'}>
          <p>
            {acceptance.passed
              ? acceptance.evidence?.ticket_id
                ? t('wikirag.chat.agentAcceptOk')
                : t('wikirag.chat.agentAcceptPark')
              : t('wikirag.chat.agentAcceptGap')}
            {!acceptance.passed && acceptance.evidence?.blocked_reason ? (
              <span className="wikirag-accept-missing"> {acceptance.evidence.blocked_reason}</span>
            ) : null}
            {!acceptance.passed && acceptance.evidence?.missing?.length ? (
              <span className="wikirag-accept-missing">
                {' '}
                {acceptance.evidence.missing
                  .slice(0, 4)
                  .map((item) => item.tool)
                  .join(', ')}
              </span>
            ) : null}
          </p>
        </div>
      ) : null}
    </div>
  )
}
