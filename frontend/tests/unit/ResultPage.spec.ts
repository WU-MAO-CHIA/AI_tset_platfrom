import { describe, it, expect, vi, beforeEach } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { useExecutionStore } from '../../src/stores/executionStore'
import ResultPage from '../../src/pages/ResultPage.vue'
import * as executionApiModule from '../../src/services/executionApi'

vi.mock('../../src/services/executionApi', () => ({
  getExecution: vi.fn(),
  getExecutionResults: vi.fn(),
  exportReport: vi.fn(),
  getRfReportStatus: vi.fn(),
  getRfReportHtml: vi.fn(),
  streamExecution: vi.fn(),
  isTerminalEvent: (data: any) =>
    ['execution_completed', 'execution_error', 'execution_interrupted', 'execution_cancelled'].includes(data?.event),
}))

vi.mock('vue-router', () => ({
  useRoute: () => ({ params: { id: 'exec-1' } }),
  useRouter: () => ({ push: vi.fn() }),
}))

const EXECUTION = {
  id: 'exec-1', status: 'failed', checklist_id: null, source_case_id: 'case-1',
  parallel_mode: false, max_workers: 1, passed_count: 0, failed_count: 1, total_count: 1,
}

const ITEMS = [
  {
    id: 'cr-1', test_case_id: 'case-1', case_number: 'MMA-001', case_name: 'MMA登入',
    status: 'skipped', elapsed_ms: 0,
    failure_message: '尚無 RF 程式碼（請先透過 AI 對話生成或上傳）', media: [],
  },
]

describe('ResultPage', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    vi.mocked(executionApiModule.getRfReportHtml).mockResolvedValue('<h1>Robot Report</h1>')
    setActivePinia(createPinia())
  })

  it('shows streamed results synchronously while the report is still loading', async () => {
    const store = useExecutionStore()
    store.startExecution(EXECUTION.id)
    store.handleSSEEvent({ event: 'execution_completed', execution: EXECUTION, items: ITEMS })
    vi.mocked(executionApiModule.getRfReportStatus).mockResolvedValue({ available: true })
    const wrapper = mount(ResultPage)
    expect(wrapper.get('.case-results').text()).toContain('MMA-001')
    expect(wrapper.get('[role="status"]').text()).toContain('正在載入 RF')
    expect(executionApiModule.getExecution).not.toHaveBeenCalled()
    expect(executionApiModule.getExecutionResults).not.toHaveBeenCalled()
    expect(store.finalRecord).toBeNull()
    await flushPromises()
    expect(wrapper.find('iframe').exists()).toBe(true)
  })

  it.each([
    ['MMA-001/report.html', false],
    ['report.html', true],
  ] as const)('fetches confirmed report %s without a separate status check', async (path, parallel) => {
    const store = useExecutionStore()
    store.startExecution(EXECUTION.id)
    store.handleSSEEvent({
      event: 'execution_completed',
      execution: { ...EXECUTION, source_case_id: null, checklist_id: 'cl-1', parallel_mode: parallel, first_report_path: path },
      items: ITEMS,
    })
    const wrapper = mount(ResultPage)
    await flushPromises()
    expect(executionApiModule.getRfReportHtml).toHaveBeenCalledWith('exec-1', path)
    expect(wrapper.get('iframe').attributes('srcdoc')).toContain('Robot Report')
    expect(executionApiModule.getRfReportStatus).not.toHaveBeenCalled()
  })

  it('ignores an unexpected report path and checks the selected case instead', async () => {
    const store = useExecutionStore()
    store.startExecution(EXECUTION.id)
    store.handleSSEEvent({
      event: 'execution_completed',
      execution: { ...EXECUTION, source_case_id: null, first_report_path: 'OTHER/report.html' },
      items: ITEMS,
    })
    vi.mocked(executionApiModule.getRfReportStatus).mockResolvedValue({ available: false })
    const wrapper = mount(ResultPage)
    await flushPromises()
    expect(executionApiModule.getRfReportStatus).toHaveBeenCalledWith('exec-1', 'MMA-001/report.html')
    expect(wrapper.find('iframe').exists()).toBe(false)
  })

  it('never shows results belonging to another execution', async () => {
    const store = useExecutionStore()
    store.startExecution('other')
    store.handleSSEEvent({ event: 'execution_completed', execution: { ...EXECUTION, id: 'other' }, items: ITEMS })
    mockTerminal()
    vi.mocked(executionApiModule.getRfReportStatus).mockResolvedValue({ available: false })
    const wrapper = mount(ResultPage)
    expect(wrapper.find('.case-results').exists()).toBe(false)
    expect(executionApiModule.getExecution).toHaveBeenCalledWith('exec-1')
    expect(executionApiModule.getExecutionResults).toHaveBeenCalledWith('exec-1')
    await flushPromises()
    expect(wrapper.get('.case-results').text()).toContain('MMA-001')
  })

  it('篩選異常案例，快速切換報告時只顯示最後所選案例的原因', async () => {
    const items = [
      ...ITEMS,
      { ...ITEMS[0], id: 'cr-2', case_number: 'MMA-002', status: 'passed', failure_message: null },
      { ...ITEMS[0], id: 'cr-3', case_number: 'MMA-003', status: 'failed', failure_message: '查詢逾時' },
    ]
    vi.mocked(executionApiModule.getExecution).mockResolvedValue({ ...EXECUTION, source_case_id: null, checklist_id: 'cl-1' })
    vi.mocked(executionApiModule.getExecutionResults).mockResolvedValue({ items, total: 3 })
    const check = vi.mocked(executionApiModule.getRfReportStatus)
    check.mockResolvedValue({ available: false })
    const wrapper = mount(ResultPage)
    await flushPromises()
    await wrapper.get('input[type=checkbox]').setValue(true)
    expect(wrapper.get('tbody').text()).not.toContain('MMA-002')
    expect(wrapper.findAll('tbody tr')).toHaveLength(2)
    let resolveEarlier!: (value: { available: boolean }) => void
    check.mockImplementationOnce(() => new Promise(resolve => { resolveEarlier = resolve }))
    await wrapper.get('select').setValue('MMA-002')
    await wrapper.get('select').setValue('MMA-003')
    resolveEarlier({ available: true })
    await flushPromises()
    expect(wrapper.get('[data-testid=rf-report-missing]').text()).toContain('查詢逾時')
    expect(wrapper.find('iframe').exists()).toBe(false)
  })

  function mockTerminal(status = 'failed') {
    vi.mocked(executionApiModule.getExecution).mockResolvedValue({ ...EXECUTION, status } as any)
    vi.mocked(executionApiModule.getExecutionResults).mockResolvedValue({ items: ITEMS, total: 1 } as any)
  }

  it('renders case results with failure message', async () => {
    mockTerminal()
    vi.mocked(executionApiModule.getRfReportStatus).mockResolvedValue({ available: false } as any)

    const wrapper = mount(ResultPage)
    await flushPromises()

    const table = wrapper.find('[data-testid="case-results"]')
    expect(table.exists()).toBe(true)
    expect(table.text()).toContain('MMA-001')
    expect(table.text()).toContain('尚無 RF 程式碼')
    expect(executionApiModule.streamExecution).not.toHaveBeenCalled()
  })

  it('shows friendly placeholder instead of iframing a missing report', async () => {
    mockTerminal()
    vi.mocked(executionApiModule.getRfReportStatus).mockResolvedValue({ available: false } as any)

    const wrapper = mount(ResultPage)
    await flushPromises()

    expect(wrapper.find('iframe.rf-iframe').exists()).toBe(false)
    const placeholder = wrapper.find('[data-testid="rf-report-missing"]')
    expect(placeholder.exists()).toBe(true)
    expect(placeholder.text()).toContain('尚無 RF 測試報告')
    expect(placeholder.text()).toContain('尚無 RF 程式碼')
  })

  it('renders iframe when report is available', async () => {
    mockTerminal()
    vi.mocked(executionApiModule.getRfReportStatus).mockResolvedValue({ available: true } as any)

    const wrapper = mount(ResultPage)
    await flushPromises()

    const iframe = wrapper.find('iframe.rf-iframe')
    expect(iframe.exists()).toBe(true)
    expect(iframe.attributes('src')).toBeUndefined()
    expect(iframe.attributes('srcdoc')).toContain('Robot Report')
    expect(iframe.attributes('sandbox')).toBe('allow-scripts allow-popups allow-popups-to-escape-sandbox')
    expect(wrapper.find('[data-testid="rf-report-missing"]').exists()).toBe(false)
  })

  it('falls back to root report.html for parallel checklist executions', async () => {
    vi.mocked(executionApiModule.getExecution).mockResolvedValue({
      ...EXECUTION,
      source_case_id: null,
      checklist_id: 'cl-1',
      parallel_mode: true,
      max_workers: 2,
      status: 'completed',
    } as any)
    vi.mocked(executionApiModule.getExecutionResults).mockResolvedValue({ items: ITEMS, total: 1 } as any)
    vi.mocked(executionApiModule.getRfReportStatus)
      .mockResolvedValueOnce({ available: false } as any)
      .mockResolvedValueOnce({ available: true } as any)

    const wrapper = mount(ResultPage)
    await flushPromises()

    expect(executionApiModule.getRfReportStatus).toHaveBeenNthCalledWith(1, 'exec-1', 'MMA-001/report.html')
    expect(executionApiModule.getRfReportStatus).toHaveBeenNthCalledWith(2, 'exec-1', 'report.html')
    const iframe = wrapper.find('iframe.rf-iframe')
    expect(iframe.exists()).toBe(true)
    expect(executionApiModule.getRfReportHtml).toHaveBeenCalledWith('exec-1', 'report.html')
    expect(iframe.attributes('srcdoc')).toContain('Robot Report')
  })

  it('keeps results visible when a confirmed report becomes unavailable', async () => {
    mockTerminal()
    vi.mocked(executionApiModule.getRfReportStatus).mockResolvedValue({ available: true })
    vi.mocked(executionApiModule.getRfReportHtml).mockRejectedValueOnce(new Error('report expired'))
    const wrapper = mount(ResultPage)
    await flushPromises()
    expect(wrapper.find('iframe').exists()).toBe(false)
    expect(wrapper.get('.case-results').text()).toContain('MMA-001')
    expect(wrapper.get('[data-testid=rf-report-missing]').text()).toContain('無法載入報告')
  })

  it('treats a cancelled execution as finished and explains why', async () => {
    mockTerminal('cancelled')
    vi.mocked(executionApiModule.getRfReportStatus).mockResolvedValue({ available: false } as any)

    const wrapper = mount(ResultPage)
    await flushPromises()

    expect(wrapper.find('[data-testid="cancelled-notice"]').exists()).toBe(true)
    expect(wrapper.text()).toContain('已取消')
    expect(executionApiModule.streamExecution).not.toHaveBeenCalled()
  })

  it('treats an interrupted execution as finished and explains why', async () => {
    mockTerminal('interrupted')
    vi.mocked(executionApiModule.getRfReportStatus).mockResolvedValue({ available: false } as any)

    const wrapper = mount(ResultPage)
    await flushPromises()

    expect(wrapper.find('[data-testid="interrupted-notice"]').exists()).toBe(true)
    expect(wrapper.text()).toContain('已中斷')
    expect(executionApiModule.streamExecution).not.toHaveBeenCalled()
    expect(executionApiModule.getRfReportStatus).toHaveBeenCalled()
  })

  it.each(['error', 'cancelled'])('does not subscribe to SSE for a %s execution', async (status) => {
    mockTerminal(status)
    vi.mocked(executionApiModule.getRfReportStatus).mockResolvedValue({ available: false } as any)

    mount(ResultPage)
    await flushPromises()

    expect(executionApiModule.streamExecution).not.toHaveBeenCalled()
  })

  it('refetches when a running execution is interrupted', async () => {
    vi.mocked(executionApiModule.getExecution)
      .mockResolvedValueOnce({ ...EXECUTION, status: 'running' } as any)
      .mockResolvedValueOnce({ ...EXECUTION, status: 'interrupted' } as any)
    vi.mocked(executionApiModule.getExecutionResults).mockResolvedValue({ items: ITEMS, total: 1 } as any)
    vi.mocked(executionApiModule.getRfReportStatus).mockResolvedValue({ available: false } as any)
    let onEvent: ((data: unknown) => void) | undefined
    vi.mocked(executionApiModule.streamExecution).mockImplementation((_id, cb) => {
      onEvent = cb
      return { close: vi.fn() } as any
    })

    const wrapper = mount(ResultPage)
    await flushPromises()
    expect(executionApiModule.streamExecution).toHaveBeenCalledTimes(1)

    onEvent?.({ event: 'execution_interrupted', status: 'interrupted' })
    await flushPromises()

    expect(executionApiModule.getExecution).toHaveBeenCalledTimes(2)
    expect(wrapper.find('[data-testid="interrupted-notice"]').exists()).toBe(true)
  })
})
