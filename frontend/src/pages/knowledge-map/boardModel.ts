export type BoardLane = 'computers' | 'software' | 'printers' | 'network' | 'knowledge'

export type BoardTone = 'success' | 'warning' | 'error' | 'info' | 'neutral'

export type BoardStatus =
  | 'online'
  | 'offline'
  | 'unknown'
  | 'catalog'
  | 'up'
  | 'warn'
  | 'down'
  | 'indexed'
  | 'pending'
  | 'indexError'
  | 'folder'

export type BoardCard = {
  id: string
  lane: BoardLane
  title: string
  detail: string
  tone: BoardTone
  status: BoardStatus
  href?: string
  drillId?: string
  documentId?: number
}

export type BoardPc = {
  id: number
  hostname: string
  os_name?: string | null
  model?: string | null
  ip_address?: string | null
  ping_status?: string | null
}

export type BoardSoftware = { name: string; count: number }

export type BoardPrinter = {
  id: number
  name: string
  ip_address?: string | null
  poll_status?: string | null
  toner_min_percent?: number | null
  location?: string | null
}

export type BoardDevice = {
  id: number
  hostname?: string | null
  sys_name?: string | null
  ip_address: string
  role?: string | null
  device_type?: string | null
  snmp_status?: string | null
}

export type BoardWikiNode = {
  id: string
  parent: string | null
  kind: string
  label: string
  path: string
  document_id: number | null
  index_status: string | null
  chunk_count: number
  docs: number
}

export const BOARD_LANES: BoardLane[] = ['computers', 'software', 'printers', 'network', 'knowledge']

export type GraphRole = 'core' | 'lane' | 'card'

export type GraphPoint = {
  id: string
  x: number
  y: number
  r: number
  role: GraphRole
  lane?: BoardLane
  cardId?: string
  label: string
}

const CORE = { x: 500, y: 330 }
const ANCHORS: Record<BoardLane, { x: number; y: number }> = {
  computers: { x: 188, y: 168 },
  software: { x: 812, y: 168 },
  printers: { x: 176, y: 512 },
  network: { x: 824, y: 512 },
  knowledge: { x: 500, y: 78 },
}

function fan(anchor: { x: number; y: number }, count: number, radius: number, center: { x: number; y: number }) {
  if (count <= 0) return []
  const base = Math.atan2(anchor.y - center.y, anchor.x - center.x)
  const spread = Math.min(Math.PI * 0.85, 0.42 * count)
  return Array.from({ length: count }, (_, index) => {
    const t = count === 1 ? 0.5 : index / (count - 1)
    const angle = base - spread / 2 + spread * t
    return { x: anchor.x + Math.cos(angle) * radius, y: anchor.y + Math.sin(angle) * radius }
  })
}

/** Places the fleet as a graph: one core, five domains, a few objects around each. */
export function layoutGraph(cards: BoardCard[], focus: 'all' | BoardLane): { points: GraphPoint[]; edges: [string, string][] } {
  const points: GraphPoint[] = [{ id: 'core', x: CORE.x, y: CORE.y, r: 28, role: 'core', label: 'CORAX' }]
  const edges: [string, string][] = []
  for (const lane of BOARD_LANES) {
    const anchor = ANCHORS[lane]
    const laneId = `lane:${lane}`
    points.push({ id: laneId, x: anchor.x, y: anchor.y, r: 22, role: 'lane', lane, label: lane })
    edges.push(['core', laneId])
    const mine = cards.filter((card) => card.lane === lane)
    const limit = focus === 'all' ? 5 : focus === lane ? 14 : 0
    const shown = mine.slice(0, limit)
    const spots = fan(anchor, shown.length, focus === lane ? 108 : 72, CORE)
    shown.forEach((card, index) => {
      const spot = spots[index]
      if (!spot) return
      points.push({
        id: `node:${card.id}`,
        x: spot.x,
        y: spot.y,
        r: 7,
        role: 'card',
        lane,
        cardId: card.id,
        label: card.title,
      })
      edges.push([laneId, `node:${card.id}`])
    })
  }
  return { points, edges }
}

const PC_HREF = '/computers'
const SOFTWARE_HREF = '/software'

function joinDetail(parts: Array<string | null | undefined>): string {
  return parts.map((part) => (part || '').trim()).filter(Boolean).join(' · ')
}

function pcStatus(ping: string | null | undefined): Pick<BoardCard, 'tone' | 'status'> {
  if (ping === 'online') return { tone: 'success', status: 'online' }
  if (ping === 'offline') return { tone: 'error', status: 'offline' }
  return { tone: 'neutral', status: 'unknown' }
}

function printerStatus(row: BoardPrinter): Pick<BoardCard, 'tone' | 'status'> {
  const poll = (row.poll_status || '').toLowerCase()
  const toner = row.toner_min_percent
  if (poll === 'offline' || poll === 'error' || poll === 'down') return { tone: 'error', status: 'down' }
  if (typeof toner === 'number' && toner >= 0 && toner < 15) return { tone: 'error', status: 'down' }
  if (typeof toner === 'number' && toner >= 0 && toner < 30) return { tone: 'warning', status: 'warn' }
  if (poll === 'online' || poll === 'ok' || poll === 'up') return { tone: 'success', status: 'up' }
  return { tone: 'neutral', status: 'unknown' }
}

function snmpStatus(raw: string | null | undefined): Pick<BoardCard, 'tone' | 'status'> {
  const value = (raw || '').toLowerCase()
  if (value === 'ok' || value === 'online' || value === 'up') return { tone: 'success', status: 'up' }
  if (value === 'error' || value === 'timeout' || value === 'down' || value === 'unreachable') {
    return { tone: 'error', status: 'down' }
  }
  return { tone: 'neutral', status: 'unknown' }
}

function wikiDocStatus(raw: string | null | undefined): Pick<BoardCard, 'tone' | 'status'> {
  if (raw === 'ready') return { tone: 'success', status: 'indexed' }
  if (raw === 'error') return { tone: 'error', status: 'indexError' }
  return { tone: 'warning', status: 'pending' }
}

export function computerCards(rows: BoardPc[]): BoardCard[] {
  return rows.map((row) => {
    const state = pcStatus(row.ping_status)
    return {
      id: `pc:${row.id}`,
      lane: 'computers',
      title: row.hostname || `#${row.id}`,
      detail: joinDetail([row.os_name, row.model, row.ip_address]),
      ...state,
      href: `${PC_HREF}?computer=${row.id}`,
    }
  })
}

export function softwareCards(rows: BoardSoftware[]): BoardCard[] {
  const seen = new Set<string>()
  const cards: BoardCard[] = []
  for (const row of rows) {
    const name = row.name.trim()
    if (!name || seen.has(name.toLowerCase())) continue
    seen.add(name.toLowerCase())
    cards.push({
      id: `sw:${name.toLowerCase()}`,
      lane: 'software',
      title: name,
      detail: String(Math.max(0, row.count)),
      tone: 'info',
      status: 'catalog',
      href: `${SOFTWARE_HREF}?q=${encodeURIComponent(name)}`,
    })
  }
  return cards
}

export function printerCards(rows: BoardPrinter[]): BoardCard[] {
  return rows.map((row) => {
    const toner =
      typeof row.toner_min_percent === 'number' && row.toner_min_percent >= 0
        ? `${row.toner_min_percent}%`
        : null
    return {
      id: `pr:${row.id}`,
      lane: 'printers',
      title: row.name || `#${row.id}`,
      detail: joinDetail([row.ip_address, toner, row.location]),
      ...printerStatus(row),
      href: '/printers',
    }
  })
}

export function networkCards(rows: BoardDevice[]): BoardCard[] {
  return rows.map((row) => {
    const title = (row.hostname || row.sys_name || row.ip_address || `#${row.id}`).trim()
    return {
      id: `net:${row.id}`,
      lane: 'network',
      title,
      detail: joinDetail([row.role || row.device_type, row.ip_address]),
      ...snmpStatus(row.snmp_status),
      href: '/network',
    }
  })
}

export function knowledgeCards(nodes: BoardWikiNode[], focusId: string, query: string): BoardCard[] {
  const needle = query.trim().toLowerCase()
  const focus = focusId || 'root'
  const source = needle
    ? nodes.filter((node) => node.id !== 'root')
    : nodes.filter((node) => (node.parent || 'root') === focus)
  return source.map((node) => {
    if (node.kind === 'folder' || node.kind === 'root') {
      return {
        id: `wiki:${node.id}`,
        lane: 'knowledge' as const,
        title: node.label || node.path || node.id,
        detail: node.path,
        tone: 'neutral' as const,
        status: 'folder' as const,
        drillId: node.id,
      }
    }
    const state = wikiDocStatus(node.index_status)
    return {
      id: `wiki:${node.id}`,
      lane: 'knowledge' as const,
      title: node.label || node.path || node.id,
      detail: joinDetail([
        node.path,
        node.chunk_count > 0 ? String(node.chunk_count) : null,
      ]),
      ...state,
      href:
        node.document_id && node.document_id > 0
          ? `/knowledge-base/wikirag?doc=${node.document_id}`
          : '/knowledge-base/wikirag',
      documentId: node.document_id && node.document_id > 0 ? node.document_id : undefined,
    }
  })
}

export function filterCards(cards: BoardCard[], query: string): BoardCard[] {
  const needle = query.trim().toLowerCase()
  if (!needle) return cards
  return cards.filter((card) =>
    [card.title, card.detail, card.lane].some((part) => part.toLowerCase().includes(needle)),
  )
}
