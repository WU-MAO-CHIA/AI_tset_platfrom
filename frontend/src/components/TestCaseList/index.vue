<template>
  <div class="case-list">
    <ListToolbar v-model="filters.keyword" label="搜尋案例名稱或編號" :total="failed || loading ? undefined : total"
      @update:model-value="search">
      <select v-model="filters.system_category" aria-label="系統別" @change="search">
        <option value="">全部系統別</option>
        <option v-for="cat in categories" :key="cat" :value="cat">{{ cat }}</option>
      </select>
    </ListToolbar>

    <table v-if="!failed && cases.length" class="data-table responsive-table case-table" :aria-busy="loading">
      <thead>
        <tr>
          <SortHeader v-for="(label, key) in columns" :key="key" :active="sortBy === key"
            :order="order" @sort="toggleSort(key)">{{ label }}</SortHeader>
          <th v-if="authStore.isEditor" class="actions-heading">操作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="c in cases" :key="c.id" @click="$emit('select', c)" :class="{ clickable: !$slots.actions }">
          <td data-label="編號" class="case-number">{{ c.case_number }}</td>
          <td class="cell-title">
            <span v-if="$slots.actions">{{ c.name }}</span>
            <RouterLink v-else :to="`/cases/${c.id}`" @click.stop>{{ c.name }}</RouterLink>
          </td>
          <td data-label="系統別">{{ c.system_category || '-' }}</td>
          <td class="version" data-label="版本">v{{ c.version }}</td>
          <td data-label="更新時間" class="muted">{{ formatDate(c.updated_at) }}</td>
          <td v-if="authStore.isEditor" class="cell-actions row-actions">
            <slot name="actions" :item="c">
              <button class="edit" :aria-label="`編輯 ${c.name}`" title="編輯" @click.stop="$emit('edit', c)">
                <AppIcon name="edit" :size="17" />
              </button>
              <button class="remove" :aria-label="`刪除 ${c.name}`" title="刪除" @click.stop="$emit('delete', c)">
                <AppIcon name="trash" :size="17" />
              </button>
            </slot>
          </td>
        </tr>
      </tbody>
    </table>

    <ListPlaceholder v-else subject="測試案例" :loading="loading" :failed="failed"
      :filtered="!!(filters.keyword || filters.system_category)" @retry="load" @reset="resetFilters">
      {{ authStore.isEditor ? '選擇「建立案例」來新增第一個測試案例。' : '建立後的案例會顯示在這裡。' }}
    </ListPlaceholder>

    <div class="pagination" v-if="!failed && total > pageSize">
      <button :disabled="loading || page <= 1" @click="page--; load()">上一頁</button>
      <span>第 {{ page }} 頁 / 共 {{ Math.ceil(total / pageSize) }} 頁</span>
      <button :disabled="loading || page * pageSize >= total" @click="page++; load()">下一頁</button>
    </div>
  </div>
</template>

<script setup lang="ts">
defineOptions({ name: 'TestCaseList' })

import { ref, reactive, onMounted } from 'vue'
import { caseApi, type TestCaseSummary } from '../../services/caseApi'
import { formatDate } from '../../utils/format'
import { useAuthStore } from '../../stores/authStore'

import { usePagedList } from '../../composables/usePagedList'
import ListToolbar from '../ListToolbar.vue'
import ListPlaceholder from '../ListPlaceholder.vue'
import SortHeader from '../SortHeader.vue'
import AppIcon from '../AppIcon.vue'

const authStore = useAuthStore()

defineEmits<{
  (e: 'select', c: TestCaseSummary): void
  (e: 'edit', c: TestCaseSummary): void
  (e: 'delete', c: TestCaseSummary): void
}>()

const columns = {
  case_number: '編號', name: '名稱', system_category: '系統別', version: '版本', updated_at: '更新時間',
}
const categories = ref<string[]>([])
const filters = reactive({ keyword: '', system_category: '' })
const { items: cases, total, page, pageSize, sortBy, order, loading, failed, load, search, toggleSort } =
  usePagedList(async query => (await caseApi.listCases({
    ...query,
    keyword: filters.keyword.trim() || undefined,
    system_category: filters.system_category || undefined,
  })).data)

function resetFilters() {
  filters.keyword = ''
  filters.system_category = ''
  page.value = 1
  load()
}

onMounted(async () => {
  try {
    const res = await caseApi.listCategories()
    categories.value = res.data.items
  } catch {
    // silently ignore; filter will have no categories
  }
})

defineExpose({ load })
</script>

<style scoped>
.case-table td.muted { overflow-wrap: normal; }
.case-number, .version { font-family: var(--font-mono); font-size: 0.8125rem; color: var(--ink-muted); }
.actions-heading, .row-actions { text-align: center; white-space: nowrap; width: 1%; }
.row-actions { padding-block: 6px; }
@media (min-width: 768px) and (hover: hover) and (pointer: fine) {
  .clickable:not(:hover, :focus-within) .row-actions button { opacity: 0; }
}
.row-actions button {
  padding: 0;
  width: 36px;
  height: 36px;
  display: inline-grid;
  place-items: center;
  border: none;
  color: var(--ink-muted);
  background: transparent;
}
.edit:hover, .edit:focus-visible { color: var(--brand-strong); background: var(--paper); }
.remove:hover, .remove:focus-visible { color: var(--fail); background: var(--fail-bg); }

@media (max-width: 767px) {
  .row-actions { width: auto; border-top: 1px solid var(--line); margin-top: 8px; padding-bottom: 0; }
  .row-actions button { width: 44px; height: 44px; background: var(--surface); }
  .case-number::before, .version::before { font-family: var(--font-sans); }
}
</style>
