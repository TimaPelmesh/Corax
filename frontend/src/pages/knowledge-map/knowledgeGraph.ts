export type GraphDoc = {
  id: string
  documentId: number
  label: string
  path: string
  group: string
  status: string | null
  chunkCount: number
  sections: string[]
}

export type GraphLink = {
  source: string
  target: string
}

export type GraphPoint = {
  id: string
  x: number
  y: number
  r: number
}

type MapNode = {
  id: string
  kind: string
  label: string
  path: string
  document_id: number | null
  index_status: string | null
  chunk_count: number
  sections?: string[]
}

/** Top folder, so notes from one directory share a color the way Obsidian groups a vault. */
export function documentGroup(path: string): string {
  const clean = path.replace(/\\/g, '/').replace(/^\/+|\/+$/g, '')
  const slash = clean.indexOf('/')
  return slash === -1 ? '' : clean.slice(0, slash)
}

export function graphDocuments(nodes: MapNode[]): GraphDoc[] {
  const docs: GraphDoc[] = []
  for (const node of nodes) {
    if (node.kind !== 'document' || !node.document_id || node.document_id < 1) continue
    docs.push({
      id: node.id,
      documentId: node.document_id,
      label: node.label || node.path || node.id,
      path: node.path,
      group: documentGroup(node.path),
      status: node.index_status,
      chunkCount: node.chunk_count,
      sections: Array.isArray(node.sections)
        ? node.sections.map((item) => String(item).trim()).filter(Boolean).slice(0, 6)
        : [],
    })
  }
  docs.sort((a, b) => a.path.localeCompare(b.path) || a.id.localeCompare(b.id))
  return docs
}

export function graphLinks(links: GraphLink[], docs: GraphDoc[]): GraphLink[] {
  const ids = new Set(docs.map((doc) => doc.id))
  const seen = new Set<string>()
  const kept: GraphLink[] = []
  for (const link of links) {
    if (!ids.has(link.source) || !ids.has(link.target) || link.source === link.target) continue
    const key = `${link.source}->${link.target}`
    if (seen.has(key)) continue
    seen.add(key)
    kept.push(link)
  }
  return kept
}

export function linkedIds(id: string, links: GraphLink[]): Set<string> {
  const next = new Set<string>([id])
  for (const link of links) {
    if (link.source === id) next.add(link.target)
    if (link.target === id) next.add(link.source)
  }
  return next
}

/**
 * Places notes in clusters by folder, then pulls linked notes together.
 * Deterministic: the same library always opens in the same shape.
 */
export function settleGraph(
  docs: Array<Pick<GraphDoc, 'id' | 'group'>>,
  links: GraphLink[],
  width: number,
  height: number,
): GraphPoint[] {
  const ordered = [...docs].sort((a, b) => a.id.localeCompare(b.id))
  if (ordered.length === 0 || width < 1 || height < 1) return []
  const groups = [...new Set(ordered.map((doc) => doc.group))].sort()
  const ring = Math.max(140, Math.sqrt(ordered.length) * 48)
  const pos = new Map<string, { x: number; y: number; vx: number; vy: number }>()
  for (const [gi, group] of groups.entries()) {
    const angle = (gi / groups.length) * Math.PI * 2 - Math.PI / 2
    const spread = groups.length === 1 ? 0 : ring * 0.46
    const cx = width / 2 + Math.cos(angle) * spread
    const cy = height / 2 + Math.sin(angle) * spread
    const members = ordered.filter((doc) => doc.group === group)
    members.forEach((doc, index) => {
      const turn = (index / members.length) * Math.PI * 2
      const rad = members.length === 1 ? 0 : 26 + Math.sqrt(members.length) * 16
      pos.set(doc.id, {
        x: cx + Math.cos(turn) * rad,
        y: cy + Math.sin(turn) * rad,
        vx: 0,
        vy: 0,
      })
    })
  }
  const degree = new Map<string, number>()
  for (const doc of ordered) degree.set(doc.id, 0)
  const pairs = links.filter((link) => pos.has(link.source) && pos.has(link.target))
  for (const link of pairs) {
    degree.set(link.source, (degree.get(link.source) || 0) + 1)
    degree.set(link.target, (degree.get(link.target) || 0) + 1)
  }
  const cx = width / 2
  const cy = height / 2
  for (let step = 0; step < 80; step += 1) {
    const cooling = 1 - step / 80
    for (let i = 0; i < ordered.length; i += 1) {
      const a = pos.get(ordered[i].id)
      if (!a) continue
      for (let j = i + 1; j < ordered.length; j += 1) {
        const b = pos.get(ordered[j].id)
        if (!b) continue
        let dx = a.x - b.x
        let dy = a.y - b.y
        let dist = Math.hypot(dx, dy)
        if (dist < 0.01) {
          dx = (i - j) * 0.2
          dy = 0.2
          dist = Math.hypot(dx, dy)
        }
        const push = (420 * cooling) / (dist * dist)
        const ux = (dx / dist) * push
        const uy = (dy / dist) * push
        a.vx += ux
        a.vy += uy
        b.vx -= ux
        b.vy -= uy
      }
    }
    for (const link of pairs) {
      const a = pos.get(link.source)
      const b = pos.get(link.target)
      if (!a || !b) continue
      const dx = b.x - a.x
      const dy = b.y - a.y
      const dist = Math.hypot(dx, dy) || 0.01
      const pull = (dist - 78) * 0.018 * cooling
      const ux = (dx / dist) * pull
      const uy = (dy / dist) * pull
      a.vx += ux
      a.vy += uy
      b.vx -= ux
      b.vy -= uy
    }
    for (const point of pos.values()) {
      point.vx += (cx - point.x) * 0.012 * cooling
      point.vy += (cy - point.y) * 0.012 * cooling
      point.vx *= 0.72
      point.vy *= 0.72
      point.x += point.vx
      point.y += point.vy
    }
  }
  return ordered.map((doc) => {
    const point = pos.get(doc.id)
    const linksOn = degree.get(doc.id) || 0
    return {
      id: doc.id,
      x: point?.x ?? cx,
      y: point?.y ?? cy,
      r: 5 + Math.min(7, linksOn * 1.15),
    }
  })
}
