<template>
  <section aria-label="品質趨勢">
    <div class="section-heading">
      <h2>案例通過率</h2>
      <div class="inline-actions">
        <select v-model="source" aria-label="執行來源">
          <option value="all">全部來源</option><option value="checklist">清單</option><option value="trial">試跑</option>
        </select>
        <select v-model="days" aria-label="分析期間">
          <option v-for="n in [7, 30, 90]" :key="n" :value="n">近 {{ n }} 天</option>
        </select>
        <button class="btn-secondary" :disabled="loading" @click="load">更新分析</button>
      </div>
    </div>
    <p v-if="loading" role="status" class="muted">正在統計案例結果…</p>
    <p v-else-if="error" role="alert" class="error-text">{{ error }}</p>
    <p v-else-if="!total" class="empty-state">這段期間沒有已結束的案例結果。</p>
    <template v-else-if="report">
      <figure>
        <figcaption>
          <strong>{{ rate(passed, total) }}</strong>
          <span>通過 {{ passed }} / {{ total }} 次</span>
          <span class="legend pass">通過</span><span class="legend fail">未通過</span>
          <span class="muted">依 UTC 日期統計，空白日無紀錄</span>
        </figcaption>
        <div class="bars" aria-label="每日通過率">
          <button v-for="d in report.trend" :key="d.date" :disabled="!d.total"
            :aria-pressed="selected?.date === d.date" :aria-label="describe(d)" :title="describe(d)"
            @focus="selected = d" @mouseenter="selected = d" @click="selected = d">
            <span v-if="d.total" class="bar"><i :style="{ height: rate(d.passed, d.total) }" /></span>
          </button>
        </div>
        <div class="axis muted"><span>{{ report.trend[0].date }}</span><span>{{ report.trend[report.trend.length - 1].date }}</span></div>
        <p aria-live="polite">{{ selected ? describe(selected) : '' }}</p>
      </figure>
      <h2>結果反覆變動的案例</h2>
      <p class="muted">同一案例版本與執行環境至少執行 3 次，通過與未通過之間切換至少 2 次。依切換次數列出前 20 組。</p>
      <table v-if="report.unstable.length" class="data-table responsive-table">
        <thead><tr><th>案例</th><th>版本</th><th>執行環境</th><th>通過次數</th><th>通過率</th><th>切換次數</th></tr></thead>
        <tbody>
          <tr v-for="r in report.unstable" :key="[r.id, r.case_version, r.runner_environment_id].join('/')">
            <td data-label="案例">
              <span v-if="r.is_deleted">{{ r.case_number }}（已刪除）</span>
              <RouterLink v-else :to="'/cases/' + r.id">{{ r.case_number }} · {{ r.name }}</RouterLink>
            </td>
            <td data-label="版本">v{{ r.case_version }}</td>
            <td data-label="執行環境">{{ r.environment || r.runner_environment_id || '未記錄' }}</td>
            <td data-label="通過次數">{{ r.passed }} / {{ r.total }}</td>
            <td data-label="通過率">{{ rate(r.passed, r.total) }}</td>
            <td data-label="切換次數">{{ r.changes }}</td>
          </tr>
        </tbody>
      </table>
      <p v-else class="empty-state">沒有符合條件的案例。</p>
    </template>
  </section>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import apiClient from '../services/apiClient'

interface Counts { total: number; passed: number }
interface Day extends Counts { date: string; errors: number; average_ms: number | null }
interface Unstable extends Counts {
  id: string; case_number: string; name: string; is_deleted: boolean; case_version: number
  runner_environment_id: string | null; environment: string | null; changes: number
}
const report = ref<{ trend: Day[]; unstable: Unstable[] }>()
const days = ref(30)
const source = ref('all')
const loading = ref(false)
const error = ref('')
const selected = ref<Day>()
const total = computed(() => report.value?.trend.reduce((sum, d) => sum + d.total, 0) ?? 0)
const passed = computed(() => report.value?.trend.reduce((sum, d) => sum + d.passed, 0) ?? 0)
const rate = (n: number, count: number) => (100 * n / count).toFixed(1) + '%'
function describe(d: Day) {
  if (!d.total) return d.date + ' 無紀錄'
  return [d.date, '通過 ' + rate(d.passed, d.total), d.total + ' 次',
    '失敗 ' + (d.total - d.passed - d.errors), '錯誤 ' + d.errors,
    d.average_ms == null ? '無耗時資料' : '平均 ' + d.average_ms + ' ms'].join(' · ')
}

let request = 0
async function load() {
  const current = ++request
  loading.value = true
  error.value = ''
  try {
    const { data } = await apiClient.get('/admin/quality', { params: { days: days.value, source: source.value } })
    if (current !== request) return
    report.value = data
    selected.value = report.value?.trend.filter(d => d.total).pop()
  } catch {
    if (current === request) error.value = '載入失敗，請點選「更新分析」重試。'
  } finally {
    if (current === request) loading.value = false
  }
}
watch([days, source], load, { immediate: true })
</script>

<style scoped>
.section-heading, .inline-actions, figcaption { display: flex; align-items: center; flex-wrap: wrap; gap: 12px; }
.section-heading, .axis { justify-content: space-between; }
figure { margin: 16px 0 28px; padding: 20px; border: 1px solid var(--line); background: var(--paper); border-radius: var(--radius-lg); }
strong { font-size: var(--fs-24); }
.legend::before { content: ''; display: inline-block; width: 10px; height: 10px; margin-right: 5px; border-radius: 2px; }
.pass::before, .bar i { background: var(--pass); }
.fail::before, .bar { background: var(--fail); }
.bars { height: 145px; display: flex; align-items: stretch; margin: 20px 0 6px; background: repeating-linear-gradient(to top, var(--line) 0 1px, transparent 1px 25%); }
.bars button { flex: 1; min-width: 0; border: 0; padding: 0; display: flex; justify-content: center; background: transparent; border-radius: 0; }
.bars button[aria-pressed=true] { background: var(--brand-soft); outline: 1px solid var(--brand); }
.bar { width: 76%; max-width: 48px; display: flex; align-items: end; }
.bar i { width: 100%; }
.axis { display: flex; font-size: var(--fs-12); margin-bottom: 12px; }
p.muted { margin: 8px 0 14px; }
</style>
