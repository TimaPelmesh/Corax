import { cleanup, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { LocaleProvider } from '../../i18n/LocaleContext'
import { AppDrawer } from './AppDrawer'

afterEach(() => {
  cleanup()
})

describe('AppDrawer', () => {
  it('exposes dialog semantics when open', () => {
    render(
      <LocaleProvider>
        <AppDrawer open title="Sources" onClose={() => undefined}>
          <p>Drawer body</p>
        </AppDrawer>
      </LocaleProvider>,
    )
    expect(screen.getByRole('dialog', { name: 'Sources' })).toHaveAttribute('aria-modal', 'true')
    expect(screen.getByText('Drawer body')).toBeInTheDocument()
  })

  it('closes on Escape', async () => {
    const user = userEvent.setup()
    const onClose = vi.fn()
    render(
      <LocaleProvider>
        <AppDrawer open title="Panel" onClose={onClose}>
          <p>Body</p>
        </AppDrawer>
      </LocaleProvider>,
    )
    await user.keyboard('{Escape}')
    expect(onClose).toHaveBeenCalledTimes(1)
  })

  it('traps focus with Tab', async () => {
    const user = userEvent.setup()
    render(
      <LocaleProvider>
        <AppDrawer open title="Trap" onClose={() => undefined}>
          <button type="button">First</button>
          <button type="button">Second</button>
        </AppDrawer>
      </LocaleProvider>,
    )
    const close = screen.getByRole('button', { name: /close|закрыть/i })
    await waitFor(() => expect(close).toHaveFocus())
    await user.tab()
    expect(screen.getByRole('button', { name: 'First' })).toHaveFocus()
    await user.tab()
    expect(screen.getByRole('button', { name: 'Second' })).toHaveFocus()
    await user.tab()
    expect(close).toHaveFocus()
  })
})
