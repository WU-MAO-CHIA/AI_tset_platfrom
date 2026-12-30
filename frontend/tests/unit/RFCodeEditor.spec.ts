import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { enableAutoUnmount, mount } from '@vue/test-utils'
import RFCodeEditor from '@/components/RFCodeEditor/index.vue'
import { editor } from '../__mocks__/monaco-editor'

enableAutoUnmount(afterEach)

function observeVisibility() {
  let notify!: (entries: { isIntersecting: boolean }[]) => void
  const disconnect = vi.fn()
  vi.stubGlobal('IntersectionObserver', class {
    constructor(cb: typeof notify) { notify = cb }
    observe() {}
    disconnect = disconnect
  })
  return { disconnect, show: (visible: boolean) => notify([{ isIntersecting: visible }]) }
}

describe('RFCodeEditor', () => {
  beforeEach(() => vi.clearAllMocks())
  afterEach(() => vi.unstubAllGlobals())

  it('隱藏分頁不建立編輯器，首次顯示才使用最新腳本', async () => {
    const { show, disconnect } = observeVisibility()
    const wrapper = mount(RFCodeEditor, { props: { modelValue: 'old', readOnly: true } })
    expect(wrapper.get('[data-testid="rf-editor"]').exists()).toBe(true)
    show(false)
    await vi.dynamicImportSettled()
    expect(editor.create).not.toHaveBeenCalled()
    await wrapper.setProps({ modelValue: 'new' })
    show(true)
    show(true)
    await vi.dynamicImportSettled()
    expect(disconnect).toHaveBeenCalled()
    expect(editor.create).toHaveBeenCalledOnce()
    expect(editor.create).toHaveBeenCalledWith(wrapper.element, expect.objectContaining({
      value: 'new', readOnly: true, language: 'robotframework', theme: 'platform-dark',
    }))
    expect(editor.create.mock.results[0].value.focus).not.toHaveBeenCalled()
  })

  it('預覽未顯示就離開時會解除觀察', async () => {
    const { disconnect, show } = observeVisibility()
    const wrapper = mount(RFCodeEditor, { props: { modelValue: 'draft', readOnly: true } })
    wrapper.unmount()
    expect(disconnect).toHaveBeenCalledOnce()
    show(true)
    await vi.dynamicImportSettled()
    expect(editor.create).not.toHaveBeenCalled()
  })

  it('初始化失敗後保留目前草稿供重試', async () => {
    const log = vi.spyOn(console, 'error').mockImplementation(() => {})
    try {
      editor.create.mockImplementationOnce(() => { throw new Error('initialization failed') })
      const wrapper = mount(RFCodeEditor, { props: { modelValue: 'draft' } })
      await vi.dynamicImportSettled()
      expect(wrapper.get('[role="alert"]').text()).toContain('無法載入編輯器')
      await wrapper.setProps({ modelValue: 'latest draft' })
      await wrapper.get('button').trigger('click')
      await vi.dynamicImportSettled()
      expect(editor.create).toHaveBeenLastCalledWith(wrapper.element, expect.objectContaining({ value: 'latest draft' }))
      expect(wrapper.find('[role="alert"]').exists()).toBe(false)
    } finally {
      log.mockRestore()
    }
  })

  it('編輯模式立即載入，保留焦點、雙向同步與唯讀切換', async () => {
    observeVisibility()
    const wrapper = mount(RFCodeEditor, { props: { modelValue: 'initial' } })
    await vi.dynamicImportSettled()
    const instance = editor.create.mock.results[0].value
    expect(instance.focus).toHaveBeenCalledOnce()
    await wrapper.setProps({ modelValue: 'updated', readOnly: true })
    expect(instance.setValue).toHaveBeenCalledWith('updated')
    expect(instance.updateOptions).toHaveBeenCalledWith({ readOnly: true })
    await wrapper.setProps({ readOnly: false })
    instance.getValue.mockReturnValue('edited')
    instance.onDidChangeModelContent.mock.calls[0][0]()
    expect(wrapper.emitted('update:modelValue')).toEqual([['edited']])
    wrapper.unmount()
    expect(instance.dispose).toHaveBeenCalledOnce()
  })

  it('載入途中關閉時，不在已卸載的容器建立實例', async () => {
    const wrapper = mount(RFCodeEditor, { props: { modelValue: 'draft' } })
    wrapper.unmount()
    await vi.dynamicImportSettled()
    expect(editor.create).not.toHaveBeenCalled()
  })

  it('保留行內差異比較，關閉時釋放兩份模型', async () => {
    const wrapper = mount(RFCodeEditor, { props: { modelValue: 'after', original: 'before', readOnly: true } })
    await vi.dynamicImportSettled()
    expect(editor.createDiffEditor).toHaveBeenCalledWith(wrapper.element, expect.objectContaining({
      readOnly: true, renderSideBySide: false, ignoreTrimWhitespace: false, theme: 'platform-dark',
    }))
    const instance = editor.createDiffEditor.mock.results[0].value
    const { original, modified } = instance.getModel()
    expect(original.value).toBe('before')
    expect(modified.value).toBe('after')
    wrapper.unmount()
    expect(instance.dispose).toHaveBeenCalledOnce()
    expect(original.dispose).toHaveBeenCalledOnce()
    expect(modified.dispose).toHaveBeenCalledOnce()
  })
})
