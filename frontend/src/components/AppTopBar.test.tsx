import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { LocaleProvider } from '../i18n/LocaleContext'
import { clearSearchCache } from '../lib/catalogSearch'

const apiMock = vi.hoisted(() => ({
  searchCatalog: vi.fn(),
  serviceRequests: vi.fn(),
}))

const toastApi = vi.hoisted(() => ({
  show: vi.fn(),
  info: vi.fn(),
  ok: vi.fn(),
  warn: vi.fn(),
  error: vi.fn(),
  busy: vi.fn(),
  dismiss: vi.fn(),
}))

const authValue = vi.hoisted(() => ({
  user: {
    id: 1,
    username: 'admin',
    full_name: 'Admin',
    is_superuser: true,
    is_active: true,
    role: 'editor',
    is_ldap: false,
  },
  loading: false,
  refresh: vi.fn(),
  logout: vi.fn(),
  setUser: vi.fn(),
}))

vi.mock('../api', () => ({
  api: apiMock,
}))

vi.mock('../AuthContext', () => ({
  useAuth: () => authValue,
}))

vi.mock('../ThemeContext', () => ({
  useTheme: () => ({
    theme: 'light',
    setTheme: vi.fn(),
    toggleTheme: vi.fn(),
  }),
  ThemeProvider: ({ children }: { children: React.ReactNode }) => children,
}))

vi.mock('../ToastContext', () => ({
  useToast: () => toastApi,
  ToastProvider: ({ children }: { children: React.ReactNode }) => children,
}))

import { AppTopBar } from './AppTopBar'

describe('AppTopBar search', () => {
  beforeEach(() => {
    clearSearchCache()
    apiMock.searchCatalog.mockResolvedValue({
      query: '192.168',
      items: [
        {
          entity_type: 'computer',
          entity_id: 11,
          title: 'pc-lab-01',
          snippet: '192.168.1.50',
          score: 50,
          match_kind: 'prefix',
          metadata: { ip_address: '192.168.1.50', hostname: 'pc-lab-01' },
        },
      ],
    })
    apiMock.serviceRequests.mockResolvedValue({ items: [], total: 0 })
  })

  afterEach(() => {
    cleanup()
    vi.clearAllMocks()
    clearSearchCache()
  })

  it('shows host/IP hits from the catalog search in a z-50 dropdown', async () => {
    const view = render(
      <MemoryRouter>
        <LocaleProvider>
          <AppTopBar />
        </LocaleProvider>
      </MemoryRouter>,
    )

    const input = screen.getByLabelText(/Глобальный поиск|Global search/i)
    fireEvent.change(input, { target: { value: '192.168' } })
    fireEvent.focus(input)

    await waitFor(
      () => {
        expect(screen.getByText('pc-lab-01')).toBeInTheDocument()
      },
      { timeout: 3000 },
    )

    expect(apiMock.searchCatalog).toHaveBeenCalledTimes(1)
    expect(apiMock.searchCatalog.mock.calls[0]?.[0]).toBe('192.168')
    const hit = screen.getByText('pc-lab-01')
    const panel = hit.closest('.absolute')
    expect(panel?.className ?? '').toMatch(/\bz-50\b/)
    expect(screen.getByText(/192\.168\.1\.50/)).toBeInTheDocument()

    view.unmount()
  })

  it('lists pages when the search field is focused', () => {
    const view = render(
      <MemoryRouter>
        <LocaleProvider>
          <AppTopBar />
        </LocaleProvider>
      </MemoryRouter>,
    )

    fireEvent.focus(screen.getByLabelText(/Глобальный поиск|Global search/i))
    expect(screen.getByRole('option', { name: /Дашборд|Dashboard/ })).toBeInTheDocument()

    view.unmount()
  })

  it('opens search from Ctrl+K and slash', () => {
    const view = render(
      <MemoryRouter>
        <LocaleProvider>
          <AppTopBar />
        </LocaleProvider>
      </MemoryRouter>,
    )

    const input = screen.getByLabelText(/Глобальный поиск|Global search/i)
    fireEvent.keyDown(window, { key: 'k', ctrlKey: true })
    expect(document.activeElement).toBe(input)

    input.blur()
    fireEvent.keyDown(window, { key: '/' })
    expect(document.activeElement).toBe(input)

    view.unmount()
  })

  it('profile menu shows notifications and settings, not a theme switch', () => {
    apiMock.serviceRequests.mockResolvedValue({ items: [], total: 0 })
    const view = render(
      <MemoryRouter>
        <LocaleProvider>
          <AppTopBar />
        </LocaleProvider>
      </MemoryRouter>,
    )

    fireEvent.click(screen.getByRole('button', { name: /Профиль|Profile/i }))

    expect(screen.getByRole('button', { name: /Уведомления|Notifications/i })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /Настройки|Settings/i })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Светлая' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Тёмная' })).not.toBeInTheDocument()

    view.unmount()
  })
})
