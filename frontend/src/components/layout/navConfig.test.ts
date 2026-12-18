import { describe, expect, it } from 'vitest'
import { buildNavSections, isNavGroupOpen, navItemMatchesPath, prefsNavItems, sectionMatchesPath } from './navConfig'

function settingsPaths(user: { is_superuser?: boolean; role?: string } | null) {
  return (buildNavSections(user).find((s) => s.titleKey === 'nav.settings')?.items ?? []).map((i) => i.to)
}

const SECTION_KEYS = [
  'nav.overview',
  'nav.inventory',
  'nav.networkHub',
  'nav.requests',
  'nav.knowledge',
  'nav.settings',
] as const

describe('buildNavSections', () => {
  it('pins overview, groups the rest, and keeps Settings last as a flyout', () => {
    const sections = buildNavSections({ is_superuser: true, role: 'admin' })
    const keys = sections.map((s) => s.titleKey)
    expect(keys).toEqual([...SECTION_KEYS])
    const overview = sections.find((s) => s.titleKey === 'nav.overview')
    const inventory = sections.find((s) => s.titleKey === 'nav.inventory')
    const network = sections.find((s) => s.titleKey === 'nav.networkHub')
    const settings = sections[sections.length - 1]
    expect(overview?.hideTitle).toBe(true)
    expect(overview?.collapsible).toBe(false)
    expect(inventory?.hideTitle).toBeFalsy()
    expect(inventory?.collapsible).toBe(false)
    expect(network?.collapsible).toBe(false)
    expect(settings?.titleKey).toBe('nav.settings')
    expect(settings?.flyout).toBe(true)
    expect(settings?.items[0]?.to).toBe('/settings/llm')
    expect(settings?.items.at(-1)?.to).toBe('/settings/https')
  })

  it('keeps dashboard and risks as pinned overview links', () => {
    const sections = buildNavSections({ is_superuser: true })
    const overview = (sections.find((s) => s.titleKey === 'nav.overview')?.items ?? []).map((i) => i.to)
    expect(overview).toEqual(['/', '/events', '/risks'])
  })

  it('groups fleet pages under inventory, not as equal top-level items', () => {
    const sections = buildNavSections({ is_superuser: true })
    const inventory = (sections.find((s) => s.titleKey === 'nav.inventory')?.items ?? []).map((i) => i.to)
    expect(inventory).toEqual([
      '/computers',
      '/software',
      '/printers',
      '/warehouse',
      '/server-audit',
    ])
  })

  it('groups the network map and SNMP page under a network hub', () => {
    const sections = buildNavSections({ is_superuser: true })
    const network = sections.find((s) => s.titleKey === 'nav.networkHub')
    expect((network?.items ?? []).map((i) => i.to)).toEqual(['/network-map', '/network'])
    expect(network?.collapsible).toBe(false)
  })

  it('puts Wiki, notes, the floor map and Zabbix under knowledge as an open labeled list', () => {
    const sections = buildNavSections({ is_superuser: true })
    const kb = sections.find((s) => s.titleKey === 'nav.knowledge')
    const tickets = sections.find((s) => s.titleKey === 'nav.requests')
    const paths = (kb?.items ?? []).map((i) => i.to)
    expect(kb?.collapsible).toBe(false)
    expect(tickets?.collapsible).toBe(false)
    expect(paths).toEqual([
      '/knowledge-base/wikirag',
      '/knowledge-base/map',
      '/knowledge-base/guide',
      '/knowledge-base/notes',
      '/knowledge-base/sitemap',
      '/knowledge-base/zabbix',
    ])
  })

  it('puts tickets as list, templates, and stats — create is a button, not a tab', () => {
    const sections = buildNavSections({ is_superuser: true })
    const tickets = sections.find((s) => s.titleKey === 'nav.requests')
    expect((tickets?.items ?? []).map((i) => i.to)).toEqual([
      '/requests/database',
      '/requests/templates',
      '/requests/stats',
    ])
  })

  it('limits llm-operator to a single server-audit entry', () => {
    const sections = buildNavSections({ role: 'llm-operator', is_superuser: false })
    expect(sections).toHaveLength(1)
    expect(sections[0]?.titleKey).toBe('nav.serverAudit')
    expect(sections[0]?.hideTitle).toBe(true)
    expect((sections[0]?.items ?? []).map((i) => i.to)).toEqual(['/server-audit'])
  })

  it('does not treat a superuser with llm-operator role as the narrow shell', () => {
    const keys = buildNavSections({ role: 'llm-operator', is_superuser: true }).map((s) => s.titleKey)
    expect(keys).toEqual([...SECTION_KEYS])
  })

  it('gives editors tags and categories but not admin-only settings', () => {
    const paths = settingsPaths({ role: 'editor', is_superuser: false })
    expect(paths).toEqual(['/settings/llm', '/settings/tags', '/settings/categories'])
  })

  it('gives observers only the LLM settings entry', () => {
    expect(settingsPaths({ role: 'observer' })).toEqual(['/settings/llm'])
  })

  it('gives superusers the full settings list ending in HTTPS', () => {
    const paths = settingsPaths({ is_superuser: true })
    expect(paths[0]).toBe('/settings/llm')
    expect(paths).toContain('/users')
    expect(paths).toContain('/settings/agent-tokens')
    expect(paths).toContain('/settings/wol')
    expect(paths.at(-1)).toBe('/settings/https')
  })
})

describe('navItemMatchesPath', () => {
  it('respects end on the dashboard and ticket list', () => {
    expect(navItemMatchesPath({ to: '/', end: true }, '/')).toBe(true)
    expect(navItemMatchesPath({ to: '/', end: true }, '/computers')).toBe(false)
    expect(navItemMatchesPath({ to: '/requests/database', end: true }, '/requests/database')).toBe(true)
    expect(navItemMatchesPath({ to: '/requests/database', end: true }, '/requests/database/1')).toBe(false)
  })
})

describe('sectionMatchesPath', () => {
  const sections = buildNavSections({ is_superuser: true })
  const byKey = Object.fromEntries(sections.map((s) => [s.titleKey, s]))

  it('matches a leaf and nested ticket paths to the tickets group', () => {
    expect(sectionMatchesPath(byKey['nav.requests']!, '/requests/database')).toBe(true)
    expect(sectionMatchesPath(byKey['nav.requests']!, '/requests')).toBe(true)
    expect(sectionMatchesPath(byKey['nav.requests']!, '/computers')).toBe(false)
  })

  it('does not treat /network-map as the SNMP page group only', () => {
    expect(sectionMatchesPath(byKey['nav.networkHub']!, '/network-map')).toBe(true)
    expect(sectionMatchesPath(byKey['nav.networkHub']!, '/network')).toBe(true)
    expect(sectionMatchesPath(byKey['nav.inventory']!, '/network-map')).toBe(false)
  })

  it('matches settings hub and users to the settings flyout', () => {
    expect(sectionMatchesPath(byKey['nav.settings']!, '/settings')).toBe(true)
    expect(sectionMatchesPath(byKey['nav.settings']!, '/settings/llm')).toBe(true)
    expect(sectionMatchesPath(byKey['nav.settings']!, '/users')).toBe(true)
    expect(sectionMatchesPath(byKey['nav.settings']!, '/computers')).toBe(false)
  })
})

describe('isNavGroupOpen', () => {
  const sections = buildNavSections({ is_superuser: true })
  const inventory = sections.find((s) => s.titleKey === 'nav.inventory')!
  const settings = sections.find((s) => s.titleKey === 'nav.settings')!

  it('keeps labeled categories always open', () => {
    expect(isNavGroupOpen(inventory, '/computers', {})).toBe(true)
    expect(isNavGroupOpen(inventory, '/requests/database', {})).toBe(true)
  })

  it('opens settings only when the flyout is toggled', () => {
    expect(isNavGroupOpen(settings, '/settings/llm', {})).toBe(false)
    expect(isNavGroupOpen(settings, '/settings/llm', { 'nav.settings': true })).toBe(true)
  })
})

describe('prefsNavItems', () => {
  it('still lists every moved tab so hidden-nav prefs keep working', () => {
    const paths = prefsNavItems({ role: 'observer' }).map((i) => i.path)
    expect(paths).toContain('/knowledge-base/guide')
    expect(paths).toContain('/knowledge-base/zabbix')
    expect(paths).toContain('/knowledge-base/sitemap')
    expect(paths).toContain('/knowledge-base/notes')
    expect(paths).toContain('/knowledge-base/wikirag')
    expect(paths).toContain('/knowledge-base/map')
    expect(paths).not.toContain('/users')
  })

  it('limits llm-operator prefs to server-audit', () => {
    expect(prefsNavItems({ role: 'llm-operator' }).map((i) => i.path)).toEqual(['/server-audit'])
  })

  it('adds tags and categories for editors', () => {
    const paths = prefsNavItems({ role: 'editor' }).map((i) => i.path)
    expect(paths).toContain('/settings/tags')
    expect(paths).toContain('/settings/categories')
    expect(paths).not.toContain('/users')
    expect(paths).not.toContain('/settings/https')
  })

  it('adds admin prefs for superusers', () => {
    const paths = prefsNavItems({ is_superuser: true }).map((i) => i.path)
    expect(paths).toContain('/users')
    expect(paths).toContain('/settings/ldap')
    expect(paths).toContain('/settings/agent-bundle')
    expect(paths).toContain('/settings/https')
  })
})
