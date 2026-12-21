import { describe, expect, it } from 'vitest'
import { documentGroup, graphDocuments, graphLinks, linkedIds, settleGraph } from './knowledgeGraph'

describe('knowledge graph', () => {
  it('keeps documents and groups them by the top folder', () => {
    expect(documentGroup('contour/network.md')).toBe('contour')
    expect(documentGroup('readme.md')).toBe('')
    const docs = graphDocuments([
      {
        id: 'root',
        kind: 'root',
        label: 'library',
        path: '',
        document_id: null,
        index_status: null,
        chunk_count: 0,
      },
      {
        id: 'd:4',
        kind: 'document',
        label: 'network.md',
        path: 'contour/network.md',
        document_id: 4,
        index_status: 'ready',
        chunk_count: 2,
      },
    ])
    expect(docs).toEqual([
      {
        id: 'd:4',
        documentId: 4,
        label: 'network.md',
        path: 'contour/network.md',
        group: 'contour',
        status: 'ready',
        chunkCount: 2,
        sections: [],
      },
    ])
  })

  it('drops links that do not land on a visible document', () => {
    const docs = graphDocuments([
      {
        id: 'd:1',
        kind: 'document',
        label: 'a.md',
        path: 'a.md',
        document_id: 1,
        index_status: 'ready',
        chunk_count: 1,
      },
    ])
    expect(graphLinks([{ source: 'd:1', target: 'd:9' }, { source: 'd:1', target: 'd:1' }], docs)).toEqual([])
  })

  it('places every note in a stable layout', () => {
    const docs = [
      { id: 'd:1', group: 'ops' },
      { id: 'd:2', group: 'ops' },
      { id: 'd:3', group: 'net' },
    ]
    const links = [{ source: 'd:1', target: 'd:2' }]
    const points = settleGraph(docs, links, 900, 600)
    expect(points.map((point) => point.id)).toEqual(['d:1', 'd:2', 'd:3'])
    expect(points.every((point) => Number.isFinite(point.x) && Number.isFinite(point.y))).toBe(true)
    expect(linkedIds('d:1', links)).toEqual(new Set(['d:1', 'd:2']))
    const again = settleGraph(docs, links, 900, 600)
    expect(again.map((point) => [point.x, point.y])).toEqual(points.map((point) => [point.x, point.y]))
  })
})
