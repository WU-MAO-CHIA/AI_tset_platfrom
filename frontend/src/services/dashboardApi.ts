import apiClient from './apiClient'
import type { Schedule } from './scheduleApi'

export interface DashboardExecution {
  id: string
  execution_type: string
  status: string
  // 清單執行為清單名稱，試跑為案例名稱
  target_name: string | null
  checklist_id: string | null
  source_case_id: string | null
  schedule_id: string | null
  schedule_name: string | null
  priority: number
  queued_at: string | null
  started_at: string | null
  heartbeat_at: string | null
  passed_count: number
  failed_count: number
  total_count: number
}

export interface Dashboard {
  generated_at: string
  timezone: string
  max_concurrent: number
  counts: { running: number; pending: number; schedules_enabled: number; schedules_total: number }
  running: DashboardExecution[]
  // 依 worker 領取順序
  pending: DashboardExecution[]
  // 已啟用排程，依下次執行時間
  schedules: Schedule[]
}

export const getDashboard = (): Promise<Dashboard> =>
  apiClient.get('/admin/dashboard').then((r) => r.data)

export interface CancelQueueResult {
  cancelled_ids: string[]
  skipped_ids: string[]
}

export const cancelQueuedExecutions = (executionIds: string[]): Promise<CancelQueueResult> =>
  apiClient.post('/admin/dashboard/queue/cancel', { execution_ids: executionIds }).then((r) => r.data)

export interface QualityDashboard {
  days: number
  checked_cases: number
  estimated_manual_hours: number
  trend: Array<{ date: string; passed: number; failed: number; checklist_runs: number; failed_runs: number;
                pass_rate: number | null; average_duration_ms: number | null }>
  flaky_candidates: Array<{ case_id: string; case_number: string; case_name: string; case_version: number;
                            script_sha256: string; runner_name: string | null; samples: number; flips: number; flip_rate: number }>
}

export async function getQualityDashboard(days: number, manualMinutes: number): Promise<QualityDashboard> {
  const { data } = await apiClient.get<QualityDashboard>('/admin/dashboard/quality', {
    params: { days, manual_minutes: manualMinutes },
  })
  return data
}
