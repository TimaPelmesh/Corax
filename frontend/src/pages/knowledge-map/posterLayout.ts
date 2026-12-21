export const CARD_W = 188
export const CARD_H = 70

export type PosterBlock = {
  id: string
  lane: string
  x: number
  y: number
  w: number
  h: number
}

export type PosterLane = {
  id: string
  label: string
  x: number
  y: number
  w: number
  h: number
}

const PAD_X = 16
const PAD_TOP = 36
const GAP_Y = 12
const LANE_GAP = 28

/** One column per folder. Cards stack in path order so the poster stays a flowchart. */
export function layoutPoster(
  docs: Array<{ id: string; group: string }>,
  order?: string[],
): {
  lanes: PosterLane[]
  blocks: PosterBlock[]
  width: number
  height: number
} {
  const groups = [...new Set(docs.map((doc) => doc.group))]
  if (order && order.length) {
    const rank = new Map(order.map((name, index) => [name, index]))
    groups.sort((a, b) => (rank.get(a) ?? 99) - (rank.get(b) ?? 99) || a.localeCompare(b))
  } else {
    groups.sort((a, b) => {
      if (a === b) return 0
      if (a === '') return -1
      if (b === '') return 1
      return a.localeCompare(b)
    })
  }
  const lanes: PosterLane[] = []
  const blocks: PosterBlock[] = []
  let x = 28
  let height = 160
  for (const group of groups) {
    const members = docs.filter((doc) => doc.group === group)
    const w = CARD_W + PAD_X * 2
    const h = PAD_TOP + members.length * CARD_H + Math.max(0, members.length - 1) * GAP_Y + 16
    lanes.push({ id: `lane:${group || 'root'}`, label: group, x, y: 24, w, h })
    members.forEach((doc, index) => {
      blocks.push({
        id: doc.id,
        lane: group,
        x: x + PAD_X,
        y: 24 + PAD_TOP + index * (CARD_H + GAP_Y),
        w: CARD_W,
        h: CARD_H,
      })
    })
    height = Math.max(height, 24 + h + 24)
    x += w + LANE_GAP
  }
  return { lanes, blocks, width: Math.max(640, x + 8), height }
}

/** Orthogonal link, so a relation reads as a flowchart arrow rather than a web. */
export function connector(source: PosterBlock, target: PosterBlock): string {
  const x1 = source.x + source.w
  const y1 = source.y + source.h / 2
  const x2 = target.x
  const y2 = target.y + target.h / 2
  if (Math.abs(source.x - target.x) < 4) {
    const rail = source.x + source.w + 12
    return `M ${x1} ${y1} H ${rail} V ${y2} H ${target.x + target.w}`
  }
  if (x2 >= x1 + 20) {
    const mid = Math.round((x1 + x2) / 2)
    return `M ${x1} ${y1} H ${mid} V ${y2} H ${x2}`
  }
  const rail = Math.max(source.x + source.w, target.x + target.w) + 18
  const top = Math.min(source.y, target.y) - 16
  return `M ${x1} ${y1} H ${rail} V ${top} H ${x2 - 14} V ${y2} H ${x2}`
}

export function fitBoxes(
  boxes: Array<{ x: number; y: number; w: number; h: number }>,
  width: number,
  height: number,
): { x: number; y: number; k: number } {
  if (boxes.length === 0 || width < 1 || height < 1) return { x: 24, y: 24, k: 1 }
  const minX = Math.min(...boxes.map((box) => box.x))
  const maxX = Math.max(...boxes.map((box) => box.x + box.w))
  const minY = Math.min(...boxes.map((box) => box.y))
  const maxY = Math.max(...boxes.map((box) => box.y + box.h))
  const spanX = Math.max(48, maxX - minX)
  const spanY = Math.max(48, maxY - minY)
  const k = Math.min(1.6, Math.max(0.28, Math.min((width - 48) / spanX, (height - 48) / spanY)))
  return {
    k,
    x: width / 2 - ((minX + maxX) / 2) * k,
    y: height / 2 - ((minY + maxY) / 2) * k,
  }
}
