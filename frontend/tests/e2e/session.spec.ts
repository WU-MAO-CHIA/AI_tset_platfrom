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
