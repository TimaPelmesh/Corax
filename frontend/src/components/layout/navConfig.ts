import type { PrefsNavItem } from '../UserPrefsPanel'
import {
  IconActivity,
  IconAssistant,
  IconBook,
  IconChart,
  IconCheckBadge,
  IconDashboard,
  IconDisk,
  IconDownload,
  IconFolder,
  IconGraph,
  IconInfo,
  IconKey,
  IconList,
  IconLock,
  IconDetails,
  IconNetworkMap,
  IconPcs,
  IconPencil,
  IconPower,
  IconPrinter,
  IconRoom,
  IconSend,
  IconServer,
  IconSettings,
  IconSignal,
  IconSoftware,
  IconTag,
  IconTicket,
  IconTree,
  IconUser,
  IconUsers,
  IconWarehouse,
  IconZabbix,
} from '../icons'
import type { NavItemDef, NavSectionDef } from './navTypes'

/** Leaf active state for NavLink (`end` is respected). */
export function navItemMatchesPath(item: Pick<NavItemDef, 'to' | 'end'>, pathname: string): boolean {
  if (item.to === '/') return pathname === '/'
  if (item.end) return pathname === item.to
  return pathname === item.to || pathname.startsWith(`${item.to}/`)
}

function pathMatchesPrefix(pathname: string, prefix: string): boolean {
  if (prefix === '/') return pathname === '/'
  return pathname === prefix || pathname.startsWith(`${prefix}/`)
}

/** Group membership: prefixes plus item paths, ignoring NavLink `end`. */
export function sectionMatchesPath(
  section: Pick<NavSectionDef, 'items' | 'pathPrefixes'>,
  pathname: string,
): boolean {
  if (section.pathPrefixes?.some((prefix) => pathMatchesPrefix(pathname, prefix))) return true
  return section.items.some((item) => pathMatchesPrefix(pathname, item.to))
}

export function isNavGroupOpen(
  section: NavSectionDef,
  pathname: string,
  openGroups: Record<string, boolean>,
): boolean {
  if (section.flyout) return openGroups[section.titleKey] === true
  if (section.collapsible === false) return true
  const userSet = openGroups[section.titleKey]
  if (userSet != null) return userSet
  if (sectionMatchesPath(section, pathname)) return true
  return !section.defaultCollapsed
}

export function prefsNavItems(user: { is_superuser?: boolean; role?: string } | null): PrefsNavItem[] {
  if (user && !user.is_superuser && user.role === 'llm-operator') {
    return [{ path: '/server-audit', labelKey: 'nav.serverAudit' }]
  }
  const items: PrefsNavItem[] = [
    { path: '/', labelKey: 'nav.dashboard' },
    { path: '/events', labelKey: 'nav.events' },
    { path: '/risks', labelKey: 'nav.risks' },
    { path: '/computers', labelKey: 'nav.computers' },
    { path: '/network-map', labelKey: 'nav.networkMap' },
    { path: '/network', labelKey: 'nav.network' },
    { path: '/server-audit', labelKey: 'nav.serverAudit' },
    { path: '/software', labelKey: 'nav.software' },
    { path: '/printers', labelKey: 'nav.printers' },
    { path: '/warehouse', labelKey: 'nav.warehouse' },
    { path: '/requests', labelKey: 'nav.requestNew' },
    { path: '/requests/database', labelKey: 'nav.requestList' },
    { path: '/requests/templates', labelKey: 'nav.requestTemplates' },
    { path: '/requests/stats', labelKey: 'nav.requestStats' },
    { path: '/knowledge-base/sitemap', labelKey: 'nav.sitemap' },
    { path: '/knowledge-base/guide', labelKey: 'nav.guide' },
    { path: '/knowledge-base/wikirag', labelKey: 'nav.wikirag' },
    { path: '/knowledge-base/map', labelKey: 'nav.knowledgeMap' },
    { path: '/knowledge-base/notes', labelKey: 'nav.notes' },
    { path: '/knowledge-base/zabbix', labelKey: 'nav.zabbixData' },
    { path: '/settings/llm', labelKey: 'nav.llm' },
  ]
  if (user?.is_superuser || user?.role === 'editor') {
    items.push(
      { path: '/settings/tags', labelKey: 'nav.tags' },
      { path: '/settings/categories', labelKey: 'nav.categories' },
    )
  }
  if (user?.is_superuser) {
    items.push(
      { path: '/users', labelKey: 'nav.users' },
      { path: '/settings/ldap', labelKey: 'nav.ldap' },
      { path: '/settings/bitrix24', labelKey: 'nav.bitrix24' },
      { path: '/settings/zabbix', labelKey: 'nav.zabbix' },
      { path: '/settings/database', labelKey: 'nav.database' },
      { path: '/settings/glpi', labelKey: 'nav.glpi' },
      { path: '/settings/agent-tokens', labelKey: 'nav.agentTokens' },
      { path: '/settings/agent-bundle', labelKey: 'nav.agentBundle' },
      { path: '/settings/wol', labelKey: 'nav.wol' },
      { path: '/settings/https', labelKey: 'nav.https' },
    )
  }
  return items
}

export function buildNavSections(user: { is_superuser?: boolean; role?: string } | null): NavSectionDef[] {
  if (user && !user.is_superuser && user.role === 'llm-operator') {
    return [
      {
        titleKey: 'nav.serverAudit',
        icon: IconServer,
        collapsible: false,
        hideTitle: true,
        items: [
          {
            to: '/server-audit',
            end: true,
            icon: IconServer,
            labelKey: 'nav.serverAudit',
            keywords: ['аудит', 'сервер', 'ssh', 'журнал', 'llama', 'gpu'],
          },
        ],
      },
    ]
  }
  const sections: NavSectionDef[] = [
    {
      titleKey: 'nav.overview',
      icon: IconDashboard,
      collapsible: false,
      hideTitle: true,
      items: [
        { to: '/', end: true, icon: IconDashboard, labelKey: 'nav.dashboard', keywords: ['home', 'главная'] },
        {
          to: '/events',
          icon: IconActivity,
          labelKey: 'nav.events',
          keywords: ['events', 'события', 'журнал', 'логи', 'log'],
        },
        {
          to: '/risks',
          icon: IconLock,
          labelKey: 'nav.risks',
          keywords: ['risk', 'риски', 'security', 'безопасность', 'ai', 'ии'],
        },
      ],
    },
    {
      titleKey: 'nav.inventory',
      icon: IconPcs,
      collapsible: false,
      items: [
        {
          to: '/computers',
          icon: IconPcs,
          labelKey: 'nav.computers',
          keywords: ['парк', 'пк', 'машины', 'pc', 'fleet'],
          badgeKey: 'computers',
        },
        {
          to: '/software',
          icon: IconSoftware,
          labelKey: 'nav.software',
          keywords: [
            'каталог',
            'состав',
            'парк',
            'софт',
            'программы',
            'железо',
            'конфигурация',
            'apps',
            'видеокарта',
            'gpu',
            'cpu',
            'озу',
            'fleet',
          ],
          badgeKey: 'software',
        },
        {
          to: '/printers',
          icon: IconPrinter,
          labelKey: 'nav.printers',
          keywords: ['snmp', 'toner'],
          badgeKey: 'printers',
        },
        {
          to: '/warehouse',
          icon: IconWarehouse,
          labelKey: 'nav.warehouse',
          keywords: ['warehouse', 'ТМЦ', 'stock', 'склад'],
        },
        {
          to: '/server-audit',
          icon: IconServer,
          labelKey: 'nav.serverAudit',
          keywords: ['аудит', 'сервер', 'управление', 'температура', 'linux', 'debian', 'cpu', 'audit', 'ssh', 'llama', 'gpu', 'журнал', 'файлы'],
        },
      ],
    },
    {
      titleKey: 'nav.networkHub',
      icon: IconGraph,
      collapsible: false,
      items: [
        {
          to: '/network-map',
          icon: IconNetworkMap,
          labelKey: 'nav.networkMap',
          keywords: ['карта сети', 'topology', 'packet tracer', 'серверная', 'схема', 'lldp'],
        },
        {
          to: '/network',
          icon: IconGraph,
          labelKey: 'nav.network',
          keywords: ['snmp', 'switch', 'router', 'сеть', 'топология', 'lldp'],
        },
      ],
    },
    {
      titleKey: 'nav.requests',
      icon: IconTicket,
      collapsible: false,
      pathPrefixes: ['/requests'],
      items: [
        {
          to: '/requests/database',
          end: true,
          icon: IconList,
          labelKey: 'nav.requestList',
          keywords: ['база заявок', 'все заявки', 'list', 'создание', 'создать', 'new'],
          badgeKey: 'requestsActive',
        },
        { to: '/requests/templates', end: true, icon: IconFolder, labelKey: 'nav.requestTemplates' },
        { to: '/requests/stats', end: true, icon: IconChart, labelKey: 'nav.requestStats' },
      ],
    },
    {
      titleKey: 'nav.knowledge',
      icon: IconBook,
      collapsible: false,
      pathPrefixes: ['/knowledge-base'],
      items: [
        {
          to: '/knowledge-base/wikirag',
          icon: IconAssistant,
          labelKey: 'nav.wikirag',
          keywords: ['wikirag', 'wiki', 'lm', 'rag', 'чат', 'chat'],
        },
        {
          to: '/knowledge-base/map',
          end: true,
          icon: IconDetails,
          labelKey: 'nav.knowledgeMap',
          keywords: ['карта знаний', 'канбан', 'инфраструктура', 'парк', 'knowledge map', 'board'],
        },
        {
          to: '/knowledge-base/guide',
          icon: IconInfo,
          labelKey: 'nav.guide',
          keywords: ['руководство', 'документация', 'справка', 'инструкция', 'guide', 'docs', 'help'],
        },
        {
          to: '/knowledge-base/notes',
          icon: IconPencil,
          labelKey: 'nav.notes',
          keywords: ['заметки', 'проекты', 'notes', 'plans', 'документы'],
          badgeKey: 'notes',
        },
        {
          to: '/knowledge-base/sitemap',
          end: true,
          icon: IconRoom,
          labelKey: 'nav.sitemap',
          keywords: ['карта знаний', 'sitemap', 'этаж', 'floor', 'здание', 'план'],
        },
        {
          to: '/knowledge-base/zabbix',
          icon: IconZabbix,
          labelKey: 'nav.zabbixData',
          keywords: ['zabbix', 'мониторинг', 'алерты', 'problems', 'hosts'],
        },
      ],
    },
  ]

  const settingsItems: NavItemDef[] = [
    {
      to: '/settings/llm',
      icon: IconActivity,
      labelKey: 'nav.llm',
      keywords: ['ollama', 'lm studio', 'llm', 'модель', 'ассистент', 'ии', 'ai', 'агент', 'агенты', 'agents', 'bitrix', 'эмбеддинг'],
    },
  ]
  if (user?.is_superuser || user?.role === 'editor') {
    settingsItems.push(
      { to: '/settings/tags', icon: IconTag, labelKey: 'nav.tags' },
      { to: '/settings/categories', icon: IconTree, labelKey: 'nav.categories', keywords: ['заявки', 'tickets'] },
    )
    if (user?.is_superuser) {
      settingsItems.push(
        { to: '/users', icon: IconUsers, labelKey: 'nav.users' },
        { to: '/settings/ldap', icon: IconUser, labelKey: 'nav.ldap' },
        {
          to: '/settings/bitrix24',
          icon: IconSend,
          labelKey: 'nav.bitrix24',
          keywords: ['бот', 'bot', 'конструктор', 'диалог', 'bitrix', 'webhook', 'fetch', 'imbot', 'ии', 'ai'],
        },
        { to: '/settings/zabbix', icon: IconSignal, labelKey: 'nav.zabbix' },
        {
          to: '/settings/database',
          icon: IconDisk,
          labelKey: 'nav.database',
          keywords: ['дамп', 'backup', 'postgresql', 'pg_dump', 'импорт', 'экспорт'],
        },
        {
          to: '/settings/glpi',
          icon: IconDownload,
          labelKey: 'nav.glpi',
          keywords: ['импорт', 'экспорт', 'csv'],
        },
        { to: '/settings/agent-tokens', icon: IconKey, labelKey: 'nav.agentTokens' },
        {
          to: '/settings/agent-bundle',
          icon: IconServer,
          labelKey: 'nav.agentBundle',
          keywords: ['zip', 'exe', 'deploy', 'пакет', 'агент', 'agent', 'tray'],
        },
        {
          to: '/settings/wol',
          icon: IconPower,
          labelKey: 'nav.wol',
          keywords: ['wake', 'wol', 'включить', 'ping', 'обслуживание'],
        },
        {
          to: '/settings/https',
          icon: IconCheckBadge,
          labelKey: 'nav.https',
          keywords: ['ssl', 'tls', 'cert', 'сертификат', 'https', 'шифр'],
        },
      )
    }
  }
  sections.push({
    titleKey: 'nav.settings',
    icon: IconSettings,
    collapsible: true,
    flyout: true,
    pathPrefixes: ['/settings', '/users'],
    items: settingsItems,
  })
  return sections
}
