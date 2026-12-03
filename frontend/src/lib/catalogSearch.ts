import type { SearchResult } from '../api'

export const CATALOG_GROUP_ORDER = [
  'computer',
  'printer',
  'service_request',
  'software',
  'network_device',
  'stock_item',
  'monitor',
] as const

export type CatalogEntityType = (typeof CATALOG_GROUP_ORDER)[number]

export type CatalogSearchHit = {
  kind: CatalogEntityType
  id: number
  title: string
  subtitle: string
  to: string
}

const MAX_CACHE = 24
const cache = new Map<string, SearchResult[]>()

function cacheKey(q: string): string {
  return q.trim().toLowerCase()
}

export function readSearchCache(q: string): SearchResult[] | null {
  const key = cacheKey(q)
  const hit = cache.get(key)
  if (!hit) return null
  cache.delete(key)
  cache.set(key, hit)
  return hit
}

export function writeSearchCache(q: string, items: SearchResult[]): void {
  const key = cacheKey(q)
  if (!key) return
  cache.set(key, items)
  while (cache.size > MAX_CACHE) {
    const first = cache.keys().next().value
    if (first == null) break
    cache.delete(first)
  }
}

export function clearSearchCache(): void {
  cache.clear()
}

export function isCatalogEntityType(value: string): value is CatalogEntityType {
  return (CATALOG_GROUP_ORDER as readonly string[]).includes(value)
}

function metaString(meta: Record<string, unknown>, key: string): string {
  const value = meta[key]
  return typeof value === 'string' ? value.trim() : ''
}

export function routeForSearchResult(item: SearchResult): string {
  const meta = item.metadata ?? {}
  switch (item.entity_type) {
    case 'computer':
      return `/computers?computer=${item.entity_id}`
    case 'printer':
      return '/printers'
    case 'service_request':
      return `/requests/database?edit=${item.entity_id}`
    case 'software': {
      const computerId = Number(meta.computer_id)
      return Number.isFinite(computerId) && computerId > 0
        ? `/computers?computer=${computerId}`
        : '/software'
    }
    case 'network_device':
      return '/network'
    case 'stock_item':
      return '/warehouse'
    case 'monitor':
      return '/computers'
    default:
      return '/'
  }
}

export function snippetFromSearch(item: SearchResult): string {
  const raw = (item.snippet || '').replace(/<\/?b>/gi, '').trim()
  if (raw && raw !== item.title) return raw.slice(0, 160)
  const meta = item.metadata ?? {}
  return [
    metaString(meta, 'ip_address'),
    metaString(meta, 'hostname'),
    metaString(meta, 'location'),
    metaString(meta, 'status'),
    metaString(meta, 'serial_number'),
    metaString(meta, 'internal_code'),
  ]
    .filter(Boolean)
    .join(' · ')
}

export function hitsFromCatalog(items: SearchResult[], perType = 6): CatalogSearchHit[] {
  const counts = new Map<string, number>()
  const out: CatalogSearchHit[] = []
  for (const item of items) {
    if (!isCatalogEntityType(item.entity_type)) continue
    const n = counts.get(item.entity_type) ?? 0
    if (n >= perType) continue
    counts.set(item.entity_type, n + 1)
    out.push({
      kind: item.entity_type,
      id: item.entity_id,
      title: item.title,
      subtitle: snippetFromSearch(item),
      to: routeForSearchResult(item),
    })
  }
  return out
}

export function groupCatalogHits(hits: CatalogSearchHit[]): Array<{ kind: CatalogEntityType; items: CatalogSearchHit[] }> {
  const groups = new Map<CatalogEntityType, CatalogSearchHit[]>()
  for (const hit of hits) {
    const list = groups.get(hit.kind) ?? []
    list.push(hit)
    groups.set(hit.kind, list)
  }
  return CATALOG_GROUP_ORDER.filter((kind) => (groups.get(kind) ?? []).length > 0).map((kind) => ({
    kind,
    items: groups.get(kind) ?? [],
  }))
}
