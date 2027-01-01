import apiClient from './apiClient'

export interface ExecutionRecord {
  id: string
  status: string
  checklist_id: string | null
  source_case_id: string | null
  parallel_mode: boolean
  max_workers: number
  passed_count: number
  failed_count: number
  total_count: number
  schedule_id?: string | null
  schedule_name?: string | null
  // SSE 完成事件可附帶已確認存在的首份報告。
  first_report_path?: string
}

export interface CaseResultItem {
  id: string
  test_case_id: string
  case_number: string
  case_name: string
  data_iterations?: Array<{ row_number: number; status: string; elapsed_ms: number; report_path: string | null }> | null
  status: string
  elapsed_ms: number | null
  failure_message: string | null
  // 執行當下實際使用的環境（spec 005），舊的結果沒有
  runner_environment_name?: string | null
  media: Array<{ media_type: string; file_path: string | null; step_index: number | null }>
}

export async function executeChecklist(
  checklistId: string,
  // linux_environment_id / windows_environment_id：這次把整批網頁 / 桌面案例改送到指定環境（spec 005）
  options: {
    parallel_mode: boolean
    max_workers: number
    linux_environment_id?: string | null
    windows_environment_id?: string | null
  }
): Promise<{ execution_id: string; stream_url: string }> {
  const res = await apiClient.post(`/checklists/${checklistId}/execute`, options)
  return res.data
}

export async function getExecution(executionId: string): Promise<ExecutionRecord> {
  const res = await apiClient.get<ExecutionRecord>(`/executions/${executionId}`)
  return res.data
}

// 只能取消排隊中（pending）的執行；已開始執行會回 409
export async function cancelExecution(executionId: string): Promise<ExecutionRecord> {
  const res = await apiClient.post<ExecutionRecord>(`/executions/${executionId}/cancel`)
  return res.data
}

export async function getExecutionResults(
  executionId: string
): Promise<{ items: CaseResultItem[]; total: number }> {
  const res = await apiClient.get(`/executions/${executionId}/results`)
  return res.data
}

// 由已登入的主頁取回 HTML，避免隔離的 iframe 導覽時遺失 Cloud 入口 Cookie。
// 僅供 sandboxed srcdoc 顯示，不可插入主頁 DOM。
export async function getRfReportHtml(executionId: string, filename: string, fragment = ''): Promise<string> {
  const parts = filename.split('/')
  if (parts.some(part => !part || part === '.' || part === '..')
    || !['report.html', 'log.html'].includes(parts[parts.length - 1])
    || (fragment && !/^#[\w-]+$/.test(fragment))) {
    throw new Error('無效的報告路徑')
  }
  const path = parts.map(encodeURIComponent).join('/')
  const endpoint = `/executions/${encodeURIComponent(executionId)}/rf-report/${path}`
  const res = await apiClient.get<string>(endpoint, { responseType: 'text', headers: { Accept: 'text/html' } })
  if (!/^text\/html(?:;|$)/i.test(String(res.headers['content-type'])) || !res.data.trim()) {
    throw new Error('無法讀取 RF 報告')
  }
  // srcdoc 保留圖片等相對路徑。RF 也會在測試列上註冊 onclick，必須在捕獲階段接手。
  const base = new URL('.', new URL(apiClient.getUri({ url: endpoint }), location.origin))
  const navigation = `<base href="${base.href}" target="_blank">
    <script>
      ${fragment ? `location.hash = '${fragment}'` : ''}
      document.addEventListener('click', function (event) {
        const link = event.target.closest('a[href]') ||
          event.target.closest('tr[onclick]')?.querySelector('a[href^="log.html#"]')
        if (!link) return
        const href = link.getAttribute('href')
        if (href.startsWith('#')) {
          event.preventDefault()
          location.hash = href
        } else if (/^(?:\\.\\/)?(?:log|report)\\.html(?:#[\\w-]+)?$/.test(href)) {
          event.preventDefault()
          event.stopPropagation()
          parent.postMessage({ type: 'rf-navigate', file: href.split('/').pop() }, ${JSON.stringify(location.origin)})
        }
      }, true)
    </script>`
  return /<head\b[^>]*>/i.test(res.data)
    ? res.data.replace(/<head\b[^>]*>/i, head => head + navigation)
    : navigation + res.data
}

export async function getRfReportStatus(
  executionId: string,
  filename: string
): Promise<{ available: boolean }> {
  const res = await apiClient.get(`/executions/${executionId}/rf-report-status`, {
    params: { filename },
  })
  return res.data
}

// 收到這些事件代表執行已結束，串流不會再有新事件
const TERMINAL_EVENTS = ['execution_completed', 'execution_error', 'execution_interrupted', 'execution_cancelled']

export function isTerminalEvent(data: unknown): boolean {
  const event = (data as { event?: string } | null)?.event
  return !!event && TERMINAL_EVENTS.includes(event)
}

export function streamExecution(executionId: string, onEvent: (data: unknown) => void, includeResults = false): EventSource {
  // Token is now sent via HttpOnly cookie, no need to pass in URL
  const query = includeResults ? '?include_results=true' : ''
  const evtSource = new EventSource(`/api/v1/executions/${executionId}/stream${query}`, {
    withCredentials: true
  })
  let reconnecting = false
  let ended = false
  const closedState =
    typeof EventSource !== 'undefined' && typeof EventSource.CLOSED === 'number' ? EventSource.CLOSED : 2

  evtSource.onopen = () => {
    if (reconnecting) {
      reconnecting = false
      onEvent({ event: 'stream_reconnected' })
    }
  }

  evtSource.onmessage = (e) => {
    try {
      const data = JSON.parse(e.data)
      onEvent(data)
      if (isTerminalEvent(data)) {
        ended = true
        evtSource.close()
      }
    } catch {
      // ignore parse errors
    }
  }
  evtSource.onerror = () => {
    if (ended) return
    if (evtSource.readyState === closedState) {
      ended = true
      onEvent({ event: 'stream_error', retrying: false, message: '即時連線已中斷，請重新整理以取得最新狀態。' })
    } else if (!reconnecting) {
      // 保留原 EventSource，讓瀏覽器攜帶 Last-Event-ID 自動重連。
      reconnecting = true
      onEvent({ event: 'stream_error', retrying: true, message: '即時連線中斷，正在重連。' })
    }
  }
  return evtSource
}

export async function exportReport(executionId: string): Promise<void> {
  const res = await apiClient.get(`/executions/${executionId}/export`, {
    responseType: 'blob',
  })
  const url = URL.createObjectURL(new Blob([res.data], { type: 'text/html' }))
  const a = document.createElement('a')
  a.href = url
  a.download = `report-${executionId}.html`
  document.body.appendChild(a)
  a.click()
  document.body.removeChild(a)
  URL.revokeObjectURL(url)
}
