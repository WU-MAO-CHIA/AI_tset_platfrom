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
  reconciliation?: {
    status: 'passed' | 'failed' | 'error' | 'skipped'
    message?: string
    checks: Array<{ label: string; left: string; right: string | null; matched: boolean; error: string | null }>
  } | null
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
    environment_profile_id?: string | null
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

const MAX_SSE_RETRIES = 3

export function streamExecution(executionId: string, onEvent: (data: unknown) => void): EventSource {
  // Token is now sent via HttpOnly cookie, no need to pass in URL
  const evtSource = new EventSource(`/api/v1/executions/${executionId}/stream`, {
    withCredentials: true
  })
  let consecutiveErrors = 0
  let ended = false
  const closedState =
    typeof EventSource !== 'undefined' && typeof EventSource.CLOSED === 'number' ? EventSource.CLOSED : 2

  evtSource.onmessage = (e) => {
    consecutiveErrors = 0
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
    consecutiveErrors += 1
    // EventSource 會在 readyState=CONNECTING 時自動帶 Last-Event-ID 重連；
    // 僅在永久關閉或連續多次重試失敗後才回報錯誤
    if (evtSource.readyState === closedState || consecutiveErrors >= MAX_SSE_RETRIES) {
      evtSource.close()
      onEvent({ event: 'execution_error', message: 'SSE connection failed' })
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
