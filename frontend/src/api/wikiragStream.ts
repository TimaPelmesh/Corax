/** WikiRAG SSE streaming helpers. */

import {
  API_PREFIX,
  WIKIRAG_LM_TIMEOUT_MS,
  apiUrl,
  getCookie,
  requestTimeoutMessage,
} from './client'
import type { WikiRagAgentStep, WikiRagChatResponse, WikiRagProgress } from './types'

async function streamWikiRagSse(
  path: string,
  body: object,
  callbacks: {
    onMeta?: (meta: WikiRagChatResponse['meta']) => void
    onProgress?: (progress: WikiRagProgress) => void
    onStep?: (step: WikiRagAgentStep) => void
    onDelta: (text: string) => void
    onDone: (response: WikiRagChatResponse) => void
  },
): Promise<void> {
  const headers = new Headers({ 'Content-Type': 'application/json', Accept: 'text/event-stream' })
  const csrf = getCookie('csrf_token')
  if (csrf) headers.set('X-CSRF-Token', csrf)
  const ctrl = new AbortController()
  const tid = window.setTimeout(() => ctrl.abort(), WIKIRAG_LM_TIMEOUT_MS)
  try {
    const res = await fetch(apiUrl(`${API_PREFIX}${path}`), {
      method: 'POST',
      credentials: 'include',
      headers,
      body: JSON.stringify(body),
      signal: ctrl.signal,
    })
    if (!res.ok || !res.body) {
      const detail = await res.text().catch(() => res.statusText)
      throw new Error(detail || res.statusText)
    }
    const reader = res.body.getReader()
    const decoder = new TextDecoder()
    let buffer = ''
    const dispatch = (packet: string) => {
      const event = /^event:\s*(.+)$/m.exec(packet)?.[1]?.trim()
      const dataLine = /^data:\s*(.+)$/m.exec(packet)?.[1]
      if (!event || !dataLine) return
      let data: Record<string, unknown>
      try {
        data = JSON.parse(dataLine) as Record<string, unknown>
      } catch {
        return
      }
      if (event === 'meta') callbacks.onMeta?.((data as { meta?: WikiRagChatResponse['meta'] }).meta ?? (data as WikiRagChatResponse['meta']))
      if (event === 'progress') callbacks.onProgress?.(data as WikiRagProgress)
      if (event === 'step') callbacks.onStep?.(data as WikiRagAgentStep)
      if (event === 'delta' && typeof data.text === 'string') callbacks.onDelta(data.text)
      if (event === 'done') callbacks.onDone(data as WikiRagChatResponse)
      if (event === 'error') throw new Error(typeof data.error === 'string' ? data.error : 'Ошибка потока модели')
    }
    while (true) {
      const { done, value } = await reader.read()
      buffer += decoder.decode(value ?? new Uint8Array(), { stream: !done })
      let end = buffer.indexOf('\n\n')
      while (end >= 0) {
        dispatch(buffer.slice(0, end))
        buffer = buffer.slice(end + 2)
        end = buffer.indexOf('\n\n')
      }
      if (done) break
    }
  } catch (e) {
    if (e instanceof Error && e.name === 'AbortError') throw new Error(requestTimeoutMessage(path))
    throw e
  } finally {
    window.clearTimeout(tid)
  }
}

export function streamWikiRagChat(
  body: {
    message: string
    document_ids?: number[] | null
    history?: { role: 'user' | 'assistant'; content: string }[]
    lm_base_url?: string | null
    lm_model?: string | null
    include_corax?: boolean
    response_mode?: 'fast' | 'detailed'
    chat_mode?: 'ask' | 'agent'
    allow_writes?: boolean
    continue_answer?: boolean
    continue_from?: string
    agent_state?: {
      last_ticket_id?: string
      last_hostname?: string
      last_playbook?: string
    } | null
  },
  callbacks: {
    onMeta?: (meta: WikiRagChatResponse['meta']) => void
    onProgress?: (progress: WikiRagProgress) => void
    onStep?: (step: WikiRagAgentStep) => void
    onDelta: (text: string) => void
    onDone: (response: WikiRagChatResponse) => void
  },
): Promise<void> {
  return streamWikiRagSse('/wiki-rag/chat/stream', body, callbacks)
}

/** Публичный поиск инструкций. В теле нет документов и флага include_corax. */
export function streamWikiRagResearch(
  body: {
    message: string
    history?: { role: 'user' | 'assistant'; content: string }[]
    lm_base_url?: string | null
    lm_model?: string | null
  },
  callbacks: {
    onMeta?: (meta: WikiRagChatResponse['meta']) => void
    onProgress?: (progress: WikiRagProgress) => void
    onStep?: (step: WikiRagAgentStep) => void
    onDelta: (text: string) => void
    onDone: (response: WikiRagChatResponse) => void
  },
): Promise<void> {
  return streamWikiRagSse('/wiki-rag/research/stream', body, callbacks)
}
