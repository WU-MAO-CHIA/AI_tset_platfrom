<template>
  <div class="result-page">
    <div class="page-header">
      <h1>執行結果</h1>
      <div class="header-actions">
        <button class="btn-secondary" @click="goBack">返回</button>
        <button class="btn-primary" :disabled="!execution" @click="handleExportReport">匯出報告</button>
      </div>
    </div>
    <div v-if="loading" class="loading">正在取得執行結果…</div>

    <div v-else-if="fetchError" class="fetch-error">
      <p>{{ fetchError }}</p>
      <button class="btn-secondary" @click="fetchResults">重試</button>
    </div>

    <template v-else>
      <div v-if="execution" class="execution-summary">
        <span>執行 ID：{{ execution.id }}</span>
        <span>狀態：{{ executionStatusLabel(execution.status) }}</span>
        <span v-if="execution.schedule_id" data-testid="schedule-trigger">{{ triggerLabel(execution) }}</span>
        <span>通過：{{ execution.passed_count }}</span>
        <span>失敗：{{ execution.failed_count }}</span>
      </div>

      <p v-if="streamMessage" role="status">{{ streamMessage }}</p>

      <div v-if="execution?.status === 'interrupted'" class="interrupted-notice" data-testid="interrupted-notice">
        執行因服務重啟而中斷，以下為中斷前已完成的案例結果。
      </div>

      <div v-if="execution?.status === 'cancelled'" class="interrupted-notice" data-testid="cancelled-notice">
        此執行已取消。
      </div>

      <div v-if="caseResults.length" class="case-results" data-testid="case-results">
        <h2>案例結果</h2>
        <table class="results-table">
          <thead><tr><th>案例編號</th><th>名稱</th><th>執行環境</th><th>狀態</th><th>耗時(ms)</th><th>失敗訊息</th></tr></thead>
          <tbody>
            <tr v-for="cr in caseResults" :key="cr.id" :class="`row-${cr.status}`">
              <td>{{ cr.case_number }}</td>
              <td>
                {{ cr.case_name }}
                <details v-if="cr.data_iterations?.length">
                  <summary>{{ cr.data_iterations.length }} 筆動態測資</summary>
                  <ul>
                    <li v-for="row in cr.data_iterations" :key="row.row_number">
                      第 {{ row.row_number }} 筆 · {{ statusLabel(row.status) }} · {{ row.elapsed_ms }} ms
                      <a v-if="row.report_path" :href="iterationReportUrl(row.report_path)" target="_blank" rel="noopener">報告</a>
                    </li>
                  </ul>
                </details>
              </td>
              <td data-testid="result-env">{{ cr.runner_environment_name || '-' }}</td>
              <td>{{ statusLabel(cr.status) }}</td>
              <td>{{ cr.elapsed_ms ?? '-' }}</td>
              <td class="failure-msg">{{ cr.failure_message || '-' }}</td>
            </tr>
          </tbody>
        </table>
      </div>

      <div class="rf-report-tab">
        <template v-if="execution && isFinished(execution.status)">
          <!-- checklist 多案例時顯示案例選擇器 -->
          <div v-if="!execution.source_case_id && caseResults.length > 1" class="case-selector">
            <label>選擇案例：</label>
            <select v-model="selectedReportCase" @change="checkReportAvailable">
              <option v-for="cr in caseResults" :key="cr.case_number" :value="cr.case_number">
                {{ cr.case_number }} — {{ cr.case_name }}
              </option>
            </select>
          </div>
          <iframe
            v-if="reportAvailable"
            :key="`report-${reportPath}`"
            :src="`/api/v1/executions/${executionId}/rf-report/${reportPath}`"
            class="rf-iframe"
            title="RF 測試報告"
            sandbox="allow-scripts allow-popups allow-popups-to-escape-sandbox"
          />
          <div v-else-if="checkingReport" class="rf-report-placeholder" role="status">正在載入 RF 測試報告…</div>
          <div v-else class="rf-report-placeholder" data-testid="rf-report-missing">
            尚無 RF 測試報告{{ missingReason ? `：${missingReason}` : '' }}
          </div>
        </template>
        <div v-else class="rf-report-placeholder">
          執行進行中，報告生成後可查閱
        </div>
      </div>
    </template>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { getExecution, getExecutionResults, exportReport, getRfReportStatus, isTerminalEvent, streamExecution, type ExecutionRecord, type CaseResultItem } from '../services/executionApi'
import { useExecutionStore } from '../stores/executionStore'
import { triggerLabel } from '../utils/scheduleFormat'

const route = useRoute()
const router = useRouter()

const store = useExecutionStore()
const checkingReport = ref(false)
const loading = ref(true)
const fetchError = ref<string | null>(null)
const streamMessage = ref<string | null>(null)
const execution = ref<ExecutionRecord | null>(null)
const caseResults = ref<CaseResultItem[]>([])
const selectedReportCase = ref<string>('')
const reportAvailable = ref(false)
const reportPath = ref<string>('report.html')
const missingReason = ref('')

// trial run → 報告在根目錄；checklist → 報告在 {case_number}/ 子目錄
const rfReportPrefix = computed(() => {
  if (execution.value?.source_case_id) return ''
  const cn = selectedReportCase.value || caseResults.value[0]?.case_number || ''
  return cn ? `${cn}/` : ''
})

const executionId = computed(() => route.params.id as string)

function iterationReportUrl(path: string): string {
  const filename = path.split('/').map(encodeURIComponent).join('/')
  return `/api/v1/executions/${encodeURIComponent(executionId.value)}/rf-report/${filename}`
}

let evtSource: EventSource | null = null

let requestId = 0
let reportRequest = 0

function showSnapshot(data: unknown): boolean {
  const { execution: record, items } = data as { execution?: ExecutionRecord; items?: CaseResultItem[] }
  if (!record || record.id !== executionId.value || !isFinished(record.status) || !Array.isArray(items)) return false
  execution.value = record
  caseResults.value = items
  loading.value = false
  const path = record.first_report_path
  if (path && (path === rfReportPrefix.value + 'report.html' || (record.parallel_mode && path === 'report.html'))) {
    reportPath.value = path
    reportAvailable.value = true
  } else {
    void checkReportAvailable()
  }
  return true
}

async function fetchResults() {
  const id = executionId.value
  const request = ++requestId
  loading.value = !execution.value
  fetchError.value = null
  try {
    const [record, data] = await Promise.all([getExecution(id), getExecutionResults(id)])
    if (request !== requestId) return
    execution.value = record
    caseResults.value = data.items
    if (isFinished(record.status)) {
      void checkReportAvailable()
    } else if (!evtSource) {
      evtSource = streamExecution(id, (data) => {
        if (request !== requestId) return
        const event = data as { event?: string; message?: string }
        if (event.event === 'stream_error') {
          streamMessage.value = event.message ?? null
        } else if (event.event === 'stream_reconnected') {
          streamMessage.value = null
        } else if (isTerminalEvent(data)) {
          streamMessage.value = null
          evtSource = null
          if (!showSnapshot(data)) void fetchResults()
        }
      }, true)
    }
  } catch (e: any) {
    if (request === requestId && e.message !== 'Unauthorized') {
      fetchError.value = e.message || '載入失敗'
    }
  } finally {
    if (request === requestId) loading.value = false
  }
}

// 不會再變動的執行狀態（與後端 TERMINAL_STATUSES 一致）
const FINISHED_STATUSES = ['completed', 'failed', 'error', 'interrupted', 'cancelled']

function isFinished(status: string): boolean {
  return FINISHED_STATUSES.includes(status)
}

function executionStatusLabel(status: string): string {
  switch (status) {
    case 'pending': return '排隊中'
    case 'running': return '執行中'
    case 'completed': return '完成'
    case 'failed': return '失敗'
    case 'error': return '錯誤'
    case 'interrupted': return '已中斷'
    case 'cancelled': return '已取消'
    default: return status
  }
}

function statusLabel(status: string): string {
  switch (status) {
    case 'passed': return '通過'
    case 'failed': return '失敗'
    case 'skipped': return '略過（無 RF 程式碼）'
    case 'error': return '錯誤'
    case 'timeout': return '逾時'
    default: return status
  }
}

async function checkReportAvailable() {
  const request = ++reportRequest
  checkingReport.value = true
  reportAvailable.value = false
  missingReason.value = ''
  const primary = `${rfReportPrefix.value}report.html`
  try {
    const res = await getRfReportStatus(executionId.value, primary)
    if (request !== reportRequest) return
    if (res.available) {
      reportPath.value = primary
      reportAvailable.value = true
      return
    }
    if (execution.value?.parallel_mode && primary !== 'report.html') {
      const rootRes = await getRfReportStatus(executionId.value, 'report.html')
      if (request !== reportRequest) return
      if (rootRes.available) {
        reportPath.value = 'report.html'
        reportAvailable.value = true
        return
      }
    }
  } catch {
    if (request !== reportRequest) return
  } finally {
    if (request === reportRequest) checkingReport.value = false
  }
  if (!reportAvailable.value) {
    // 優先顯示第一個失敗案例的原因，否則給通用說明
    const failed = caseResults.value.find((cr) => cr.failure_message)
    missingReason.value = failed?.failure_message || '報告尚未生成'
  }
}

function goBack() {
  if (execution.value?.checklist_id) {
    router.push(`/checklists/${execution.value.checklist_id}`)
  } else if (execution.value?.source_case_id) {
    router.push(`/cases/${execution.value.source_case_id}`)
  } else {
    router.push('/checklists')
  }
}

async function handleExportReport() {
  if (execution.value) {
    await exportReport(execution.value.id)
  }
}

watch(executionId, (id, _, onCleanup) => {
  if (!id) return
  execution.value = null
  caseResults.value = []
  selectedReportCase.value = ''
  reportAvailable.value = false
  streamMessage.value = null
  fetchError.value = null
  // 完成事件已附帶這次執行的結果，首次繪製直接顯示，再獨立載入報告。
  if (showSnapshot({ execution: store.finalRecord, items: store.caseResults })) {
    store.reset()
  } else {
    void fetchResults()
  }
  onCleanup(() => {
    requestId++
    reportRequest++
    evtSource?.close()
    evtSource = null
  })
}, { immediate: true })
</script>

<style scoped>
.result-page {
  padding: 24px;
  max-width: 1200px;
  margin: 0 auto;
}
.page-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 16px;
}
.header-actions {
  display: flex;
  gap: 8px;
}
.execution-summary {
  display: flex;
  gap: 24px;
  padding: 12px 16px;
  background: #f5f5f5;
  border-radius: 6px;
  margin-bottom: 16px;
  font-size: 14px;
  color: #555;
}
.rf-report-tab {
  display: flex;
  flex-direction: column;
}
.case-results { margin-bottom: 16px; }
.case-results h2 { font-size: 16px; margin-bottom: 8px; }
.results-table { width: 100%; border-collapse: collapse; font-size: 14px; }
.results-table th, .results-table td { padding: 8px; border-bottom: 1px solid #eee; text-align: left; }
.results-table th { background: #f5f5f5; }
.row-failed td, .row-error td { color: #b91c1c; }
.row-passed td:first-child { color: #047857; }
.failure-msg { max-width: 420px; word-break: break-word; white-space: pre-wrap; }
.rf-iframe {
  width: 100%;
  height: 80vh;
  border: 1px solid #e0e0e0;
  border-radius: 4px;
}
.case-selector {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 12px;
  font-size: 14px;
  color: #555;
}
.case-selector select {
  padding: 4px 8px;
  border: 1px solid #ccc;
  border-radius: 4px;
  font-size: 14px;
}
.rf-report-placeholder {
  padding: 40px;
  text-align: center;
  color: #888;
  background: #fafafa;
  border: 1px dashed #ccc;
  border-radius: 6px;
}
.btn-primary {
  padding: 8px 16px;
  background: #1976d2;
  color: white;
  border: none;
  border-radius: 4px;
  cursor: pointer;
}
.interrupted-notice {
  margin-bottom: 16px;
  padding: 10px 14px;
  border-radius: 6px;
  background: #fff4e5;
  color: #8a5300;
}
.fetch-error {
  padding: 40px;
  text-align: center;
  color: #dc2626;
}
.fetch-error button {
  margin-top: 12px;
}
.btn-secondary {
  padding: 8px 16px;
  background: #fff;
  color: #555;
  border: 1px solid #ccc;
  border-radius: 4px;
  cursor: pointer;
}
</style>
