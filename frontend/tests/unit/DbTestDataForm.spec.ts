import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import DbTestDataForm from '../../src/components/DbTestDataForm.vue'
import apiClient from '../../src/services/apiClient'

vi.mock('../../src/services/apiClient', () => ({
  default: { get: vi.fn(), put: vi.fn(), post: vi.fn(), delete: vi.fn() },
}))
vi.mock('../../src/composables/useConfirm', () => ({ confirmAction: async () => true }))

const config = {
  connection_id: 'db1', sql: 'SELECT name FROM users', row_limit: 4,
  column_variables: { name: 'NAME' },
}

async function openForm(data: typeof config | null) {
  vi.mocked(apiClient.get)
    .mockResolvedValueOnce({ data: { items: [{ id: 'db1', name: '測試資料庫' }] } })
    .mockResolvedValueOnce({ data })
  const wrapper = mount(DbTestDataForm, { props: { caseId: 'example' } })
  await flushPromises()
  return wrapper
}

describe('資料庫動態測資', () => {
  beforeEach(() => vi.resetAllMocks())

  it('未設定時 SQL 預設唯讀，取消後捨棄草稿', async () => {
    const wrapper = await openForm(null)
    const sql = () => wrapper.get('textarea').element
    expect(sql().readOnly).toBe(true)
    expect(wrapper.find('[type="submit"]').exists()).toBe(false)
    await wrapper.trigger('submit')
    expect(apiClient.put).not.toHaveBeenCalled()
    await wrapper.get('.form-heading button').trigger('click')
    expect(sql().readOnly).toBe(false)
    await wrapper.get('textarea').setValue('SELECT 1')
    await wrapper.findAll('button').find(b => b.text() === '取消')!.trigger('click')
    expect(sql().readOnly).toBe(true)
    expect(sql().value).toBe('')
  })

  it('取消會還原整份設定，儲存成功後重新鎖定', async () => {
    const wrapper = await openForm(config)
    expect(wrapper.get('select').element.disabled).toBe(true)
    expect(wrapper.findAll('input').every(input => input.element.readOnly)).toBe(true)
    await wrapper.get('.form-heading button').trigger('click')
    await wrapper.get('textarea').setValue('SELECT name FROM test')
    await wrapper.get('input[type="number"]').setValue('2')
    await wrapper.get('.mapping input').setValue('another')
    await wrapper.findAll('button').find(b => b.text() === '取消')!.trigger('click')
    expect(wrapper.get('textarea').element.value).toBe(config.sql)
    expect(wrapper.get('input[type="number"]').element.value).toBe('4')
    expect(wrapper.get('.mapping input').element.value).toBe('name')
    await wrapper.get('.form-heading button').trigger('click')
    const update = { ...config, sql: 'SELECT name FROM contacts' }
    await wrapper.get('textarea').setValue(update.sql)
    vi.mocked(apiClient.put).mockRejectedValueOnce(new Error('儲存失敗')).mockResolvedValueOnce({ data: update })
    await wrapper.trigger('submit')
    await flushPromises()
    expect(wrapper.get('textarea').element.readOnly).toBe(false)
    expect(wrapper.get('textarea').element.value).toBe(update.sql)
    await wrapper.trigger('submit')
    await flushPromises()
    expect(apiClient.put).toHaveBeenCalledWith('/cases/example/db-test-data', update)
    expect(wrapper.get('textarea').element.readOnly).toBe(true)
    expect(wrapper.get('textarea').element.value).toBe(update.sql)
    await wrapper.get('.form-heading button').trigger('click')
    await wrapper.get('.btn-danger').trigger('click')
    await flushPromises()
    expect(apiClient.delete).toHaveBeenCalledWith('/cases/example/db-test-data')
    expect(wrapper.get('textarea').element.readOnly).toBe(true)
    expect(wrapper.get('textarea').element.value).toBe('')
  })
})
