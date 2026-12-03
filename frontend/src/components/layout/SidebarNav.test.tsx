import { cleanup, render, screen } from '@testing-library/react'
import { useState } from 'react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it } from 'vitest'
import { LocaleProvider, useLocale } from '../../i18n/LocaleContext'
import { buildNavSections } from './navConfig'
import { SidebarSectionList } from './SidebarNav'

afterEach(() => {
  cleanup()
})

function NavHarness() {
  const { t } = useLocale()
  const [openGroups, setOpenGroups] = useState<Record<string, boolean>>({})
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

function renderNav(path: string) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <LocaleProvider>
        <NavHarness />
      </LocaleProvider>
    </MemoryRouter>,
  )
}

describe('SidebarSectionList hierarchy', () => {
  it('shows labeled categories with all links visible, not expanding groups', () => {
    renderNav('/')
    expect(screen.getByRole('link', { name: /Дашборд|Dashboard/ })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: /Центр рисков|Risk center/ })).toBeInTheDocument()
    expect(document.querySelector('[data-nav-section="nav.inventory"]')).toHaveTextContent(/Инвентарь|Inventory/)
    expect(document.querySelector('[data-nav-section="nav.networkHub"]')).toHaveTextContent(/Сеть|Network/)
    expect(document.querySelector('[data-nav-section="nav.requests"]')).toHaveTextContent(/Заявки|Tickets/)
    expect(document.querySelector('[data-nav-section="nav.knowledge"]')).toHaveTextContent(/База знаний|Knowledge base/)
    expect(screen.queryByRole('button', { name: /Инвентарь|Inventory/ })).toBeNull()
    expect(screen.getByRole('link', { name: /Компьютеры|Computers/ })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: /Карта сети|Network map/ })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: /Список заявок|Ticket list/ })).toBeInTheDocument()
  })

  it('marks the active leaf without hiding other sections', () => {
    renderNav('/computers')
    expect(screen.getByRole('link', { name: /Компьютеры|Computers/ })).toHaveClass('sidebar-link-active')
    expect(screen.getByRole('link', { name: /Карта сети|Network map/ })).toBeInTheDocument()
  })

  it('marks settings current on a settings page even while the flyout is closed', () => {
    renderNav('/settings/llm')
    const settings = screen.getByRole('button', { name: /Настройки|Settings/ })
    expect(settings).toHaveAttribute('data-nav-current', 'true')
    expect(settings).toHaveAttribute('aria-expanded', 'false')
  })

  it('keeps the building map as a regular knowledge link', () => {
    renderNav('/knowledge-base/sitemap')
    expect(screen.getByRole('link', { name: /Карта здания|Building map/ })).toHaveClass('sidebar-link-active')
    expect(screen.getByRole('link', { name: /Компьютеры|Computers/ })).toBeInTheDocument()
  })
})
