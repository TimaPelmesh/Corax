import { afterEach, describe, expect, it } from 'vitest'
import type { SearchResult } from '../api'
import {
  clearSearchCache,
  groupCatalogHits,
  hitsFromCatalog,
  readSearchCache,
  routeForSearchResult,
  snippetFromSearch,
  writeSearchCache,
} from './catalogSearch'

function item(partial: Partial<SearchResult> & Pick<SearchResult, 'entity_type' | 'entity_id' | 'title'>): SearchResult {
  return {
    snippet: null,
    score: 1,
    match_kind: 'prefix',
    metadata: {},
    ...partial,
  }
}

afterEach(() => {
  clearSearchCache()
})

describe('routeForSearchResult', () => {
  it('opens computers, tickets and software on the owning PC', () => {
    expect(routeForSearchResult(item({ entity_type: 'computer', entity_id: 9, title: 'pc' }))).toBe(
      '/computers?computer=9',
    )
    expect(routeForSearchResult(item({ entity_type: 'service_request', entity_id: 4, title: 'toner' }))).toBe(
      '/requests/database?edit=4',
    )
    expect(
      routeForSearchResult(
        item({ entity_type: 'software', entity_id: 2, title: 'Chrome', metadata: { computer_id: 9 } }),
      ),
    ).toBe('/computers?computer=9')
  })

  it('falls back to section hubs when there is no deep link', () => {
    expect(routeForSearchResult(item({ entity_type: 'printer', entity_id: 1, title: 'hp' }))).toBe('/printers')
    expect(routeForSearchResult(item({ entity_type: 'network_device', entity_id: 1, title: 'sw' }))).toBe('/network')
    expect(routeForSearchResult(item({ entity_type: 'stock_item', entity_id: 1, title: 'ssd' }))).toBe('/warehouse')
  })
})

describe('hitsFromCatalog', () => {
  it('caps each entity type and strips headline markup', () => {
    const rows = [
      item({ entity_type: 'computer', entity_id: 1, title: 'pc-a', snippet: '<b>192</b>.168.0.1' }),
      item({ entity_type: 'computer', entity_id: 2, title: 'pc-b', snippet: 'office' }),
      item({ entity_type: 'printer', entity_id: 3, title: 'hp', snippet: 'кабинет' }),
    ]
    const hits = hitsFromCatalog(rows, 1)
    expect(hits).toHaveLength(2)
    expect(hits[0]).toMatchObject({ kind: 'computer', id: 1, to: '/computers?computer=1', subtitle: '192.168.0.1' })
    expect(hits[1]?.kind).toBe('printer')
  })
})

describe('groupCatalogHits', () => {
  it('keeps a stable group order for the command palette', () => {
    const grouped = groupCatalogHits(
      hitsFromCatalog([
        item({ entity_type: 'stock_item', entity_id: 1, title: 'ram' }),
        item({ entity_type: 'computer', entity_id: 2, title: 'pc' }),
        item({ entity_type: 'service_request', entity_id: 3, title: 'ticket' }),
      ]),
    )
    expect(grouped.map((g) => g.kind)).toEqual(['computer', 'service_request', 'stock_item'])
  })
})

describe('search cache', () => {
  it('returns the last result without another round-trip', () => {
    const rows = [item({ entity_type: 'computer', entity_id: 1, title: 'pc-lab' })]
    writeSearchCache('  PC-LAB ', rows)
    expect(readSearchCache('pc-lab')).toEqual(rows)
    expect(readSearchCache('other')).toBeNull()
  })
})

describe('snippetFromSearch', () => {
  it('prefers metadata when the snippet repeats the title', () => {
    expect(
      snippetFromSearch(
        item({
          entity_type: 'computer',
          entity_id: 1,
          title: 'pc-lab',
          snippet: 'pc-lab',
          metadata: { ip_address: '10.0.0.8', location: '101' },
        }),
      ),
    ).toBe('10.0.0.8 · 101')
  })
})
