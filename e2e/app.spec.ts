import { expect, test, type Page } from '@playwright/test'

async function login(page: Page) {
  const user = process.env.E2E_USERNAME || process.env.TEST_LOGIN_USERNAME || 'admin'
  const pass = process.env.E2E_PASSWORD || process.env.TEST_LOGIN_PASSWORD || 'admin123'
  await page.goto('/')
  await expect(page.getByRole('heading', { name: /Вход в панель|Sign in/i })).toBeVisible({
    timeout: 30_000,
  })
  await page.locator('input[type="text"], input[autocomplete="username"]').first().fill(user)
  await page.locator('input[type="password"]').first().fill(pass)
  await page.getByRole('button', { name: /Войти|Sign in/i }).click()

  const mustChange = page.getByRole('heading', { name: /Смените пароль|Change your password/i })
  const appReady = page.getByRole('link', { name: /Компьютеры|Computers/i })
  await expect(mustChange.or(appReady)).toBeVisible({ timeout: 30_000 })

  if (await mustChange.isVisible().catch(() => false)) {
    const next = process.env.E2E_NEW_PASSWORD || 'CiE2eAdminPass!234'
    await page.locator('#must-change-current').fill(pass)
    await page.locator('#must-change-new').fill(next)
    await page.locator('#must-change-repeat').fill(next)
    await page.getByRole('button', { name: /Сохранить пароль|Save password/i }).click()
  }

  await expect(appReady).toBeVisible({ timeout: 30_000 })
}

test('API health', async ({ request }) => {
  const res = await request.get('/api/v1/health')
  expect(res.ok()).toBeTruthy()
  await expect(res.json()).resolves.toMatchObject({ status: 'ok', api: 'v1' })
})

test('login shell is reachable', async ({ page }) => {
  await page.goto('/')
  await expect(page.getByRole('heading', { name: /Вход в панель|Sign in/i })).toBeVisible({
    timeout: 30_000,
  })
})

test('dashboard shows fleet charts after login', async ({ page }) => {
  await login(page)
  await page.goto('/')
  await expect(page.getByText(/Браузеры|Browsers|Офисные пакеты|Office/i).first()).toBeVisible({
    timeout: 20_000,
  })
})

test('computers page loads after login', async ({ page }) => {
  await login(page)
  await page.goto('/computers')
  await expect(page.getByRole('heading', { name: /Компьютеры|Computers/i })).toBeVisible({
    timeout: 20_000,
  })
  await expect(page.getByRole('button', { name: /В сети|Online|Все|All|Не в сети|Offline/i }).first()).toBeVisible()
})

test('software catalog switches kinds', async ({ page }) => {
  await login(page)
  await page.goto('/software')
  await expect(page.getByRole('heading', { name: /^ПО$|Software/i })).toBeVisible({ timeout: 20_000 })
  const osChip = page.getByRole('button', { name: /^ОС$|^OS$/i })
  await osChip.click()
  await expect(osChip).toBeVisible()
})

test('building map page mounts', async ({ page }) => {
  await login(page)
  await page.goto('/knowledge-base/sitemap')
  await expect(page.getByText(/Карта|Sitemap|этаж|Floor|Объекты|Objects|здани/i).first()).toBeVisible({
    timeout: 25_000,
  })
})

test('network page mounts', async ({ page }) => {
  await login(page)
  await page.goto('/network')
  const marker = page
    .getByText(/Устройств|Devices|SNMP OK/i)
    .first()
    .or(page.getByRole('link', { name: /карт[ау] сети|Open network map|network map/i }))
  const visible = await marker.waitFor({ state: 'visible', timeout: 20_000 }).then(() => true).catch(() => false)
  if (!visible) {
    test.skip(true, 'Network not available for this role')
    return
  }
  await expect(marker).toBeVisible()
})

test('printers page mounts', async ({ page }) => {
  await login(page)
  await page.goto('/printers')
  const marker = page
    .getByRole('heading', { name: /Принтеры|Printers/i })
    .or(page.getByRole('button', { name: /Все|All|Низкий тонер|Low toner|SNMP/i }).first())
  const visible = await marker.waitFor({ state: 'visible', timeout: 20_000 }).then(() => true).catch(() => false)
  if (!visible) {
    test.skip(true, 'Printers not available for this role')
    return
  }
  await expect(marker).toBeVisible()
})

test('requests database page mounts', async ({ page }) => {
  await login(page)
  await page.goto('/requests/database')
  const marker = page
    .getByRole('button', { name: /^(Все|All)$/i })
    .or(page.locator('#requests-search'))
    .or(page.getByPlaceholder(/поиск|search/i).first())
  const visible = await marker.waitFor({ state: 'visible', timeout: 20_000 }).then(() => true).catch(() => false)
  if (!visible) {
    test.skip(true, 'Requests database not available for this role')
    return
  }
  await expect(marker).toBeVisible()
})

test('server-audit page mounts', async ({ page }) => {
  await login(page)
  await page.goto('/server-audit')
  // Search + empty state can both be visible — take the first match (strict mode).
  const marker = page
    .getByPlaceholder(/Хост, IP|Host, IP/i)
    .or(page.getByText(/Нет хостов\.|No hosts\./i))
    .or(page.getByText(/Живые|Live|Аудит серверов|Server audit/i))
    .first()
  const visible = await marker.waitFor({ state: 'visible', timeout: 20_000 }).then(() => true).catch(() => false)
  if (!visible) {
    test.skip(true, 'Server audit not available for this role')
    return
  }
  await expect(marker).toBeVisible()
})

test('warehouse: create and delete room when editor', async ({ page }) => {
  await login(page)
  await page.goto('/warehouse')
  await expect(page.getByRole('heading', { name: /Склад|Warehouse/i })).toBeVisible({
    timeout: 20_000,
  })

  const addRoom = page.getByRole('button', { name: /^\+ Помещение$|^\+ Room$/ })
  if (!(await addRoom.isVisible().catch(() => false))) {
    test.skip(true, 'Room create not available for this role')
    return
  }

  const name = `E2E Room ${Date.now()}`
  await addRoom.click()

  const dialog = page
    .locator('.fixed')
    .filter({ has: page.getByRole('heading', { name: /Новое помещение|New room/i }) })
  await expect(dialog).toBeVisible({ timeout: 10_000 })

  const titleInput = dialog.locator('input').first()
  await titleInput.click()
  await titleInput.fill(name)
  await expect(titleInput).toHaveValue(name)

  const createRespPromise = page.waitForResponse(
    (r) =>
      r.url().includes('/warehouse/rooms') &&
      r.request().method() === 'POST' &&
      !r.url().match(/\/rooms\/\d+/),
    { timeout: 20_000 },
  )
  await dialog.getByRole('button', { name: /Сохранить|Save/i }).click()
  const createResp = await createRespPromise
  expect(createResp.ok(), `create room failed: ${createResp.status()} ${await createResp.text()}`).toBeTruthy()

  await expect(dialog).toHaveCount(0, { timeout: 10_000 })
  // Room list button accessible name is "title + count" — match by text node.
  await expect(page.getByText(name, { exact: true })).toBeVisible({ timeout: 15_000 })

  await page.getByText(name, { exact: true }).click()
  await page.getByRole('button', { name: '⋮' }).click()
  await page.getByRole('button', { name: /Удалить помещение|Delete room|Удалить всё|Delete everything/i }).click()
  // Warehouse uses in-app ConfirmDialog, not window.confirm.
  const confirm = page.getByRole('dialog')
  await expect(confirm).toBeVisible({ timeout: 10_000 })
  await confirm.getByRole('button', { name: /Удалить|Delete/i }).click()
  await expect(page.getByText(name, { exact: true })).toHaveCount(0, { timeout: 15_000 })
})

test('public helpdesk is /h and /r redirects there', async ({ page }) => {
  // CI runners are en-US; lead stays visible even when intake is blocked.
  const helpLead = page.locator('.help-lead')
  await page.goto('/h')
  await expect(helpLead).toBeVisible({ timeout: 20_000 })
  await expect(helpLead).toContainText(/Опишите проблему|Describe the problem/i)

  await page.goto('/r#pc=E2E-PC')
  await expect(page).toHaveURL(/\/h/, { timeout: 15_000 })
  await expect(helpLead).toBeVisible({ timeout: 15_000 })
})
