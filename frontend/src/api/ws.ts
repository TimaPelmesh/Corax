/** Live WebSocket URL helpers for diagram / network map / LLM / Assist. */

import { API_BASE, API_PREFIX } from './client'

function liveWebSocketUrl(path: string): string {
  if (API_BASE) {
    const base = API_BASE.startsWith('http') ? API_BASE : `http://${API_BASE}`
    const u = new URL(base)
    u.protocol = u.protocol === 'https:' ? 'wss:' : 'ws:'
    const rootPath = u.pathname.replace(/\/$/, '')
    u.pathname = `${rootPath}${path}`
    u.search = ''
    u.hash = ''
    return u.toString()
  }
  const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
  return `${proto}//${window.location.host}${path}`
}

/** WebSocket для онлайн-присутствия и уведомлений об изменениях карты этажа. */
export function diagramLiveWebSocketUrl(diagramId: number): string {
  return liveWebSocketUrl(`${API_PREFIX}/diagrams/${diagramId}/live`)
}

/** WebSocket совместного редактирования карты сети. Отдельный канал, не этажи здания. */
export function networkMapLiveWebSocketUrl(sceneId: number): string {
  return liveWebSocketUrl(`${API_PREFIX}/network/map-scenes/${sceneId}/live`)
}

export function llmLiveWebSocketUrl(): string {
  return liveWebSocketUrl(`${API_PREFIX}/llm/live`)
}

export function assistLiveWebSocketUrl(sessionId: string): string {
  return liveWebSocketUrl(`${API_PREFIX}/assist/sessions/${sessionId}/live`)
}
