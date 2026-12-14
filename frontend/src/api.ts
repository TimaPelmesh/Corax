/** Public API surface — re-exports split modules for stable `from '../api'` imports. */

export {
  API_BASE,
  API_PREFIX,
  REQUEST_TIMEOUT_MS,
  WIKIRAG_IMPORT_TIMEOUT_MS,
  WIKIRAG_LM_TIMEOUT_MS,
  apiUrl,
  getCookie,
  request,
  requestTimeoutMessage,
  shouldAttachCsrf,
} from './api/client'
export type { RequestOptions } from './api/client'

export * from './api/types'
export {
  assistLiveWebSocketUrl,
  diagramLiveWebSocketUrl,
  llmLiveWebSocketUrl,
  networkMapLiveWebSocketUrl,
} from './api/ws'
export { streamWikiRagChat, streamWikiRagResearch } from './api/wikiragStream'
export { api, normalizeDashboardSummary } from './api/endpoints'
