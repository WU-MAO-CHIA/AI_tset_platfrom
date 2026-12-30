<template>
  <div class="page">
    <div class="page-header">
      <h1>測試清單</h1>
      <button v-if="authStore.isEditor" class="btn-primary" @click="createError = ''; showCreate = true"><AppIcon name="plus" />建立清單</button>
    </div>

    <ListToolbar v-model="keyword" label="搜尋清單名稱" :total="loading || failed ? undefined : total"
      @update:model-value="search" />

    <p v-if="failed && checklists.length" role="alert" class="inline-actions error-text">
      更新失敗，目前顯示上次的清單。
      <button class="btn-secondary btn-sm" @click="load">重試</button>
    </p>
    <ListPlaceholder v-if="!checklists.length" subject="測試清單" :loading="loading" :failed="failed"
      :filtered="!!keyword" @retry="load" @reset="resetFilters">
      {{ authStore.isEditor ? '按「建立清單」把案例組成一份可執行的清單。' : '建立後的清單會顯示在這裡。' }}
    </ListPlaceholder>
    <table v-else :aria-busy="loading" class="data-table responsive-table checklist-table">
      <thead>
        <tr>
          <SortHeader :active="sortBy === 'name'" :order="order" @sort="toggleSort('name')">清單名稱</SortHeader>
          <th class="num">案例數</th>
          <th>最近 10 次</th>
          <th>上次執行</th>
          <SortHeader :active="sortBy === 'created_at'" :order="order" @sort="toggleSort('created_at')">建立時間</SortHeader>
          <SortHeader :active="sortBy === 'status'" :order="order" @sort="toggleSort('status')">狀態</SortHeader>
        </tr>
      </thead>
      <tbody>
        <tr
          v-for="cl in checklists"
          :key="cl.id"
          data-testid="checklist-row"
          class="clickable"
          @click="$router.push(`/checklists/${cl.id}`)"
        >
          <td class="cl-name cell-title">
            <RouterLink :to="`/checklists/${cl.id}`" @click.stop>{{ cl.name }}</RouterLink>
            <span class="created-by">{{ cl.created_by }} 建立</span>
          </td>
          <td data-label="案例數" class="num">{{ cl.case_count ?? '-' }}</td>
          <td data-label="最近 10 次"><RunStrip :runs="cl.recent_runs ?? []" /></td>
          <td data-label="上次執行" class="muted">{{ lastRunText(cl) }}</td>
          <td data-label="建立時間" class="muted">{{ formatDate(cl.created_at) }}</td>
          <td data-label="狀態">
            <StatusBadge v-bind="latestBadge(cl)" />
          </td>
        </tr>
      </tbody>
    </table>

    <div class="pagination" v-if="total > pageSize">
      <button :disabled="loading || page <= 1" @click="page--; load()">上一頁</button>
      <span>第 {{ page }} 頁 / 共 {{ Math.ceil(total / pageSize) }} 頁</span>
      <button :disabled="loading || page * pageSize >= total" @click="page++; load()">下一頁</button>
    </div>

    <AppDialog v-if="showCreate" title="建立測試清單" :busy="creating" @dismiss="showCreate = false">
      <label for="new-checklist-name">清單名稱</label>
      <input id="new-checklist-name" v-model="newName" placeholder="例如：每日冒煙測試"
        autofocus :disabled="creating" @keydown.enter="!$event.isComposing && handleCreate()" />
      <p v-if="createError" class="error-text" role="alert">{{ createError }}</p>
      <div class="modal-actions">
        <button class="btn-secondary" :disabled="creating" @click="showCreate = false">取消</button>
        <button class="btn-primary" :disabled="!newName.trim() || creating" @click="handleCreate">
          {{ creating ? '建立中…' : '建立' }}
        </button>
      </div>
    </AppDialog>
  </div>
</template>

<script setup lang="ts">
import { ref } from 'vue'
import { usePagedList } from '../composables/usePagedList'
import ListToolbar from '../components/ListToolbar.vue'
import ListPlaceholder from '../components/ListPlaceholder.vue'
import SortHeader from '../components/SortHeader.vue'
import AppDialog from '../components/AppDialog.vue'
import AppIcon from '../components/AppIcon.vue'
import { listChecklists, createChecklist, type Checklist } from '../services/checklistApi'
import { CHECKLIST_PAGE_SIZE, useChecklistOverviewStore } from '../stores/checklistOverviewStore'
import { useAuthStore } from '../stores/authStore'
import StatusBadge from '../components/StatusBadge/index.vue'
import RunStrip from '../components/RunStrip/index.vue'
import { formatDate, formatDateTime } from '../utils/format'

const authStore = useAuthStore()
const overview = useChecklistOverviewStore()

const keyword = ref('')
function isDefaultPage(query: { page: number; sort_by: string; order: string }) {
  return query.page === 1 && !keyword.value.trim() && query.sort_by === 'created_at' && query.order === 'desc'
}

const { items: checklists, total, page, pageSize, sortBy, order, loading, failed, load, search, toggleSort } =
  usePagedList<Checklist>(
    query => isDefaultPage(query)
      ? overview.refresh()
      : listChecklists(query.page, query.page_size, keyword.value.trim() || undefined, query.sort_by, query.order),
    { pageSize: CHECKLIST_PAGE_SIZE, cachedPage: query => isDefaultPage(query) ? overview.firstPage : undefined },
  )

const creating = ref(false)
const createError = ref('')
const showCreate = ref(false)
const newName = ref('')

function resetFilters() {
  keyword.value = ''
  page.value = 1
  load()
}

async function handleCreate() {
  if (!newName.value.trim() || creating.value) return
  creating.value = true
  createError.value = ''
  try {
    await createChecklist({ name: newName.value, case_ids: [] })
    overview.clear()
    newName.value = ''
    showCreate.value = false
    await load()
  } catch {
    createError.value = '無法建立清單，請確認名稱後再試。'
  } finally {
    creating.value = false
  }
}

// 「完成」不代表全部通過：有失敗案例時直接顯示失敗數
function latestBadge(cl: Checklist): { status: string | null | undefined; label?: string } {
  const last = cl.recent_runs?.[0]
  if (last?.status === 'completed') {
    return last.failed_count > 0
      ? { status: 'failed', label: `${last.failed_count} 個失敗` }
      : { status: 'passed' }
  }
  return { status: cl.status }
}

function lastRunText(cl: Checklist): string {
  const last = cl.recent_runs?.[0]
  if (!last) return '-'
  return formatDateTime(last.started_at ?? last.finished_at)
}
</script>

<style scoped>
.page-header { display: flex; justify-content: space-between; align-items: center; gap: 16px; margin-bottom: 24px; }

.num { text-align: right; white-space: nowrap; }
.checklist-table td.muted { overflow-wrap: normal; }
@media (min-width: 768px) and (max-width: 960px) {
  .checklist-table :is(th, td) { padding-inline: 9px; }
}
.cl-name { font-weight: 600; }
.created-by { display: block; font-weight: 400; font-size: var(--fs-12); color: var(--ink-muted); }
</style>
