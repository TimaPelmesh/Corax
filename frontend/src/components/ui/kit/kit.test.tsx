import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it } from 'vitest'
import { KitPage, KitSegmented, KitStatCard, KitStatChip } from './index'

describe('ui kit', () => {
  it('renders page shell', () => {
    render(
      <KitPage>
        <p>content</p>
      </KitPage>,
    )
    expect(screen.getByText('content')).toBeInTheDocument()
  })

  it('marks active segment', () => {
    render(
      <KitSegmented
        value="b"
        onChange={() => {}}
        options={[
          { id: 'a', label: 'A' },
          { id: 'b', label: 'B' },
        ]}
      />,
    )
    expect(screen.getByRole('button', { name: 'B' })).toHaveAttribute('aria-pressed', 'true')
  })

  it('renders stat card link', () => {
    render(
      <MemoryRouter>
        <KitStatCard label="Online" value={12} to="/computers" />
      </MemoryRouter>,
    )
    expect(screen.getByRole('link')).toHaveAttribute('href', '/computers')
    expect(screen.getByText('12')).toBeInTheDocument()
  })

  it('renders stat chip', () => {
    render(<KitStatChip label="Total" value={3} tone="success" />)
    expect(screen.getByText('Total')).toBeInTheDocument()
    expect(screen.getByText('3')).toBeInTheDocument()
  })
})
