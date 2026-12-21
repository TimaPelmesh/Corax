import { describe, expect, it } from 'vitest'
import { connector, layoutPoster } from './posterLayout'

describe('poster layout', () => {
  it('stacks a folder into one lane and keeps path order', () => {
    const laid = layoutPoster([
      { id: 'd:2', group: 'ops' },
      { id: 'd:1', group: '' },
      { id: 'd:3', group: 'ops' },
    ])
    expect(laid.lanes.map((lane) => lane.label)).toEqual(['', 'ops'])
    const root = laid.blocks.filter((block) => block.lane === '')
    const ops = laid.blocks.filter((block) => block.lane === 'ops')
    expect(root.map((block) => block.id)).toEqual(['d:1'])
    expect(ops.map((block) => block.id)).toEqual(['d:2', 'd:3'])
    expect(ops[1].y).toBeGreaterThan(ops[0].y)
    expect(ops[0].x).toBe(ops[1].x)
    expect(ops[0].x).toBeGreaterThan(root[0].x)
    const again = layoutPoster([
      { id: 'd:2', group: 'ops' },
      { id: 'd:1', group: '' },
      { id: 'd:3', group: 'ops' },
    ])
    expect(again.blocks).toEqual(laid.blocks)
  })

  it('draws an elbow between columns', () => {
    const laid = layoutPoster([
      { id: 'a', group: '' },
      { id: 'b', group: 'ops' },
    ])
    const [a, b] = laid.blocks
    const path = connector(a, b)
    expect(path.startsWith('M ')).toBe(true)
    expect(path).toContain('H ')
    expect(path).toContain('V ')
  })
})
