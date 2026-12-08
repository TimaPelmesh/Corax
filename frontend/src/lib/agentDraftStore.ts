export type AgentDraft = {
  ticket_id?: string | null
  summary?: string
  draft_hash?: string
  steps?: { text?: string; manual?: boolean }[]
  proposed_transition?: { from?: string; to?: string; actor?: string } | null
  operator_must_confirm?: boolean
  passed?: boolean
}

export type AgentSession = {
  last_ticket_id: string
  last_hostname: string
  last_playbook: string
}

const KEY = 'corax-agent-draft'
const SESSION_KEY = 'corax-agent-session'

export function saveAgentDraft(draft: AgentDraft) {
  try {
    sessionStorage.setItem(KEY, JSON.stringify(draft))
  } catch {
    /* the form still works without the stored draft */
  }
  window.dispatchEvent(new Event('corax-agent-draft'))
}

export function loadAgentDraft(): AgentDraft | null {
  try {
    const raw = sessionStorage.getItem(KEY)
    if (!raw) return null
    const parsed = JSON.parse(raw) as AgentDraft
    return parsed && typeof parsed === 'object' ? parsed : null
  } catch {
    return null
  }
}

export function loadAgentSession(): AgentSession | null {
  try {
    const raw = sessionStorage.getItem(SESSION_KEY)
    if (!raw) return null
    const parsed = JSON.parse(raw) as AgentSession
    if (!parsed || typeof parsed !== 'object') return null
    return {
      last_ticket_id: String(parsed.last_ticket_id || ''),
      last_hostname: String(parsed.last_hostname || ''),
      last_playbook: String(parsed.last_playbook || ''),
    }
  } catch {
    return null
  }
}

export function rememberAgentSession(next: Partial<AgentSession> | null | undefined) {
  if (!next) return
  const prev = loadAgentSession()
  const session: AgentSession = {
    last_ticket_id: String(next.last_ticket_id || prev?.last_ticket_id || ''),
    last_hostname: String(next.last_hostname || prev?.last_hostname || ''),
    last_playbook: String(next.last_playbook || prev?.last_playbook || ''),
  }
  if (!session.last_ticket_id && !session.last_hostname && !session.last_playbook) return
  try {
    sessionStorage.setItem(SESSION_KEY, JSON.stringify(session))
  } catch {
    /* the next question still stands on its own */
  }
}

export function draftMatchesTicket(draft: AgentDraft | null, ticketId: number | null): boolean {
  if (!draft || ticketId == null) return false
  const token = String(draft.ticket_id || '').replace(/\D/g, '')
  return token !== '' && token === String(ticketId)
}
