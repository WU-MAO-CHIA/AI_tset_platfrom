<template>
  <div class="page dashboard">
    <header class="page-heading">
      <h1>監控儀表板</h1>
      <div v-if="!quality" class="inline-actions">
        <span class="muted">
          <template v-if="data">上次更新 <time class="mono" :datetime="data.generated_at" :title="data.timezone">{{ clock }}</time> · </template>
          每 {{ REFRESH_SEC }} 秒更新
        </span>
        <button class="btn-secondary" data-testid="btn-refresh" :disabled="loading" @click="load">
          <AppIcon name="refresh" :size="16" />重新整理
        </button>
      </div>
    </header>
    <div class="tabs case-tabs" role="group" aria-label="監控項目">
      <button class="tab-btn" :class="{ active: !quality }" :aria-pressed="!quality" @click="quality = false; load()">即時監控</button>
      <button class="tab-btn" :class="{ active: quality }" :aria-pressed="quality" @click="quality = true">品質趨勢</button>
    </div>
    <QualityTrends v-if="quality" />
    <template v-else>
    <p v-if="errorMsg" class="error-text" role="alert" data-testid="dashboard-error">{{ errorMsg }}，將於下次更新時重試。</p>
    <p v-if="!data && loading" class="muted" role="status">正在載入執行佇列與排程…</p>

    <template v-if="data">
      <section v-for="key in queues" :key="key">
        <div class="section-heading">
          <h2 :data-testid="`stat-${key}`">{{ key === 'running' ? '執行中' : '排隊中' }}<span class="section-count">{{ data.counts[key] }}</span></h2>
          <span v-if="key === 'running'" class="muted">最多同時執行 {{ data.max_concurrent }} 項</span>
        </div>
        <table v-if="data[key].length" class="data-table responsive-table" :data-testid="`table-${key}`">
          <thead>
            <tr>
              <th>項目</th><th>來源</th>
              <th>{{ key === 'running' ? '開始時間' : '排入時間' }}</th>
              <th>{{ key === 'running' ? '案例進度' : '排隊順位' }}</th><th>狀態</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="(row, index) in data[key]" :key="row.id">
              <td class="cell-title"><RouterLink :to="`/executions/${row.id}`">{{ targetLabel(row) }}</RouterLink></td>
              <td data-label="來源">{{ triggerLabel(row) }}</td>
              <td :data-label="key === 'running' ? '開始時間' : '排入時間'">
                <span class="mono">{{ time(key === 'running' ? row.started_at : row.queued_at) }}</span>
              </td>
              <td v-if="key === 'running'" data-label="案例進度">
                <div class="progress">
                  <progress v-if="row.total_count" :max="row.total_count" :value="row.passed_count + row.failed_count" aria-label="已執行案例" />
                  <span class="mono">{{ row.passed_count + row.failed_count }} / {{ row.total_count || '–' }}</span>
                </div>
              </td>
              <td v-else data-label="排隊順位"><span class="mono">#{{ index + 1 }}</span></td>
              <td data-label="狀態"><StatusBadge :status="row.status" /></td>
            </tr>
          </tbody>
        </table>
        <p v-else class="empty-state">{{ key === 'running' ? '目前沒有執行中的項目' : '目前沒有排隊中的項目' }}</p>
      </section>

      <section>
        <div class="section-heading">
          <h2 data-testid="stat-schedules">已啟用排程<span class="section-count">{{ data.counts.schedules_enabled }} / {{ data.counts.schedules_total }}</span></h2>
          <RouterLink class="inline-actions" to="/schedules">管理排程<AppIcon name="arrow" :size="16" /></RouterLink>
        </div>
        <table v-if="data.schedules.length" class="data-table responsive-table" data-testid="table-schedules">
          <thead><tr><th>排程名稱</th><th>清單</th><th>頻率</th><th>下次執行</th><th>上次結果</th></tr></thead>
          <tbody>
            <tr v-for="row in data.schedules" :key="row.id">
              <td class="cell-title">{{ row.name }}</td>
              <td data-label="清單"><RouterLink :to="`/checklists/${row.checklist_id}`">{{ row.checklist_name ?? row.checklist_id }}</RouterLink></td>
              <td data-label="頻率">{{ describeFrequency(row) }}</td>
              <td data-label="下次執行"><span class="mono" :title="row.timezone">{{ formatScheduleTime(row.next_run_at, row.timezone) }}</span></td>
              <td data-label="上次結果">
                <details v-if="row.last_skip_reason"><summary>已略過</summary>{{ row.last_skip_reason }}</details>
                <RouterLink v-else-if="row.last_execution_id" :to="`/results/${row.last_execution_id}`">
                  <StatusBadge :status="row.last_execution_status" />
                </RouterLink>
                <span v-else class="muted">未執行</span>
              </td>
            </tr>
          </tbody>
        </table>
        <p v-else class="empty-state">目前沒有啟用的排程</p>
      </section>
    </template>
    </template>
  </div>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { useIntervalFn } from '@vueuse/core'
import AppIcon from '../components/AppIcon.vue'
import QualityTrends from '../components/QualityTrends.vue'
import StatusBadge from '../components/StatusBadge/index.vue'
import { getDashboard, type Dashboard, type DashboardExecution } from '../services/dashboardApi'
import { describeFrequency, formatScheduleTime, triggerLabel } from '../utils/scheduleFormat'

const REFRESH_SEC = 5
const quality = ref(false)

const data = ref<Dashboard | null>(null)
const loading = ref(false)
const errorMsg = ref('')

async function load() {
  if (loading.value || quality.value) return
  loading.value = true
  try {
    data.value = await getDashboard()
    errorMsg.value = ''
  } catch {
    errorMsg.value = '無法載入儀表板資料'
  } finally {
    loading.value = false
  }
}

useIntervalFn(load, REFRESH_SEC * 1000, { immediateCallback: true })


const queues = ['running', 'pending'] as const
const clock = computed(() => data.value && new Date(data.value.generated_at).toLocaleTimeString('zh-TW', {
  timeZone: data.value.timezone, hour12: false,
}))

function time(iso: string | null): string {
  return formatScheduleTime(iso, data.value?.timezone ?? 'Asia/Taipei')
}

function targetLabel(row: DashboardExecution): string {
  const name = row.target_name ?? row.checklist_id ?? row.source_case_id ?? row.id
  return row.execution_type === 'trial_run' ? `試跑：${name}` : name
}
</script>

<style scoped>
section { margin-top: 32px; }
.inline-actions, .section-heading .muted { font-size: 13px; }
a { text-decoration: none; }
a:hover { text-decoration: underline; }
.empty-state { padding: 18px 0; border-block: 1px solid var(--line); }
summary { cursor: pointer; }
.progress { display: flex; align-items: center; gap: 10px; white-space: nowrap; }
progress { flex: 1; width: 80px; min-width: 32px; height: 6px; appearance: none; border: 0; border-radius: 4px; overflow: hidden; background: var(--line); }
progress::-webkit-progress-bar { background: var(--line); }
progress::-webkit-progress-value { background: var(--brand); }
progress::-moz-progress-bar { background: var(--brand); }
@media (min-width: 768px) {
  table { table-layout: fixed; }
  th:first-child { width: 27%; }
  th:nth-child(3), th:nth-child(4) { width: 22%; }
  th:last-child { width: 112px; }
}
@media (min-width: 768px) and (max-width: 1150px) {
  th:first-child { width: 23%; }
  th:last-child { width: 92px; }
  .data-table :is(th, td) { padding-inline: 10px; }
}
@media (max-width: 767px) {
  .page-heading .inline-actions { flex: 1 1 100%; justify-content: space-between; }
}
</style>
