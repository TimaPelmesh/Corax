import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import type { WikiRagChatParsed } from '../../api'
import { useT } from '../../i18n/LocaleContext'
import { AppDrawer } from '../ui/AppDrawer'
import {
  isWikiRagChatPending,
  loadWikiRagChats,
  newWikiRagSession,
  saveWikiRagChats,
  sendWikiRagChatMessage,
  subscribeWikiRagChats,
  type WikiRagChatMode,
  type WikiRagChatSession,
  type WikiRagChatTurn,
} from '../../lib/wikiragChatStore'
import { loadWikiRagLmSettings, subscribeWikiRagLmSettings } from '../../lib/wikiragLmSettings'
import { cleanAssistantText, streamDisplayText } from '../../lib/wikiragStreamDisplay'
import { SystemPromptEditor } from './SystemPromptEditor'
import { IconClose, IconFolder, IconMenu, IconSend } from '../icons'
import { WikiRagAgentTrace } from './WikiRagAgentTrace'
import { WikiRagMessageCopy } from './WikiRagMessageCopy'
import { WikiRagStreamAnswer } from './WikiRagStreamAnswer'
import { WikiRagTokenRate } from './WikiRagTokenRate'

const EMPTY_ANSWER_MARKERS = new Set(['(пустой ответ)'])
const CHAT_MODE_KEY = 'inventory-wikirag-chat-mode-v1'

function loadChatMode(): WikiRagChatMode {
  try {
    return localStorage.getItem(CHAT_MODE_KEY) === 'agent' ? 'agent' : 'ask'
  } catch {
    return 'ask'
  }
}

function downloadAgentFile(
  text: string,
  file?: { name?: string; mime?: string; base64?: string } | null,
) {
  let blob: Blob
  let filename = 'corax-zayavka.md'
  if (file?.base64) {
    const binary = atob(file.base64)
    const bytes = new Uint8Array(binary.length)
    for (let i = 0; i < binary.length; i += 1) bytes[i] = binary.charCodeAt(i)
    blob = new Blob([bytes], {
      type: file.mime || 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    })
    filename = file.name || 'corax-zayavka.xlsx'
  } else {
    blob = new Blob([text], { type: 'text/markdown;charset=utf-8' })
  }
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  document.body.appendChild(link)
  link.click()
  link.remove()
  URL.revokeObjectURL(url)
}

function assistantRawText(t: WikiRagChatTurn): string {
  if (t.role !== 'assistant' || t.error) return t.content
  const fromParsed = t.parsed?.answer?.trim()
  if (fromParsed && !EMPTY_ANSWER_MARKERS.has(fromParsed) && !fromParsed.startsWith('{')) {
    if (!fromParsed.includes('"answer"')) return fromParsed
  }
  return t.content
}

function WikiRagSources({
  sources,
  onOpenDocument,
}: {
  sources: NonNullable<WikiRagChatParsed['sources']>
  onOpenDocument?: (id: number) => void
}) {
  const t = useT()
  const tableLabels: Record<string, string> = {
    computers: 'ПК',
    hardware: 'Железо',
    software: 'ПО',
    software_stats: 'Статистика ПО',
    users: 'Пользователи',
    printers: 'Принтеры',
    network: 'Сеть',
    tickets: 'Заявки',
    tags: 'Теги',
    readme: 'Индекс',
  }

  return (
    <ol className="m-0 list-none space-y-2 p-0">
      {sources.slice(0, 12).map((source, index) => {
        const fullPath = (source.filename || source.label || '').replace(/\\/g, '/')
        const baseName =
          fullPath.split('/').filter(Boolean).pop() || t('wikirag.chat.sourceFallback')
        const table = source.source_table
          ? tableLabels[source.source_table] || source.source_table
          : ''
        const meta = [fullPath.includes('/') ? fullPath : '', source.hostname, table]
          .filter(Boolean)
          .join(' · ')
        const content = (
          <>
            <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-md bg-[var(--color-primary-muted)] text-[10px] font-bold tabular-nums text-[var(--color-primary)]">
              {index + 1}
            </span>
            <span className="min-w-0 flex-1">
              <span className="block truncate text-[13px] font-semibold text-[var(--color-fg)]">
                {baseName}
              </span>
              {meta ? (
                <span className="mt-0.5 block truncate text-[10px] text-[var(--color-fg-subtle)]">
                  {meta}
                </span>
              ) : null}
              {source.excerpt ? (
                <span className="mt-1.5 line-clamp-3 block text-[11px] leading-relaxed text-[var(--color-fg-muted)]">
                  {source.excerpt}
                </span>
              ) : null}
            </span>
          </>
        )
        return (
          <li key={`${source.document_id || 'source'}-${index}`}>
            {source.document_id ? (
              <button
                type="button"
                className="flex w-full items-start gap-2.5 rounded-xl border border-[var(--color-border)] bg-[var(--color-surface)] px-3 py-2.5 text-left transition hover:bg-[var(--color-bg-muted)]"
                onClick={() => onOpenDocument?.(source.document_id)}
              >
                {content}
              </button>
            ) : (
              <div className="flex items-start gap-2.5 rounded-xl border border-[var(--color-border)] px-3 py-2.5">
                {content}
              </div>
            )}
          </li>
        )
      })}
    </ol>
  )
}

export function WikiRagChat({
  onClose,
  onOpenDocument,
  onOpenKnowledge,
  knowledgeCount,
  initialDraft,
}: {
  onClose?: () => void
  onOpenDocument?: (id: number) => void
  onOpenKnowledge?: () => void
  knowledgeCount?: number
  initialDraft?: string
}) {
  const t = useT()
  const fallbackTitle = t('wikirag.chat.newSessionTitle')
  const emptyModelResponse = t('wikirag.chat.emptyModelResponse')
  const errorFallback = t('wikirag.chat.lmError')

  const [sessions, setSessions] = useState<WikiRagChatSession[]>(() => loadWikiRagChats(fallbackTitle).sessions)
  const [activeId, setActiveId] = useState(() => loadWikiRagChats(fallbackTitle).activeId)
  const [input, setInput] = useState('')
  const draftApplied = useRef(false)
  const [pendingTick, setPendingTick] = useState(0)
  const [sessionsOpen, setSessionsOpen] = useState(false)
  const [sourcesFor, setSourcesFor] = useState<number | null>(null)
  const [promptOpen, setPromptOpen] = useState(false)
  const [chatMode, setChatMode] = useState<WikiRagChatMode>(loadChatMode)
  const [lmModel, setLmModel] = useState(() => loadWikiRagLmSettings().model)
  const scrollRef = useRef<HTMLDivElement>(null)
  const textareaRef = useRef<HTMLTextAreaElement>(null)

  useEffect(() => {
    if (draftApplied.current) return
    const text = initialDraft?.trim()
    if (!text) return
    draftApplied.current = true
    setInput(text)
  }, [initialDraft])

  const active = sessions.find((s) => s.id === activeId) ?? sessions[0]
  const turns = useMemo(() => active?.turns ?? [], [active])
  const sending = Boolean(active && isWikiRagChatPending(active.id))
  const modelLabel = lmModel.trim() || t('wikirag.chat.modelAuto')

  useEffect(() => subscribeWikiRagLmSettings(() => setLmModel(loadWikiRagLmSettings().model)), [])

  function chooseMode(next: WikiRagChatMode) {
    setChatMode(next)
    try {
      localStorage.setItem(CHAT_MODE_KEY, next)
    } catch {
      /* ignore */
    }
  }
  void pendingTick

  const hydrate = useCallback(() => {
    const st = loadWikiRagChats(fallbackTitle)
    setSessions(st.sessions)
    setActiveId((id) => (st.sessions.some((s) => s.id === id) ? id : st.activeId))
    setPendingTick((n) => n + 1)
  }, [fallbackTitle])

  useEffect(() => {
    saveWikiRagChats(sessions, activeId)
  }, [sessions, activeId])

  useEffect(() => subscribeWikiRagChats(hydrate), [hydrate])

  useEffect(() => {
    if (sourcesFor === null) return
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setSourcesFor(null)
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [sourcesFor])

  const [filePreview, setFilePreview] = useState<number | null>(null)
  const wasSending = useRef(false)

  useEffect(() => {
    const el = scrollRef.current
    if (!el) return
    el.scrollTop = el.scrollHeight
  }, [activeId])

  useEffect(() => {
    const started = sending && !wasSending.current
    wasSending.current = sending
    if (!started) return
    const frame = window.requestAnimationFrame(() => {
      const el = scrollRef.current
      const anchor = el?.querySelector<HTMLElement>('[data-live-turn]')
      if (!el || !anchor) return
      const next = el.scrollTop + anchor.getBoundingClientRect().top - el.getBoundingClientRect().top - 8
      el.scrollTo({ top: Math.max(0, next), behavior: 'smooth' })
    })
    return () => window.cancelAnimationFrame(frame)
  }, [sending])

  useEffect(() => {
    const el = textareaRef.current
    if (!el) return
    el.style.height = '0px'
    el.style.height = `${Math.min(140, Math.max(44, el.scrollHeight))}px`
  }, [input])

  function persist(nextSessions: WikiRagChatSession[], nextActive: string) {
    setSessions(nextSessions)
    setActiveId(nextActive)
    saveWikiRagChats(nextSessions, nextActive)
  }

  function addSession() {
    const s = newWikiRagSession(fallbackTitle)
    persist([...sessions, s], s.id)
    setInput('')
  }

  function clearActive() {
    if (!active || sending) return
    const next = sessions.map((s) =>
      s.id === active.id ? { ...s, turns: [], title: fallbackTitle, updatedAt: Date.now() } : s,
    )
    persist(next, active.id)
    setInput('')
  }

  function closeSession(id: string) {
    if (isWikiRagChatPending(id)) return
    if (sessions.length <= 1) {
      const s = newWikiRagSession(fallbackTitle)
      persist([s], s.id)
      return
    }
    const next = sessions.filter((s) => s.id !== id)
    const nextActive = activeId === id ? next[0].id : activeId
    persist(next, nextActive)
  }

  function focusComposer() {
    const el = textareaRef.current
    if (!el) return
    // Keep typing during generation — do not leave focus on the send button.
    requestAnimationFrame(() => {
      el.focus({ preventScroll: true })
      const len = el.value.length
      try {
        el.setSelectionRange(len, len)
      } catch {
        /* ignore */
      }
    })
  }

  function send() {
    const q = input.trim()
    if (!q || !active || sending) return
    setInput('')
    sendWikiRagChatMessage({
      sessionId: active.id,
      message: q,
      fallbackTitle,
      emptyModelResponse,
      errorFallback,
      chatMode,
    })
    setPendingTick((n) => n + 1)
    focusComposer()
  }

  const lastAssistantIdx = (() => {
    for (let i = turns.length - 1; i >= 0; i--) {
      if (turns[i].role === 'assistant') return i
    }
    return -1
  })()
  const liveUserIdx = sending
    ? turns.reduce((found, turn, index) => (turn.role === 'user' ? index : found), -1)
    : -1

  const visibleTurns = turns.filter((turn, i) => {
    if (turn.role === 'user' || turn.error) return true
    const streamingThis = sending && i === lastAssistantIdx
    if (streamingThis) return true
    return Boolean(cleanAssistantText(assistantRawText(turn)).trim())
  })
  const sourceTurn = sourcesFor === null ? null : turns[sourcesFor]

  return (
    <div className="relative flex h-full min-h-0 overflow-hidden text-[var(--color-fg)]">
      {sessionsOpen ? (
        <button
          type="button"
          className="absolute inset-0 z-20 bg-slate-950/30 lg:hidden"
          onClick={() => setSessionsOpen(false)}
          aria-label={t('common.close')}
        />
      ) : null}

      <aside
        className={`absolute inset-y-0 left-0 z-30 flex w-[min(17rem,86vw)] shrink-0 flex-col border-r border-[var(--color-border)]/80 bg-[color-mix(in_srgb,var(--color-surface)_96%,transparent)] p-3.5 backdrop-blur-md transition-transform lg:static lg:z-auto lg:w-[15.5rem] lg:translate-x-0 lg:rounded-bl-[1.35rem] ${
          sessionsOpen ? 'translate-x-0' : '-translate-x-full'
        }`}
      >
        <div className="flex items-center gap-2 pb-2">
          <button
            type="button"
            onClick={addSession}
            className="wikirag-chrome-btn inline-flex h-9 min-w-0 flex-1 items-center justify-center gap-1.5 border border-[var(--color-primary)]/20 bg-[var(--color-primary-muted)] px-3 text-[12px] font-semibold text-[var(--color-primary)] transition hover:border-[var(--color-primary)]/40 hover:bg-[var(--color-primary)] hover:text-white"
          >
            <svg viewBox="0 0 16 16" className="h-3.5 w-3.5" aria-hidden fill="none" stroke="currentColor" strokeWidth="1.8">
              <path d="M8 3.2v9.6M3.2 8h9.6" strokeLinecap="round" />
            </svg>
            {t('wikirag.chat.newChat')}
          </button>
          <button
            type="button"
            onClick={() => setSessionsOpen(false)}
            className="rounded-lg p-2 text-[var(--color-fg-muted)] hover:bg-[var(--color-bg-muted)] lg:hidden"
            aria-label={t('common.close')}
          >
            <IconClose className="h-4 w-4" />
          </button>
        </div>
        <div className="min-h-0 flex-1 space-y-1 overflow-y-auto py-1 [scrollbar-gutter:stable]">
          {sessions
            .slice()
            .sort((a, b) => b.updatedAt - a.updatedAt)
            .map((s) => (
              <button
                key={s.id}
                type="button"
                onClick={() => {
                  setActiveId(s.id)
                  setInput('')
                  setSourcesFor(null)
                  setSessionsOpen(false)
                }}
                className={`group flex w-full items-center gap-2 rounded-xl px-3 py-2.5 text-left transition ${
                  s.id === activeId
                    ? 'bg-[var(--color-primary-muted)] text-[var(--color-primary)]'
                    : 'text-[var(--color-fg-muted)] hover:bg-[var(--color-bg-muted)] hover:text-[var(--color-fg)]'
                }`}
                title={s.title}
              >
                <span className="min-w-0 flex-1 truncate text-[12px] font-medium">{s.title}</span>
                {isWikiRagChatPending(s.id) ? <span className="shrink-0 text-xs opacity-60">…</span> : null}
                {sessions.length > 1 && !isWikiRagChatPending(s.id) ? (
                  <span
                    role="button"
                    tabIndex={0}
                    className="invisible shrink-0 rounded p-0.5 text-[var(--color-fg-subtle)] opacity-0 transition-[opacity,color] hover:text-[var(--color-fg)] focus:visible focus:opacity-100 group-hover:visible group-hover:opacity-100"
                    onClick={(e) => {
                      e.stopPropagation()
                      closeSession(s.id)
                    }}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter') {
                        e.stopPropagation()
                        closeSession(s.id)
                      }
                    }}
                    aria-label={t('wikirag.chat.closeChat')}
                  >
                    ×
                  </span>
                ) : null}
              </button>
            ))}
        </div>
        <button
          type="button"
          onClick={clearActive}
          disabled={!turns.length || sending}
          className="mt-1 shrink-0 rounded-lg px-3 py-2 text-left text-[11px] font-medium text-[var(--color-fg-muted)] hover:bg-[var(--color-bg-muted)] hover:text-[var(--color-fg)] disabled:opacity-30"
        >
          {t('wikirag.chat.clear')}
        </button>
      </aside>

      <div className="wikirag-chat-main flex min-w-0 flex-1 flex-col">
      <header className="flex shrink-0 flex-wrap items-center gap-2 border-b border-[var(--color-border)] bg-[var(--color-bg)] px-4 py-3 sm:px-5">
        <button
          type="button"
          onClick={() => setSessionsOpen(true)}
          className="rounded-xl p-1.5 text-[var(--color-fg-muted)] hover:bg-[var(--color-bg-muted)] lg:hidden"
          aria-label={t('wikirag.chat.newChat')}
        >
          <IconMenu className="h-4 w-4" />
        </button>
        <div className="min-w-0 flex-1">
          <p className="truncate text-[13px] font-semibold tracking-tight text-[var(--color-fg)]">
            {active?.title || fallbackTitle}
          </p>
          <p className="truncate text-[11px] text-[var(--color-fg-subtle)]">
            {t('wikirag.chat.agentLine')}
          </p>
        </div>
        <button
          type="button"
          onClick={() => setPromptOpen((open) => !open)}
          className={`shrink-0 rounded-full border px-2.5 py-1 text-[11px] font-semibold transition ${
            promptOpen
              ? 'border-[var(--color-primary)] bg-[var(--color-primary-muted)] text-[var(--color-primary)]'
              : 'border-[var(--color-border)] text-[var(--color-fg-muted)] hover:bg-[var(--color-bg-muted)] hover:text-[var(--color-fg)]'
          }`}
        >
          {t('settingsLlm.systemPrompt')}
        </button>
        <span className="wikirag-model-chip hidden sm:inline-flex" title={`${t('wikirag.chat.modelChip')}: ${modelLabel}`}>
          <span>{t('wikirag.chat.modelChip')}</span>
          <b>{modelLabel}</b>
        </span>
        <Link
          to="/knowledge-base/map"
          className="wikirag-chrome-btn inline-flex shrink-0 items-center border border-[var(--color-border)] bg-[var(--color-surface)] px-3 py-1 text-[11px] font-semibold text-[var(--color-fg)] transition hover:bg-[var(--color-bg-muted)]"
        >
          {t('nav.knowledgeMap')}
        </Link>
        {onOpenKnowledge ? (
          <button
            type="button"
            onClick={onOpenKnowledge}
            className="wikirag-chrome-btn inline-flex shrink-0 items-center gap-1.5 border border-[var(--color-primary)]/25 bg-[var(--color-primary-muted)] px-3 py-1 text-[11px] font-semibold text-[var(--color-primary)] transition hover:border-[var(--color-primary)]/50"
          >
            <IconFolder className="h-3.5 w-3.5 text-[var(--color-primary)]" />
            <span className="hidden sm:inline">{t('wikirag.library.title')}</span>
            {typeof knowledgeCount === 'number' ? (
              <span className="rounded-full bg-[var(--color-surface)] px-1.5 py-0.5 text-[10px] font-bold tabular-nums text-[var(--color-primary)]">
                {knowledgeCount}
              </span>
            ) : null}
          </button>
        ) : null}
        {onClose ? (
          <button
            type="button"
            onClick={onClose}
            className="shrink-0 rounded-xl p-1.5 text-[var(--color-fg-muted)] hover:bg-[var(--color-bg-muted)] hover:text-[var(--color-fg)]"
            aria-label={t('wikirag.chat.collapse')}
          >
            <IconClose className="h-4 w-4" />
          </button>
        ) : null}
      </header>

      {promptOpen ? (
        <div className="shrink-0 border-b border-[var(--color-border)] py-3">
          <SystemPromptEditor compact />
        </div>
      ) : null}

      <div
        ref={scrollRef}
        className="wikirag-chat-scroll min-h-0 flex-1 overflow-y-auto px-3.5 py-4 sm:px-6 [scrollbar-gutter:stable]"
      >
        <div className="mx-auto w-full max-w-3xl space-y-5">
        {visibleTurns.length === 0 && !sending ? (
          <div className="wikirag-empty mx-auto max-w-xl space-y-4 pt-6">
            <div className="space-y-1.5">
              <h2 className="text-[15px] font-semibold tracking-tight text-[var(--color-fg)]">Wiki Ассистент</h2>
              <p className="max-w-lg text-[13px] leading-relaxed text-[var(--color-fg-muted)]">
                {chatMode === 'agent' ? t('wikirag.chat.agentEmptyHint') : t('wikirag.chat.emptyHint')}
              </p>
            </div>
            <div className="flex flex-col gap-1.5">
              {(chatMode === 'agent'
                ? [t('wikirag.chat.agentSample1'), t('wikirag.chat.agentSample2'), t('wikirag.chat.agentSample3')]
                : [t('wikirag.chat.sample1'), t('wikirag.chat.sample2'), t('wikirag.chat.sample3'), t('wikirag.chat.sample4')]
              ).map((hint) => (
                <button
                  key={hint}
                  type="button"
                  className="wikirag-suggestion rounded-xl border border-[var(--color-border)] bg-[var(--color-surface)] px-3 py-2 text-left text-[13px] leading-snug text-[var(--color-fg-muted)] transition-colors hover:bg-[var(--color-bg-muted)] hover:text-[var(--color-fg)]"
                  onClick={() => setInput(hint)}
                >
                  {hint}
                </button>
              ))}
            </div>
          </div>
        ) : (
          visibleTurns.map((turn) => {
            const turnIdx = turns.indexOf(turn)
            const isUser = turn.role === 'user'
            const streamingThis = !isUser && sending && turnIdx === lastAssistantIdx
            const raw = isUser ? turn.content : assistantRawText(turn)
            const streamView = !isUser && streamingThis ? streamDisplayText(raw, { streaming: true }) : null
            const display = isUser
              ? raw
              : streamingThis
                ? streamView?.text || ''
                : cleanAssistantText(raw)
            const askedAs = turns[turnIdx - 1]?.mode
            const job = askedAs === 'agent' || (!askedAs && chatMode === 'agent' && streamingThis)
            const acceptance = turn.meta?.acceptance
            const agentGap = Boolean(job && !streamingThis && acceptance && acceptance.passed === false)
            const attached = turn.meta?.file
            const offersFile =
              job && !streamingThis && (Boolean(attached?.base64) || /скачать/i.test(display))
            return (
              <div
                key={`${activeId}-${turnIdx}-${turn.role}`}
                data-live-turn={turnIdx === liveUserIdx ? '' : undefined}
                className={`wikirag-turn flex ${isUser ? 'justify-end' : 'justify-start'}`}
              >
                <div
                  className={`min-w-0 ${
                    isUser
                      ? 'max-w-[min(36rem,88%)]'
                      : turn.error
                        ? 'max-w-[min(42rem,94%)]'
                        : 'w-full'
                  }`}
                >
                  {isUser ? (
                    <div className="group/msg relative">
                      {turn.mode === 'agent' ? (
                        <div className="mb-1.5 flex justify-end">
                          <span className="wikirag-request-badge">{t('wikirag.chat.requestBadge')}</span>
                        </div>
                      ) : null}
                      <div className="wikirag-msg-in rounded-[1.35rem] rounded-br-md bg-[var(--color-primary)] px-4 py-2.5 text-[13.5px] leading-relaxed text-white shadow-sm">
                        <p className="whitespace-pre-wrap">{display}</p>
                      </div>
                      <div className="mt-1.5 flex justify-end">
                        <WikiRagMessageCopy text={display} tone="muted" />
                      </div>
                    </div>
                  ) : turn.error ? (
                    <div className="group/msg relative">
                      <div className="wikirag-msg-in rounded-2xl border border-red-500/25 bg-red-500/5 px-4 py-3 text-[13px] leading-relaxed text-[var(--color-fg-muted)]">
                        <p className="whitespace-pre-wrap">{display}</p>
                      </div>
                      <div className="mt-1.5 flex justify-start">
                        <WikiRagMessageCopy text={display} />
                      </div>
                    </div>
                  ) : (
                    <div className={`wikirag-assistant-card group/msg space-y-3 ${agentGap ? 'wikirag-assistant-card--gap' : ''}`}>
                      <div className="flex items-center gap-2">
                        <p className="min-w-0 flex-1 text-[12px] text-[var(--color-fg-muted)]">
                          <span className="font-semibold text-[var(--color-primary)]">CORAX</span>
                          {' · '}
                          {streamingThis
                            ? job
                              ? t('wikirag.chat.workingAgent')
                              : t('wikirag.chat.workingAsk')
                            : job
                              ? agentGap
                                ? t('wikirag.chat.agentGap')
                                : t('wikirag.chat.doneAgent')
                              : t('wikirag.chat.doneAsk')}
                        </p>
                        {!streamingThis && display.trim() ? <WikiRagMessageCopy text={display} /> : null}
                      </div>

                      {turn.trace?.length ? (
                        <WikiRagAgentTrace
                          steps={turn.trace}
                          streaming={streamingThis}
                          defaultOpen={streamingThis}
                          acceptance={streamingThis ? null : acceptance}
                        />
                      ) : null}

                      {streamingThis && !display && !turn.trace?.length && turn.progressLabel ? (
                        <p className="wikirag-progress-live text-[12.5px] text-[var(--color-fg-subtle)]">
                          {turn.progressLabel}
                        </p>
                      ) : null}

                      {display || !streamingThis ? (
                        <div className="wikirag-answer-body">
                          <WikiRagStreamAnswer text={display} streaming={streamingThis} />
                        </div>
                      ) : null}

                      {job && !streamingThis && turn.meta?.draft?.draft_hash ? (
                        <p className="mt-2 text-[12px] text-[var(--color-fg-muted)]">
                          {t('wikirag.chat.draftHash')}: {turn.meta.draft.draft_hash}
                        </p>
                      ) : null}

                      {offersFile ? (
                        <div className="wikirag-deliver">
                          <p className="wikirag-deliver-name">{attached?.name || 'corax-zayavka.md'}</p>
                          <p>{t('wikirag.chat.openRequest')}</p>
                          <div className="flex gap-1.5">
                            <button
                              type="button"
                              onClick={() => setFilePreview((current) => (current === turnIdx ? null : turnIdx))}
                            >
                              {filePreview === turnIdx ? t('wikirag.chat.deliverHide') : t('wikirag.chat.deliverPreview')}
                            </button>
                            <button type="button" className="is-primary" onClick={() => downloadAgentFile(display, attached)}>
                              {t('wikirag.chat.deliverFile')}
                            </button>
                          </div>
                          {filePreview === turnIdx ? <pre className="wikirag-deliver-preview">{display}</pre> : null}
                        </div>
                      ) : null}

                      <div className="flex flex-wrap items-center gap-2">
                        <WikiRagTokenRate
                          provider={turn.meta?.llm?.provider || turn.meta?.provider}
                          streaming={streamingThis}
                          streamTokens={turn.streamTokens}
                          streamChars={turn.streamChars}
                          streamStartedAt={turn.streamStartedAt}
                          tokensPerSecond={turn.tokensPerSecond}
                        />
                        {turn.parsed?.sources?.length ? (
                          <button
                            type="button"
                            onClick={() => setSourcesFor(turnIdx)}
                            className="inline-flex items-center gap-2 rounded-full border border-[var(--color-border)] bg-[var(--color-surface)] px-2.5 py-1 text-[11px] font-semibold text-[var(--color-fg-muted)] transition hover:bg-[var(--color-bg-muted)] hover:text-[var(--color-fg)]"
                          >
                            {t('wikirag.chat.sources')}
                            <span className="rounded-full bg-[var(--color-primary-muted)] px-1.5 py-0.5 text-[10px] tabular-nums text-[var(--color-primary)]">
                              {turn.parsed.sources.length}
                            </span>
                          </button>
                        ) : null}
                      </div>
                    </div>
                  )}
                </div>
              </div>
            )
          })
        )}
        </div>
      </div>

      <div className="wikirag-composer-dock shrink-0 px-3.5 pb-3.5 pt-3 sm:px-6">
        <div className="mx-auto w-full max-w-3xl">
        <div className="mb-2.5 flex flex-wrap items-center gap-2">
          <div className="wikirag-mode" role="tablist" aria-label={t('wikirag.chat.agentLine')}>
            <button
              type="button"
              role="tab"
              aria-selected={chatMode === 'ask'}
              className={chatMode === 'ask' ? 'is-on' : ''}
              onClick={() => chooseMode('ask')}
            >
              {t('wikirag.chat.askMode')}
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={chatMode === 'agent'}
              className={chatMode === 'agent' ? 'is-on' : ''}
              onClick={() => chooseMode('agent')}
            >
              {t('wikirag.chat.agentMode')}
            </button>
          </div>
        </div>
        <div className="wikirag-composer flex items-end gap-2 rounded-[1.4rem] border border-[var(--color-border)] bg-[var(--color-surface)] px-3 py-2.5">
          <textarea
            ref={textareaRef}
            value={input}
            onChange={(e) => setInput(e.target.value)}
            rows={1}
            placeholder={chatMode === 'agent' ? t('wikirag.chat.agentPlaceholder') : t('wikirag.chat.promptPlaceholder')}
            className="wikirag-composer-input max-h-[140px] min-h-[44px] flex-1 resize-none border-0 bg-transparent px-1.5 py-2 text-[14px] leading-relaxed outline-none ring-0 placeholder:text-[var(--color-fg-subtle)] focus:outline-none focus:ring-0 focus-visible:outline-none"
            onKeyDown={(e) => {
              if (e.key === 'Enter' && !e.shiftKey) {
                e.preventDefault()
                send()
              }
            }}
          />
          <button
            type="button"
            disabled={sending || !input.trim()}
            onClick={send}
            onMouseDown={(e) => e.preventDefault()}
            className="mb-0.5 inline-flex h-10 w-10 shrink-0 items-center justify-center rounded-2xl bg-[var(--color-primary)] text-white shadow-sm outline-none transition hover:bg-[var(--color-primary-hover)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-primary)]/35 disabled:cursor-not-allowed disabled:opacity-35"
            aria-label={t('wikirag.chat.send')}
            title={t('wikirag.chat.send')}
          >
            <IconSend className="h-[18px] w-[18px]" />
          </button>
        </div>
        </div>
      </div>
      </div>
      <AppDrawer
        open={Boolean(sourceTurn?.parsed?.sources?.length)}
        onClose={() => setSourcesFor(null)}
        title={t('wikirag.chat.sources')}
        subtitle={sourceTurn?.parsed?.sources?.length ? String(sourceTurn.parsed.sources.length) : undefined}
        width="md"
      >
        {sourceTurn?.parsed?.sources?.length ? (
          <WikiRagSources
            sources={sourceTurn.parsed.sources}
            onOpenDocument={(id) => {
              setSourcesFor(null)
              onOpenDocument?.(id)
            }}
          />
        ) : null}
      </AppDrawer>
    </div>
  )
}
