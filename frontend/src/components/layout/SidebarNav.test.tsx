import { cleanup, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it } from 'vitest'
import { LocaleProvider, useLocale } from '../../i18n/LocaleContext'
import { buildNavSections } from './navConfig'
import { SidebarSectionList } from './SidebarNav'

afterEach(() => {
  cleanup()
})

function NavHarness({ initialOpen = {} }: { initialOpen?: Record<string, boolean> }) {
  const { t } = useLocale()
  const [openGroups, setOpenGroups] = useState(initialOpen)
  const sections = buildNavSections({ is_superuser: true })
  return (
    <SidebarSectionList
      sections={sections}
      navCounts={null}
      openGroups={openGroups}
      onToggleGroup={(titleKey, currentlyOpen) =>
        setOpenGroups((prev) => ({ ...prev, [titleKey]: !currentlyOpen }))
      }
      onNavigate={() => undefined}
      t={t}
    />
  )
}

function renderNav(path: string, initialOpen?: Record<string, boolean>) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <LocaleProvider>
        <NavHarness initialOpen={initialOpen} />
      </LocaleProvider>
    </MemoryRouter>,
  )
}

const inventoryBtn = () => screen.getByRole('button', { name: /Инвентарь|Inventory/ })
const networkBtn = () => screen.getByRole('button', { name: /Сеть|Network/ })
const ticketsBtn = () => screen.getByRole('button', { name: /Заявки|Tickets/ })
const knowledgeBtn = () => screen.getByRole('button', { name: /База знаний|Knowledge base/ })
const settingsBtn = () => screen.getByRole('button', { name: /Настройки|Settings/ })

describe('SidebarSectionList hierarchy', () => {
  it('shows group headers instead of twenty equal links on the dashboard', () => {
    renderNav('/')
    expect(screen.getByRole('link', { name: /Дашборд|Dashboard/ })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: /Центр рисков|Risk center/ })).toBeInTheDocument()
    expect(inventoryBtn()).toHaveAttribute('aria-expanded', 'false')
    expect(networkBtn()).toHaveAttribute('aria-expanded', 'false')
    expect(ticketsBtn()).toHaveAttribute('aria-expanded', 'false')
    expect(knowledgeBtn()).toHaveAttribute('aria-expanded', 'false')
    expect(screen.queryByRole('link', { name: /Компьютеры|Computers/ })).toBeNull()
    expect(screen.queryByRole('link', { name: /Карта сети|Network map/ })).toBeNull()
    expect(screen.queryByRole('link', { name: /Список заявок|Ticket list/ })).toBeNull()
  })

  it('auto-opens the current group and marks it current', () => {
    renderNav('/computers')
    expect(inventoryBtn()).toHaveAttribute('aria-expanded', 'true')
    expect(inventoryBtn()).toHaveAttribute('data-nav-current', 'true')
    expect(screen.getByRole('link', { name: /Компьютеры|Computers/ })).toHaveClass('sidebar-link-active')
    expect(screen.queryByRole('link', { name: /Карта сети|Network map/ })).toBeNull()
  })

  it('opens the network group on the map without highlighting other groups', () => {
    renderNav('/network-map')
    expect(networkBtn()).toHaveAttribute('aria-expanded', 'true')
    expect(inventoryBtn()).toHaveAttribute('aria-expanded', 'false')
    expect(screen.getByRole('link', { name: /Карта сети|Network map/ })).toHaveClass('sidebar-link-active')
  })

  it('lets the user expand a collapsed group without breadcrumbs', async () => {
    const user = userEvent.setup()
    renderNav('/')
    expect(screen.queryByRole('link', { name: /Компьютеры|Computers/ })).toBeNull()
    await user.click(inventoryBtn())
    expect(screen.getByRole('link', { name: /Компьютеры|Computers/ })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: /Серверы|Servers/ })).toBeInTheDocument()
  })

  it('marks settings current on a settings page even while the flyout is closed', () => {
    renderNav('/settings/llm')
    expect(settingsBtn()).toHaveAttribute('data-nav-current', 'true')
    expect(settingsBtn()).toHaveAttribute('aria-expanded', 'false')
  })

  it('opens knowledge on the building map', () => {
    renderNav('/knowledge-base/sitemap')
    expect(knowledgeBtn()).toHaveAttribute('aria-expanded', 'true')
    expect(knowledgeBtn()).toHaveAttribute('data-nav-current', 'true')
    expect(screen.getByRole('link', { name: /Карта здания|Building map/ })).toHaveClass('sidebar-link-active')
  })
})
