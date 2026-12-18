import { describe, expect, it } from 'vitest'
import {
  computerCards,
  filterCards,
  knowledgeCards,
  layoutGraph,
  printerCards,
  softwareCards,
  type BoardCard,
  type BoardWikiNode,
} from './boardModel'

const wiki: BoardWikiNode[] = [
  {
    id: 'root',
    parent: null,
    kind: 'root',
    label: 'library',
    path: '',
    document_id: null,
    index_status: null,
    chunk_count: 0,
    docs: 2,
  },
  {
    id: 'f:ops',
    parent: 'root',
    kind: 'folder',
    label: 'ops',
    path: 'ops',
    document_id: null,
    index_status: null,
    chunk_count: 0,
    docs: 1,
  },
  {
    id: 'd:4',
    parent: 'f:ops',
    kind: 'document',
    label: 'vpn.md',
    path: 'ops/vpn.md',
    document_id: 4,
    index_status: 'ready',
    chunk_count: 3,
    docs: 0,
  },
]

describe('knowledge map board', () => {
  it('keeps serial and mac off the computer card and deep-links the host', () => {
    const [card] = computerCards([
      {
        id: 9,
        hostname: 'pc-09',
        os_name: 'Windows 11',
        model: 'OptiPlex',
        ip_address: '10.0.0.9',
        ping_status: 'online',
      },
    ])
    expect(card).toMatchObject({
      id: 'pc:9',
      status: 'online',
      tone: 'success',
      href: '/computers?computer=9',
      detail: 'Windows 11 · OptiPlex · 10.0.0.9',
    })
    expect(JSON.stringify(card)).not.toMatch(/serial|mac/i)
  })

  it('marks empty toner and offline printers as down, and low toner as attention', () => {
    const cards = printerCards([
      { id: 1, name: 'hp', ip_address: '10.1.1.2', poll_status: 'online', toner_min_percent: 12 },
      { id: 2, name: 'xerox', poll_status: 'offline', toner_min_percent: 80 },
      { id: 3, name: 'kyocera', poll_status: 'online', toner_min_percent: 22 },
    ])
    expect(cards.map((card) => card.status)).toEqual(['down', 'down', 'warn'])
  })

  it('dedupes software titles and links the catalog search', () => {
    const cards = softwareCards([
      { name: '7-Zip', count: 12 },
      { name: '7-zip', count: 1 },
      { name: '  ', count: 4 },
    ])
    expect(cards).toHaveLength(1)
    expect(cards[0]?.href).toBe('/software?q=7-Zip')
    expect(cards[0]?.detail).toBe('12')
  })

  it('shows the open folder until a search looks through the whole library', () => {
    expect(knowledgeCards(wiki, 'root', '').map((card) => card.title)).toEqual(['ops'])
    expect(knowledgeCards(wiki, 'f:ops', '').map((card) => card.documentId)).toEqual([4])
    const found = filterCards(knowledgeCards(wiki, 'root', 'vpn'), 'vpn')
    expect(found.map((card) => card.title)).toEqual(['vpn.md'])
  })

  it('draws domains around one core instead of a flat list', () => {
    const cards: BoardCard[] = [
      { id: 'pc:1', lane: 'computers', title: 'pc-1', detail: '', tone: 'success', status: 'online' },
      { id: 'sw:zip', lane: 'software', title: '7-Zip', detail: '3', tone: 'info', status: 'catalog' },
    ]
    const graph = layoutGraph(cards, 'all')
    expect(graph.points.find((point) => point.role === 'core')?.label).toBe('CORAX')
    expect(graph.points.filter((point) => point.role === 'lane')).toHaveLength(5)
    expect(graph.edges.some(([from, to]) => from === 'core' && to === 'lane:computers')).toBe(true)
    expect(graph.points.some((point) => point.cardId === 'pc:1')).toBe(true)
  })
})
