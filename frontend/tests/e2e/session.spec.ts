import { expect, test } from '@playwright/test'

test('登入後可檢視案例，登出後清除工作階段並阻止重新進入', async ({ page }) => {
  const user = { username: 'e2e-viewer', role: 'viewer' }
  const empty = { items: [], total: 0, page: 1, page_size: 20 }
  await page.route('**/api/v1/**', route => {
    const request = route.request()
    const path = new URL(request.url()).pathname
    switch (path) {
      case '/api/v1/auth/login':
        expect(request.method()).toBe('POST')
        expect(request.postDataJSON().username).toBe(user.username)
        return route.fulfill({ json: { ...user, access_token: 'mock-session' } })
      case '/api/v1/auth/me':
        return route.fulfill({ json: user })
      case '/api/v1/cases':
      case '/api/v1/cases/categories':
      case '/api/v1/checklists':
        return route.fulfill({ json: empty })
      case '/api/v1/auth/logout':
        expect(request.method()).toBe('POST')
        expect(request.headers().authorization).toBe('Bearer mock-session')
        return route.fulfill({ json: { logged_out: true } })
      default:
        throw new Error('未預期的 API 請求 ' + path)
    }
  })

  await page.goto('/cases')
  await expect(page).toHaveURL(/\/login$/)
  await page.getByLabel('帳號', { exact: true }).fill(user.username)
  await page.getByLabel('密碼', { exact: true }).fill('mock-password')
  await page.getByRole('button', { name: '登入', exact: true }).click()
  await expect(page.getByRole('heading', { name: '測試案例管理' })).toBeVisible()
  const logout = page.waitForResponse('**/api/v1/auth/logout')
  await page.getByRole('button', { name: '登出' }).click()
  expect((await logout).ok()).toBeTruthy()
  await expect(page).toHaveURL(/\/login$/)
  const session = await page.evaluate(() =>
    ['access_token', 'username', 'user_role'].map(key => localStorage.getItem(key)),
  )
  expect(session).toEqual([null, null, null])
  await page.goto('/cases')
  await expect(page).toHaveURL(/\/login$/)
})

test('開啟舊試跑連結後登入，直接回到同一次測試報告', async ({ page }) => {
  const user = { username: 'e2e-viewer', role: 'viewer' }
  await page.route('**/api/v1/**', route => {
    const path = new URL(route.request().url()).pathname.slice('/api/v1'.length)
    const json = (body: unknown) => route.fulfill({ json: body })
    switch (path) {
      case '/auth/login': return json({ ...user, access_token: 'mock-session' })
      case '/auth/me': return json(user)
      case '/checklists': return json({ items: [], total: 0 })
      case '/executions/old-run': return json({
        id: 'old-run', status: 'failed', source_case_id: 'example', failed_count: 1, passed_count: 0, total_count: 1,
      })
      case '/executions/old-run/results': return json({ items: [], total: 0 })
      case '/executions/old-run/rf-report-status': return json({ available: true })
      case '/executions/old-run/rf-report/report.html':
        return route.fulfill({ contentType: 'text/html', body: '<h1>Report old-run</h1>' })
      default: throw new Error('未預期的 API 請求 ' + path)
    }
  })
  await page.goto('/executions/old-run')
  await expect(page).toHaveURL(/\/login\?report=old-run$/)
  await page.getByLabel('帳號', { exact: true }).fill(user.username)
  await page.getByLabel('密碼', { exact: true }).fill('mock-password')
  await page.getByRole('button', { name: '登入', exact: true }).click()
  await expect(page).toHaveURL(/\/results\/old-run$/)
  await expect(page.frameLocator('iframe.rf-iframe').getByRole('heading')).toHaveText('Report old-run')
})

test('開啟報告時若登入已失效，先要求登入並保留報告 ID', async ({ page }) => {
  await page.goto('/login')
  await page.evaluate(() => localStorage.setItem('access_token', 'expired-session'))
  const requests: string[] = []
  await page.route('**/api/v1/**', route => {
    requests.push(new URL(route.request().url()).pathname)
    return route.fulfill({ status: 401, json: { detail: 'expired' } })
  })
  await page.goto('/results/expired-run')
  await expect(page).toHaveURL(/\/login\?report=expired-run$/)
  await expect(page.getByRole('button', { name: '登入', exact: true })).toBeVisible()
  expect(requests).toEqual(['/api/v1/auth/me'])
})
