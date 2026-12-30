import { describe, it, expect, vi, beforeEach } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import AdminPage from '../../src/pages/AdminPage.vue'
import { confirmAction } from '../../src/composables/useConfirm'
import { createUser, listUsers, updateUser, listSystemCategories, deleteSystemCategory } from '../../src/services/adminApi'

vi.mock('../../src/composables/useConfirm', () => ({ confirmAction: vi.fn() }))
const setActiveModel = vi.fn().mockResolvedValue(undefined)

vi.mock('../../src/services/adminApi', () => ({
  listUsers: vi.fn().mockResolvedValue([]),
  createUser: vi.fn().mockResolvedValue(undefined),
  updateUser: vi.fn().mockResolvedValue(undefined),
  deleteSystemCategory: vi.fn(),
  listSystemCategories: vi.fn().mockResolvedValue([]),
  getLlmKeyStatus: vi.fn().mockResolvedValue({
    anthropic_key_set: true,
    anthropic_key_masked: 'sk-ant-****…dF3a',
    openai_key_set: false,
    openai_key_masked: '',
    ollama_base_url: 'http://localhost:11434',
    ollama_configured: true,
  }),
  getActiveModel: vi.fn().mockResolvedValue({ model: 'claude-sonnet-4-6' }),
  setActiveModel: (...args: any[]) => setActiveModel(...args),
  getLlmModels: vi.fn().mockResolvedValue({
    models: [
      { id: 'claude-sonnet-4-6', name: 'Claude Sonnet 4.6', provider: 'anthropic', requires_setup: false },
      { id: 'gpt-4o', name: 'GPT-4o', provider: 'openai', requires_setup: true },
      { id: 'ollama:gemma4:e4b', name: 'gemma4:e4b', provider: 'ollama', requires_setup: false },
    ],
    default: 'claude-sonnet-4-6',
  }),
}))

describe('AdminPage — 帳號管理', () => {
  beforeEach(() => vi.clearAllMocks())

  it('提示短密碼並讓管理員更正後建立帳號', async () => {
    const wrapper = mount(AdminPage)
    await wrapper.get('.section-toolbar button').trigger('click')
    await wrapper.get('#create-username').setValue(' user1 ')
    await wrapper.get('#create-password').setValue('abc123')
    await wrapper.get('#create-role').setValue('editor')
    await wrapper.get('form.modal').trigger('submit')

    expect(wrapper.get('[role="alert"]').text()).toBe('密碼至少需要 8 個字元')
    expect(createUser).not.toHaveBeenCalled()

    await wrapper.get('#create-password').setValue('test-pass-123')
    await wrapper.get('form.modal').trigger('submit')
    await flushPromises()

    expect(createUser).toHaveBeenCalledWith({
      username: 'user1',
      password: 'test-pass-123',
      role: 'editor',
    })
    expect(wrapper.find('form.modal').exists()).toBe(false)
  })

  it('重設密碼沿用相同規則，超過 bcrypt 的位元組上限時提示縮短', async () => {
    vi.mocked(listUsers).mockResolvedValueOnce([
      { id: 'user1', username: 'user1', role: 'editor', is_active: true, created_at: '2026-01-01' },
    ])
    const wrapper = mount(AdminPage)
    await flushPromises()
    await wrapper.get('td.actions button').trigger('click')
    await wrapper.get('#reset-password').setValue('測'.repeat(25))
    await wrapper.get('form.modal').trigger('submit')

    expect(wrapper.get('[role="alert"]').text()).toContain('72 個 UTF-8 位元組')
    expect(updateUser).not.toHaveBeenCalled()
  })
})

describe('AdminPage — LLM 設定（金鑰唯讀 + 啟用模型可切換）', () => {
  beforeEach(() => vi.clearAllMocks())

  async function mountLlmTab() {
    const wrapper = mount(AdminPage)
    await flushPromises()
    const llmTab = wrapper.findAll('.tab-btn').find((b) => b.text().includes('LLM'))
    await llmTab!.trigger('click')
    await flushPromises()
    return wrapper
  }

  it('已設定的 key 顯示遮罩值（唯讀）', async () => {
    const wrapper = await mountLlmTab()
    expect(wrapper.text()).toContain('sk-ant-****…dF3a')
  })

  it('未設定的 provider 顯示「未設定」', async () => {
    const wrapper = await mountLlmTab()
    expect(wrapper.text()).toContain('未設定')
  })

  it('顯示「目前使用模型」下拉，僅含可用模型（requires_setup=false）', async () => {
    const wrapper = await mountLlmTab()
    const select = wrapper.find('[data-testid="active-model-select"]')
    expect(select.exists()).toBe(true)
    const optionValues = select.findAll('option').map((o) => o.element.value)
    expect(optionValues).toContain('claude-sonnet-4-6')
    expect(optionValues).toContain('ollama:gemma4:e4b')
    // requires_setup=true 的模型不應出現
    expect(optionValues).not.toContain('gpt-4o')
  })

  it('變更下拉即呼叫 setActiveModel', async () => {
    const wrapper = await mountLlmTab()
    const select = wrapper.find('[data-testid="active-model-select"]')
    await select.setValue('ollama:gemma4:e4b')
    await flushPromises()
    expect(setActiveModel).toHaveBeenCalledWith('ollama:gemma4:e4b')
  })
})

describe('AdminPage — 系統別管理', () => {
  it('取消確認時不送出刪除請求，確認後才刪除', async () => {
    vi.mocked(listSystemCategories).mockResolvedValueOnce([{ id: 'cat1', name: '會員', created_at: '2026-01-01' }])
    vi.mocked(confirmAction).mockResolvedValueOnce(false).mockResolvedValueOnce(true)
    const wrapper = mount(AdminPage)
    await flushPromises()
    await wrapper.findAll('.tab-btn')[1].trigger('click')
    const remove = wrapper.get('td.actions .btn-danger')
    await remove.trigger('click')
    await flushPromises()
    expect(confirmAction).toHaveBeenCalledOnce()
    expect(deleteSystemCategory).not.toHaveBeenCalled()
    await remove.trigger('click')
    await flushPromises()
    expect(deleteSystemCategory).toHaveBeenCalledWith('cat1')
    expect(wrapper.find('td.actions').exists()).toBe(false)
  })
})
