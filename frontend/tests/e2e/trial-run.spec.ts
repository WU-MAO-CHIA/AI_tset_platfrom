import { test, expect, type Page } from '@playwright/test'
import type { ChatMessage } from '../../src/services/caseApi'

const casePath = '/cases/e2e-trial-run'
const script = '*** Test Cases ***\nSmoke\n    Log    Hello'
const suggestion = '建議檢查按鈕的定位器'

test.afterEach(async ({ page }) => {
  const issues = (await page.consoleMessages())
    .filter(message => ['error', 'warning'].includes(message.type()))
    .map(message => message.text())
  expect(await page.pageErrors()).toEqual([])
  expect(issues).toEqual([])
})

// 每個瀏覽器情境獨立模擬 API，重整時保留同一份歷史，不寫入開發資料庫或呼叫外部 AI。
async function openCase(page: Page, { empty = false, fail = false } = {}) {
  const messages: ChatMessage[] = []
  const user = { username: 'e2e', role: 'editor' }
  await page.addInitScript(({ username, role }) => {
    localStorage.setItem('access_token', 'test-session')
    localStorage.setItem('username', username)
    localStorage.setItem('user_role', role)
  }, user)
  await page.route('https://fonts.googleapis.com/**', route => route.fulfill({ contentType: 'text/css', body: '' }))
  await page.route('**/api/v1/**', async route => {
    const request = route.request()
    const path = new URL(request.url()).pathname.slice('/api/v1'.length)
    const json = (data: unknown) => route.fulfill({ json: data })
    switch (path) {
      case '/auth/me': return json(user)
      case '/checklists': return json({ items: [], total: 0, page: 1, page_size: 20 })
      case casePath: return json({
        id: 'e2e-trial-run', case_number: 'E2E-001', name: '試跑案例', main_steps: '輸出訊息',
        tags: [], version: 1, test_data: [], runner_environment_id: 'builtin-linux',
      })
      case '/runner-environments':
        return json({ items: [{ id: 'builtin-linux', name: '預設容器', kind: 'linux', enabled: true, status: 'online' }] })
      case '/cases/categories':
      case '/db-connections':
      case casePath + '/attachments': return json({ items: [] })
      case casePath + '/db-test-data': return json(null)
      case casePath + '/robot-script': return json({ rf_code: empty ? '' : script })
      case casePath + '/chat-history': return json({ messages })
      case casePath + '/chat': {
        const { message } = request.postDataJSON()
        const reply = '已產生測試腳本'
        messages.push(
          { role: 'user', content: message, created_at: new Date().toISOString() },
          { role: 'assistant', content: reply, created_at: new Date().toISOString() },
        )
        return json({ assistant_message: reply, rf_code: script })
      }
      case casePath + '/trial-run':
        if (request.method() !== 'POST' || request.postDataJSON().rf_code !== script) {
          return route.fulfill({ status: 422 })
        }
        return json({ execution_id: 'run-1', stream_url: '/api/v1/executions/run-1/stream' })
      case '/executions/run-1/stream': {
        const result = {
          execution_id: 'run-1', status: fail ? 'failed' : 'passed', elapsed_ms: 1250,
          error_message: fail ? '找不到按鈕' : '',
        }
        messages.push({
          role: 'system', type: 'trial_run_result', content: JSON.stringify(result), created_at: new Date().toISOString(),
        })
        if (fail) messages.push({ role: 'assistant', content: suggestion, created_at: new Date().toISOString() })
        return route.fulfill({ contentType: 'text/event-stream', body: 'data: {"event":"execution_completed"}\n\n' })
      }
      default: throw new Error('未預期的 API 請求 ' + path)
    }
  })
  await page.goto(casePath)
  await editSteps(page)
}

async function editSteps(page: Page) {
  await page.getByRole('button', { name: '編輯', exact: true }).click()
  await page.getByRole('button', { name: '測試步驟' }).click()
}

async function generateScript(page: Page) {
  const input = page.getByLabel('測試需求')
  await input.fill('輸出 Hello')
  await input.press('Control+Enter')
  await expect(page.getByText('已產生測試腳本')).toBeVisible()
  await expect(page.locator('.script-workspace .rf-preview .view-lines')).toContainText('Hello')
}

test('T259-1 編輯測試步驟顯示對話與程式碼預覽', async ({ page }) => {
  await openCase(page)
  await expect(page.locator('.ai-chat-panel textarea')).toBeVisible()
  const preview = page.getByRole('region', { name: '腳本預覽' })
  await expect(preview.getByText('Robot Framework', { exact: true })).toBeVisible()
  await expect(preview.locator('.view-lines')).toContainText('Smoke')
})

test('T259-2 有已儲存的腳本時可試跑', async ({ page }) => {
  await openCase(page)
  await expect(page.getByTestId('rf-trial-run-btn')).toBeEnabled()
})

test('T259-3 沒有腳本時停用試跑並提示原因', async ({ page }) => {
  await openCase(page, { empty: true })
  const button = page.getByTestId('rf-trial-run-btn')
  await expect(button).toBeDisabled()
  await expect(button).toHaveAttribute('title', /RF 程式碼為空/)
})

test('T259-4 對話產生程式碼後可試跑', async ({ page }) => {
  await openCase(page, { empty: true })
  await generateScript(page)
  await expect(page.getByTestId('rf-trial-run-btn')).toBeEnabled()
})

test('T259-5 試跑完成後顯示結果、時間與報告連結', async ({ page }) => {
  await openCase(page)
  await page.getByTestId('rf-trial-run-btn').click()
  const result = page.locator('.trial-result')
  await expect(result).toContainText('通過')
  await expect(result).toContainText('1.25s')
  await expect(result.getByRole('link')).toHaveAttribute('href', '/executions/run-1')
})

test('T259-6 重新整理後能讀取試跑結果', async ({ page }) => {
  await openCase(page)
  await page.getByTestId('rf-trial-run-btn').click()
  await expect(page.locator('.trial-result')).toContainText('通過')
  await page.reload()
  await editSteps(page)
  await expect(page.locator('.trial-result')).toContainText('通過')
})

test('T259-7 試跑失敗時顯示錯誤與 AI 建議', async ({ page }) => {
  await openCase(page, { fail: true })
  await page.getByTestId('rf-trial-run-btn').click()
  await expect(page.locator('.trial-result')).toContainText('失敗')
  await expect(page.locator('.error-message')).toContainText('找不到按鈕')
  await expect(page.getByText(suggestion)).toBeVisible()
})

test('T259-8 從空白腳本對話、試跑到重新載入歷史', async ({ page }) => {
  await openCase(page, { empty: true })
  await generateScript(page)
  await page.getByTestId('rf-trial-run-btn').click()
  await expect(page.locator('.trial-result')).toContainText('通過')
  await page.reload()
  await editSteps(page)
  await expect(page.locator('.bubble-user .bubble-content')).toHaveText('輸出 Hello')
  await expect(page.locator('.trial-result')).toContainText('通過')
})
