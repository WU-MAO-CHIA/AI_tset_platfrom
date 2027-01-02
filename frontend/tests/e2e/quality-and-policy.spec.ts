import { expect, test } from '@playwright/test'

test.beforeEach(async ({ page }) => {
  await page.addInitScript(() => {
    localStorage.setItem('access_token', 'test-session')
    localStorage.setItem('username', 'qa')
    localStorage.setItem('user_role', 'admin')
  })
  await page.route('https://fonts.googleapis.com/**', route => route.fulfill({ body: '', contentType: 'text/css' }))
  await page.route('**/api/v1/**', route => {
    const request = route.request()
    const url = new URL(request.url())
    const path = url.pathname.slice('/api/v1'.length)
    const json = (data: unknown) => route.fulfill({ json: data })
    if (request.method() === 'PUT') return json(request.postDataJSON())
    switch (path) {
      case '/auth/me': return json({ username: 'qa', role: 'admin' })
      case '/checklists': return json({ items: [], total: 0 })
      case '/admin/dashboard': return json({ generated_at: new Date().toISOString(), timezone: 'Asia/Taipei',
        counts: { running: 0, pending: 0, schedules_enabled: 0, schedules_total: 0 },
        running: [], pending: [], schedules: [], max_concurrent: 1 })
      case '/admin/quality': return json({
        trend: [{ date: '2026-01-01', total: url.searchParams.get('days') === '7' ? 0 : 4, passed: 3, errors: 0, average_ms: 820 }],
        unstable: [{ id: 'abc', case_number: 'QA-012', name: '付款狀態', environment: 'QA', changes: 2,
          total: 4, passed: 3, case_version: 2, runner_environment_id: 'builtin-linux' }],
      })
      case '/runner-environments': return json({ items: [
        { id: 'builtin-linux', name: 'QA', kind: 'linux', enabled: true, is_builtin: true, status: 'online' },
      ] })
      case '/admin/runner-variables/builtin-linux': return json({ variables: { BASE_URL: 'https://qa.test' } })
      case '/llm-models': return json({ models: [], default: 'claude-test' })
      case '/admin/active-model': return json({ model: 'claude-test' })
      case '/admin/ai-policy': return json({ mode: 'all', text_only: false, allowed_models: [] })
      case '/admin/users': case '/admin/system-categories': return json([])
      case '/admin/llm-keys': return json({})
      case '/cases/categories': return json({ items: [] })
      default: return route.abort()
    }
  })
})

test.afterEach(async ({ page }) => {
  expect(await page.pageErrors()).toEqual([])
  expect((await page.consoleMessages()).filter(m => ['warning', 'error'].includes(m.type())).map(m => m.text())).toEqual([])
})

test('品質趨勢顯示不穩定案例，切換區間會更新結果', async ({ page }) => {
  await page.goto('/dashboard')
  await page.getByRole('button', { name: '品質趨勢' }).click()
  await expect(page.locator('figcaption')).toContainText('75.0%')
  await expect(page.getByRole('link', { name: /QA-012/ })).toHaveAttribute('href', '/cases/abc')
  await page.getByLabel('分析期間').selectOption('7')
  await expect(page.getByText('這段期間沒有已結束的案例結果。')).toBeVisible()
})

test('修改 Runner 變數會攔截 RF 等價名稱', async ({ page }) => {
  await page.goto('/runner-environments')
  await page.getByRole('button', { name: 'RF 變數' }).click()
  await page.getByText('新增變數').click()
  await page.getByLabel('變數名稱 2').fill('baseUrl')
  await page.getByText('儲存變數').click()
  await expect(page.getByText(/變數名稱重複/)).toBeVisible()
  await page.getByLabel('變數名稱 2').fill('EXPECTED_ENV')
  await page.getByLabel('變數值 2').fill('qa')
  const call = page.waitForRequest(req => req.method() === 'PUT')
  await page.getByText('儲存變數').click()
  expect((await call).postDataJSON()).toEqual({ variables: { BASE_URL: 'https://qa.test', EXPECTED_ENV: 'qa' } })
  await expect(page.getByText('已儲存')).toBeVisible()
})

test('管理員可限用指定的 Ollama 模型及本次文字', async ({ page }) => {
  await page.goto('/admin')
  await page.getByRole('button', { name: 'AI 資料政策' }).click()
  await page.getByLabel('可使用的 AI 服務').selectOption('ollama')
  await page.getByLabel(/允許的模型 ID/).fill('ollama:qa')
  await page.getByLabel('只傳送本次輸入的文字').check()
  const call = page.waitForRequest(req => req.method() === 'PUT')
  await page.getByText('儲存政策', { exact: true }).click()
  expect((await call).postDataJSON()).toEqual({ mode: 'ollama', text_only: true, allowed_models: ['ollama:qa'] })
  await expect(page.getByText('已儲存政策')).toBeVisible()
})

test('套用驗收範本後保留草稿並顯示共用 RF Keyword', async ({ page }) => {
  await page.goto('/cases/new')
  await page.getByLabel('驗收範本').selectOption('payment')
  await page.getByText('套用範本').click()
  await expect(page.locator('#case-steps')).toHaveValue(/PAYMENT_ID/)
  await page.getByLabel('驗收範本').selectOption('stock')
  page.once('dialog', dialog => dialog.dismiss())
  await page.getByText('套用範本').click()
  await expect(page.locator('#case-name')).toHaveValue('金融付款狀態驗收')
  await page.getByRole('button', { name: '測試步驟', exact: true }).click()
  await expect(page.locator('.rf-preview .code-block:visible')).toContainText('Check API Field')
})
