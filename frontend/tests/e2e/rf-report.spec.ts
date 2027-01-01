import { expect, test } from '@playwright/test'

test('登入後由主頁讀取 RF 報告，保留隔離、頁籤與相對連結', async ({ page }) => {
  const user = { username: 'viewer', role: 'viewer' }
  await page.addInitScript(() => {
    if (window !== window.top) return
    localStorage.setItem('access_token', 'test-session')
    localStorage.setItem('user_role', 'viewer')
    localStorage.setItem('username', 'viewer')
  })
  const reportRequests: string[] = []
  const popups: string[] = []
  page.on('popup', popup => popups.push(popup.url()))
  await page.route('**/api/v1/**', route => {
    const request = route.request()
    const path = new URL(request.url()).pathname.slice('/api/v1'.length)
    const json = (body: unknown) => route.fulfill({ json: body })
    switch (path) {
      case '/auth/me': return json(user)
      case '/checklists': return json({ items: [], total: 0 })
      case '/executions/run-1': return json({
        id: 'run-1', status: 'failed', source_case_id: null, checklist_id: 'cl-1',
        total_count: 1, failed_count: 1, passed_count: 0, parallel_mode: false,
      })
      case '/executions/run-1/results': return json({ total: 1, items: [{
        id: 'result', case_number: 'MMA-001', case_name: '測試', status: 'failed', media: [],
      }] })
      case '/executions/run-1/rf-report-status': return json({ available: true })
      case '/executions/run-1/rf-report/MMA-001/report.html':
      case '/executions/run-1/rf-report/MMA-001/log.html':
        reportRequests.push(request.resourceType() + ':' + path.split('/').pop())
        if (request.headers().authorization !== 'Bearer test-session' || request.isNavigationRequest()) {
          return route.fulfill({ status: 401, body: 'Sign in required' })
        }
        if (path.endsWith('/log.html')) {
          return route.fulfill({ contentType: 'text/html', body: `<body>
            <a href="report.html">REPORT</a>
            <script>document.body.append('Log ready' + location.hash)</script></body>` })
        }
        return route.fulfill({ contentType: 'text/html', body: `<!doctype html>
          <html><head><title>RF</title></head><body>
          <a href="#totals">Totals</a><a href="log.html">LOG</a>
          <table><tr onclick="location = 'log.html#s1-t1'">
            <td><a href="log.html#s1-t1">Test</a></td><td>FAIL</td>
          </tr></table>
          <script>
            document.body.append('Robot report ready')
            onhashchange = () => document.body.append(location.hash)
          </script></body></html>` })
      default: throw new Error('非預期 API ' + path)
    }
  })
  await page.goto('/results/run-1')
  const frame = page.frameLocator('iframe[title="RF 測試報告"]')
  await expect(frame.locator('body')).toContainText('Robot report ready')
  expect(await frame.locator('body').evaluate(() => window.origin)).toBe('null')
  const href = await frame.getByText('Log').evaluate(link => (link as HTMLAnchorElement).href)
  expect(href).toBe(new URL('/api/v1/executions/run-1/rf-report/MMA-001/log.html', page.url()).href)
  await frame.getByText('Totals').click()
  await expect(frame.locator('body')).toContainText('#totals')
  await frame.getByText('LOG', { exact: true }).click()
  await expect(frame.locator('body')).toContainText('Log ready')
  expect(await frame.locator('body').evaluate(() => window.origin)).toBe('null')
  for (const label of ['Test', 'FAIL']) {
    await frame.getByText('REPORT', { exact: true }).click()
    await frame.getByText(label, { exact: true }).click()
    await expect(frame.locator('body')).toContainText('Log ready#s1-t1')
  }
  await frame.getByText('REPORT', { exact: true }).click()
  await expect(frame.locator('body')).toContainText('Robot report ready')
  await expect(page).toHaveURL(/\/results\/run-1$/)
  expect(popups).toEqual([])
  expect(reportRequests).toEqual(['xhr:report.html', 'xhr:log.html', 'xhr:log.html', 'xhr:log.html'])
})
