import { describe, it, expect, vi, beforeEach } from 'vitest'
import { mount, flushPromises } from '@vue/test-utils'
import RFCodePreview from '../../src/components/RFCodePreview/index.vue'
import { caseApi } from '../../src/services/caseApi'

vi.mock('../../src/services/caseApi', () => ({
  caseApi: { saveRobotScript: vi.fn() },
}))

function preview(props: { viewOnly?: boolean; caseId?: string } = {}) {
  return mount(RFCodePreview, {
    props: { mainSteps: '', selectedModel: '', chatMode: true, rfCodeOverride: 'old', ...props },
    global: {
      stubs: {
        RFCodeEditor: { name: 'RFCodeEditor', props: ['modelValue', 'original'], template: '<div>{{ modelValue }}</div>' },
        ScriptEditorDialog: {
          props: ['error'],
          template: '<button class="apply" @click="$emit(\'apply\', \'new\')">{{ error }}</button>',
        },
      },
    },
  })
}

describe('Robot Framework 腳本編輯', () => {
  beforeEach(() => vi.resetAllMocks())

  it('唯讀檢視不提供編輯及儲存', () => {
    const wrapper = preview({ viewOnly: true })
    expect(wrapper.find('.edit').exists()).toBe(false)
    expect(wrapper.find('.btn-save').exists()).toBe(false)
  })

  it('新案例只套用草稿，建立前不呼叫儲存 API', async () => {
    const wrapper = preview()
    await wrapper.get('.edit').trigger('click')
    await wrapper.get('.apply').trigger('click')
    expect(wrapper.emitted('script-applied')).toEqual([['new']])
    expect(caseApi.saveRobotScript).not.toHaveBeenCalled()
  })

  it('儲存失敗時保留編輯器，重試成功才更新預覽', async () => {
    vi.mocked(caseApi.saveRobotScript).mockRejectedValueOnce(new Error('offline'))
    const wrapper = preview({ caseId: 'one' })
    await wrapper.get('.edit').trigger('click')
    await wrapper.get('.apply').trigger('click')
    await flushPromises()
    expect(wrapper.get('.apply').text()).toContain('儲存失敗')
    expect(wrapper.emitted('script-applied')).toBeUndefined()
    await wrapper.get('.apply').trigger('click')
    await flushPromises()
    expect(caseApi.saveRobotScript).toHaveBeenCalledWith('one', 'new')
    expect(wrapper.emitted('script-applied')).toEqual([['new']])
    expect(wrapper.find('.apply').exists()).toBe(false)
  })

  it('收到新版時會退出差異比較，並以剛才的腳本作為比較基準', async () => {
    const wrapper = preview()
    await wrapper.setProps({ rfCodeOverride: 'second' })
    await wrapper.get('.compare').trigger('click')
    expect(wrapper.getComponent({ name: 'RFCodeEditor' }).props('original')).toBe('old')
    await wrapper.setProps({ rfCodeOverride: 'third' })
    expect(wrapper.get('.compare').attributes('aria-pressed')).toBe('false')
    await wrapper.get('.compare').trigger('click')
    expect(wrapper.getComponent({ name: 'RFCodeEditor' }).props('original')).toBe('second')
  })
})
