<template>
  <section>
    <form class="filters" @submit.prevent="load">
      <label>期間<select v-model.number="days"><option :value="7">7 天</option><option :value="30">30 天</option><option :value="90">90 天</option></select></label>
      <label>每案例預估人工分鐘<input v-model.number="minutes" type="number" min="0" max="240" step="0.5" required /></label>
      <button type="submit" :disabled="loading">更新趨勢</button>
    </form>
    <p v-if="loading" role="status">讀取品質趨勢…</p>
    <p v-if="error" role="alert">{{ error }}</p>
    <template v-if="data">
      <dl class="summary">
        <div><dt>案例判定數</dt><dd>{{ data.checked_cases }}</dd></div>
        <div><dt>整體通過率</dt><dd>{{ overallRate }}</dd></div>
        <div><dt>預估可替代人工工時</dt><dd>{{ data.estimated_manual_hours }} 小時</dd></div>
      </dl>
      <h3>每日案例通過率</h3>
      <div class="chart-scroll" v-if="data.checked_cases">
        <div class="chart" role="img" :aria-label="`近 ${data.days} 天每日通過率，完整數值見下表`">
          <div v-for="day in data.trend" :key="day.date" class="chart-day" :title="`${day.date} · ${day.pass_rate ?? '無案例'}${day.pass_rate === null ? '' : '%'}`">
            <span class="bar" :style="{ height: (day.pass_rate ?? 0) + '%' }" />
            <span class="date">{{ day.date.slice(5) }}</span>
          </div>
        </div>
      </div>
      <p v-if="!runDays.length">此期間沒有完成至終態的清單執行。</p>
      <table v-else>
        <thead><tr><th>日期</th><th>清單執行</th><th>未通過清單</th><th>案例通過／未通過</th><th>通過率</th><th>平均耗時</th></tr></thead>
        <tbody>
          <tr v-for="day in runDays" :key="day.date">
            <td>{{ day.date }}</td><td>{{ day.checklist_runs }}</td><td>{{ day.failed_runs }}</td>
            <td>{{ day.passed }} / {{ day.failed }}</td><td>{{ day.pass_rate === null ? '—' : `${day.pass_rate}%` }}</td>
            <td>{{ day.average_duration_ms === null ? '—' : `${(day.average_duration_ms / 1000).toFixed(2)} 秒` }}</td>
          </tr>
        </tbody>
      </table>
      <h3>不穩定案例候選</h3>
      <p>同一腳本版本與 Runner 的相鄰兩次有效結果發生通過與失敗切換時，會列入候選。</p>
      <p v-if="!data.flaky_candidates.length">此期間沒有符合條件的案例。</p>
      <table v-else>
        <thead><tr><th>案例</th><th>版本</th><th>Runner</th><th>執行樣本</th><th>切換次數</th><th>切換率</th></tr></thead>
        <tbody>
          <tr v-for="(item, index) in data.flaky_candidates" :key="`${item.case_id}-${item.script_sha256}-${index}`">
            <td><RouterLink :to="`/cases/${item.case_id}`">{{ item.case_number }} · {{ item.case_name }}</RouterLink></td>
            <td>{{ item.case_version }} · <code>{{ item.script_sha256.slice(0, 8) }}</code></td>
            <td>{{ item.runner_name || '—' }}</td><td>{{ item.samples }}</td><td>{{ item.flips }}</td><td>{{ item.flip_rate }}%</td>
          </tr>
        </tbody>
      </table>
      <p>工時以有效判定數乘以每案例預估人工分鐘計算。</p>
    </template>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { getQualityDashboard, type QualityDashboard } from '../services/dashboardApi'

const days = ref(30)
const minutes = ref(0)
const data = ref<QualityDashboard | null>(null)
const loading = ref(false)
const error = ref('')
const runDays = computed(() => data.value?.trend.filter(day => day.checklist_runs > 0).slice().reverse() ?? [])
const overallRate = computed(() => {
  if (!data.value?.checked_cases) return '—'
  const passed = data.value.trend.reduce((total, day) => total + day.passed, 0)
  return `${(passed * 100 / data.value.checked_cases).toFixed(1)}%`
})

async function load() {
  loading.value = true
  error.value = ''
  try {
    data.value = await getQualityDashboard(days.value, minutes.value)
  } catch {
    error.value = '無法載入品質趨勢'
  } finally {
    loading.value = false
  }
}

onMounted(load)
</script>

<style scoped>
.filters, .summary { display: flex; flex-wrap: wrap; align-items: end; gap: .75rem 1.5rem; margin: 1rem 0; }
.filters label { display: grid; gap: .35rem; }
.summary dd { margin: .25rem 0 0; font-size: 1.4rem; font-weight: 600; }
.chart-scroll { overflow-x: auto; padding-bottom: 1.5rem; }
.chart { display: flex; gap: .35rem; min-width: max-content; height: 7rem; border-bottom: 1px solid var(--border, #ddd); }
.chart-day { position: relative; display: flex; align-items: end; width: 2.4rem; }
.bar { display: block; width: 100%; min-height: 1px; background: #25655b; }
.date { position: absolute; top: 100%; left: 0; font-size: .7rem; }
table { width: 100%; border-collapse: collapse; margin: .8rem 0; text-align: left; }
td, th { padding: .5rem; border-bottom: 1px solid var(--border, #ddd); }
</style>
