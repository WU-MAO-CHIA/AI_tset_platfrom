import { expect, test } from '@playwright/test'

test('管理案例可直接瀏覽、加入與移除，並支援搜尋及分頁', async ({ page }) => {
  const user = { username: 'e2e', role: 'editor' }
  const checklist = { id: 'list', name: '回歸測試', created_by: user.username }
  const cases = Array.from({ length: 21 }, (_, index) => ({
    id: String(index), case_number: 'WEB-' + (101 + index), name: '登入測試 ' + (index + 1),
    version: 1, system_category: index === 20 ? '後台' : '前台', updated_at: null,
  }))
  const joined = new Set(['0'])
  await page.addInitScript(({ username, role }) => {
    localStorage.setItem('access_token', 'test-session')
    localStorage.setItem('username', username)
    localStorage.setItem('user_role', role)
  }, user)
  await page.route('https://fonts.googleapis.com/**', route => route.fulfill({ contentType: 'text/css', body: '' }))
  await page.route('**/api/v1/**', route => {
    const request = route.request()
    const url = new URL(request.url())
    const params = url.searchParams
    const json = (body: unknown) => route.fulfill({ json: body })
    switch (url.pathname.slice('/api/v1'.length)) {
      case '/auth/me': return json(user)
      case '/checklists': return json({ items: [checklist], total: 1, page: 1, page_size: 20 })
      case '/checklists/list': return json(checklist)
      case '/checklists/list/cases': {
        if (request.method() === 'POST') {
          const id = request.postDataJSON().case_id
          expect(id).toBe('20')
          expect(joined.has(id)).toBe(false)
          joined.add(id)
          return json({ item_id: 'item-' + id, position: joined.size - 1 })
        }
        const items = Array.from(joined, (id, position) => ({
          ...cases[Number(id)], test_case_id: id, item_id: 'item-' + id, position, notes: null,
        }))
        return json({ items, total: items.length })
      }
      case '/checklists/list/cases/20':
        expect(request.method()).toBe('DELETE')
        joined.delete('20')
        return json({ success: true })
      case '/cases/categories': return json({ items: ['前台', '後台'] })
      case '/cases': {
        const keyword = params.get('keyword') || ''
        const category = params.get('system_category')
        const results = cases.filter(c => (!category || c.system_category === category)
          && (c.name.includes(keyword) || c.case_number.includes(keyword)))
        const offset = (Number(params.get('page')) - 1) * 20
        return json({ items: results.slice(offset, offset + 20), total: results.length })
      }
      default: throw new Error('未預期的 API 請求 ' + url.pathname)
    }
  })

  await page.goto('/checklists/list/cases')
  const list = page.locator('.case-list')
  const rows = list.locator('tbody tr')
  await expect(rows).toHaveCount(20)
  await expect(rows.first().getByRole('button', { name: '已加入' })).toBeDisabled()
  await expect(list.getByRole('button', { name: '刪除' })).toHaveCount(0)
  await list.getByRole('button', { name: '下一頁' }).click()
  await expect(rows).toHaveCount(1)
  await expect(rows.first()).toContainText('WEB-121')
  await list.getByRole('button', { name: '加入清單' }).click()
  await expect(page.getByText('已加入案例（2 筆）')).toBeVisible()
  await expect(list.getByRole('button', { name: '已加入' })).toBeDisabled()
  await page.getByRole('button', { name: '移除' }).last().click()
  await expect(list.getByRole('button', { name: '加入清單' })).toBeEnabled()
  expect([...joined]).toEqual(['0'])
  const search = list.getByRole('searchbox')
  await search.fill('WEB-102')
  await expect(rows.first()).toContainText('WEB-102')
  await search.fill('登入測試 3')
  await expect(rows.first()).toContainText('WEB-103')
  await search.clear()
  await expect(rows).toHaveCount(20)
  await list.getByRole('combobox').selectOption('後台')
  await expect(rows).toHaveCount(1)
  await expect(rows.first()).toContainText('WEB-121')
  expect(await page.pageErrors()).toEqual([])
})
