<template>
  <div class="page result-page">
    <header class="page-heading">
      <div class="inline-actions">
        <h1>執行結果</h1>
        <StatusBadge v-if="execution" :status="execution.status" :failed-count="execution.failed_count" />
      </div>
      <div class="inline-actions">
        <button class="btn-secondary" @click="goBack"><AppIcon name="back" :size="16" />返回</button>
        <button class="btn-primary" :disabled="!execution || exporting" @click="handleExportReport">
          <AppIcon name="download" :size="16" />{{ exporting ? '匯出中…' : '匯出報告' }}
        </button>
      </div>
    </header>
    <p v-if="loading" role="status" class="muted">正在載入測試結果…</p>
    <div v-else-if="fetchError" class="inline-actions error-text" role="alert">
      {{ fetchError }}<button class="btn-secondary" @click="fetchResults">重試</button>
    </div>
    <template v-else-if="execution">
      <p v-if="exportError" role="alert" class="error-text">{{ exportError }}</p>
      <div class="execution-summary">
        <div class="run-meta">
          <span>執行 ID</span><span class="mono">{{ execution.id }}</span>
          <span v-if="execution.schedule_id" data-testid="schedule-trigger">{{ triggerLabel(execution) }}</span>
        </div>
        <div class="distribution">
          <div class="counts">
            <span>案例 <b>{{ execution.total_count }}</b></span>
            <span class="passed">通過 <b>{{ execution.passed_count }}</b></span>
            <span class="failed">失敗 <b>{{ execution.failed_count }}</b></span>
          </div>
          <div v-if="execution.total_count" class="bar" aria-hidden="true">
            <span class="passed" :style="{ width: execution.passed_count / execution.total_count * 100 + '%' }" />
            <span class="failed" :style="{ width: execution.failed_count / execution.total_count * 100 + '%' }" />
          </div>
        </div>
      </div>
      <p v-if="streamMessage" role="status">{{ streamMessage }}</p>

      <div v-if="execution?.status === 'interrupted'" class="interrupted-notice" data-testid="interrupted-notice">
        執行因服務重啟而中斷，以下為中斷前已完成的案例結果。
      </div>

      <div v-if="execution?.status === 'cancelled'" class="interrupted-notice" data-testid="cancelled-notice">
        此執行已取消。
      </div>

      <section class="case-results" data-testid="case-results">
        <div class="section-heading">
          <h2>案例結果<span class="section-count">{{ visibleCases.length }}</span></h2>
          <label v-if="issues.length" class="inline-actions">
            <input v-model="onlyIssues" type="checkbox" />只顯示異常與略過（{{ issues.length }}）
          </label>
        </div>
        <table v-if="visibleCases.length" class="data-table responsive-table">
          <thead><tr><th>案例編號</th><th>案例名稱與訊息</th><th>執行環境</th><th>狀態</th><th class="align-end">耗時</th></tr></thead>
          <tbody>
            <tr v-for="cr in visibleCases" :key="cr.id">
              <td data-label="案例編號"><span class="mono">{{ cr.case_number }}</span></td>
              <td class="cell-title">
                <button v-if="canSelect" class="case-link" :title="`查看 ${cr.case_number} 的 RF 報告`" @click="showReport(cr.case_number)">
                  {{ cr.case_name }}
                </button>
                <span v-else>{{ cr.case_name }}</span>
                <pre v-if="cr.failure_message" class="failure-msg">{{ cr.failure_message }}</pre>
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
              <td data-label="執行環境" data-testid="result-env">{{ cr.runner_environment_name || '—' }}</td>
              <td data-label="狀態"><StatusBadge :status="cr.status" :label="statusLabel(cr.status)" /></td>
              <td data-label="耗時" class="align-end"><span class="mono">{{ cr.elapsed_ms == null ? '—' : cr.elapsed_ms.toLocaleString() + ' ms' }}</span></td>
            </tr>
          </tbody>
        </table>
        <p v-else class="muted">目前沒有案例結果。</p>
      </section>

      <section ref="reportSection" tabindex="-1">
        <div class="section-heading">
          <h2>RF 測試報告</h2>
          <select v-if="canSelect" v-model="selectedReportCase" aria-label="選擇報告案例" @change="checkReportAvailable()">
            <option v-for="cr in caseResults" :key="cr.id" :value="cr.case_number">
              {{ cr.case_number }} — {{ cr.case_name }}
            </option>
          </select>
        </div>
        <p v-if="checking" class="muted" role="status">正在載入 RF 測試報告…</p>
        <template v-else-if="isFinished(execution.status)">
          <iframe
            v-if="reportHtml"
            :srcdoc="reportHtml"
            referrerpolicy="no-referrer"
            class="rf-iframe"
            title="RF 測試報告"
            sandbox="allow-scripts allow-popups allow-popups-to-escape-sandbox"
          />
          <div v-else class="rf-report-placeholder" data-testid="rf-report-missing">
            尚無 RF 測試報告{{ missingReason ? `：${missingReason}` : '' }}
          </div>
        </template>
        <div v-else class="rf-report-placeholder">
          執行進行中，報告生成後可查閱
        </div>
      </section>
    </template>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { getExecution, getExecutionResults, exportReport, getRfReportHtml, getRfReportStatus, isTerminalEvent, streamExecution, type ExecutionRecord, type CaseResultItem } from '../services/executionApi'
import { useExecutionStore } from '../stores/executionStore'
import { triggerLabel } from '../utils/scheduleFormat'
import AppIcon from '../components/AppIcon.vue'
import StatusBadge from '../components/StatusBadge/index.vue'

const route = useRoute()
const router = useRouter()
const store = useExecutionStore()

const loading = ref(true)
const fetchError = ref<string | null>(null)
const streamMessage = ref<string | null>(null)
const execution = ref<ExecutionRecord | null>(null)
const caseResults = ref<CaseResultItem[]>([])
const selectedReportCase = ref<string>('')
const reportHtml = ref('')
const missingReason = ref('')
const checking = ref(false)
const exporting = ref(false)
const exportError = ref('')
const onlyIssues = ref(false)
const issues = computed(() => caseResults.value.filter(row => ['failed', 'error', 'timeout', 'skipped'].includes(row.status)))
const visibleCases = computed(() => onlyIssues.value ? issues.value : caseResults.value)
const reportSection = ref<HTMLElement>()
const canSelect = computed(() => execution.value && isFinished(execution.value.status)
  && !execution.value.source_case_id && caseResults.value.length > 1)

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
  selectedReportCase.value = items[0]?.case_number ?? ''
  loading.value = false
  const path = record.first_report_path
  if (path && (path === rfReportPrefix.value + 'report.html' || (record.parallel_mode && path === 'report.html'))) {
    void checkReportAvailable(path)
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
    selectedReportCase.value = data.items[0]?.case_number ?? ''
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

function showReport(caseNumber: string) {
  if (selectedReportCase.value !== caseNumber) {
    selectedReportCase.value = caseNumber
    checkReportAvailable()
  }
  reportSection.value?.focus({ preventScroll: true })
  reportSection.value?.scrollIntoView?.()
}

async function checkReportAvailable(confirmedPath?: string) {
  const request = ++reportRequest
  checking.value = true
  reportHtml.value = ''
  missingReason.value = ''
  const primary = `${rfReportPrefix.value}report.html`
  const paths = confirmedPath ? [confirmedPath]
    : execution.value?.parallel_mode && primary !== 'report.html' ? [primary, 'report.html'] : [primary]
  try {
    for (const path of paths) {
      const available = confirmedPath || (await getRfReportStatus(executionId.value, path)).available
      if (request !== reportRequest) return
      if (available) {
        const html = await getRfReportHtml(executionId.value, path)
        if (request === reportRequest) reportHtml.value = html
        return
      }
    }
    const selected = caseResults.value.find(cr => cr.case_number === selectedReportCase.value)
    missingReason.value = selected?.failure_message || '報告尚未生成'
  } catch {
    if (request === reportRequest) missingReason.value = '無法載入報告，請稍後重試'
  } finally {
    if (request === reportRequest) checking.value = false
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
  if (!execution.value || exporting.value) return
  exporting.value = true
  exportError.value = ''
  try {
    await exportReport(execution.value.id)
  } catch {
    exportError.value = '無法匯出報告，請稍後再試。'
  } finally {
    exporting.value = false
  }
}

watch(executionId, (id, _, onCleanup) => {
  if (!id) return
  checking.value = false
  onlyIssues.value = false
  exportError.value = ''
  missingReason.value = ''
  execution.value = null
  caseResults.value = []
  selectedReportCase.value = ''
  reportHtml.value = ''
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
.execution-summary {
  display: flex; align-items: center; flex-wrap: wrap; gap: 16px 32px;
  padding: 18px 0; border-block: 1px solid var(--line);
}
.run-meta { flex: 1 1 320px; display: flex; align-items: center; flex-wrap: wrap; gap: 6px 12px; color: var(--ink-muted); overflow-wrap: anywhere; }
.run-meta .mono { color: var(--ink); }
.distribution { flex: 1 1 240px; max-width: 340px; }
.counts { display: flex; justify-content: space-between; align-items: baseline; }
.counts b { font: 600 18px var(--font-mono); }
.passed { color: var(--pass); }
.failed { color: var(--fail); }
.bar { display: flex; margin-top: 8px; height: 5px; border-radius: 3px; background: var(--line); overflow: hidden; }
.bar span { background: currentColor; }
.interrupted-notice { margin-top: 16px; padding: 10px 14px; border-radius: var(--radius); background: var(--queued-bg); color: var(--queued); }
section { margin-top: 32px; }
section:focus { outline: none; }
label, summary { cursor: pointer; font-size: 13px; color: var(--ink-muted); }
input { width: 16px; height: 16px; }
.case-link { color: var(--brand-strong); padding: 0; border: none; background: none; text-align: left; overflow-wrap: anywhere; }
.case-link:hover { text-decoration: underline; text-underline-offset: 3px; }
.failure-msg { margin-top: 6px; white-space: pre-wrap; max-height: 12em; overflow: auto; color: var(--ink-muted); font: 13px/1.6 var(--font-mono); }
details { margin-top: 6px; font-size: 14px; font-weight: 400; }
ul { padding-left: 20px; line-height: 2; }
select { width: min(400px, 100%); }
.rf-iframe { width: 100%; height: 80vh; border: 1px solid var(--line); border-radius: var(--radius-lg); }
.rf-report-placeholder { padding: 24px; color: var(--ink-muted); background: var(--surface); border-radius: var(--radius); overflow-wrap: anywhere; }
@media (min-width: 768px) {
  table { table-layout: fixed; }
  th:first-child { width: 16%; }
  th:nth-child(3) { width: 17%; }
  th:nth-child(4) { width: 110px; }
  th:last-child { width: 126px; }
  .data-table :deep(.badge) { white-space: normal; }
}
@media (max-width: 767px) {
  .responsive-table td.cell-title { display: block; }
  .distribution { max-width: none; }
}
</style>
