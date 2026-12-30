<template>
  <div class="page">
    <div class="page-header page-heading">
      <div>
        <h1>管理案例</h1>
        <span class="subtitle" v-if="checklistName">{{ checklistName }}</span>
      </div>
      <div class="actions">
        <button class="btn-secondary" @click="$router.push(`/checklists/${checklistId}`)"><AppIcon name="back" :size="16" />返回清單</button>
      </div>
    </div>

    <div v-if="errorMsg" class="error-banner">{{ errorMsg }}</div>

    <!-- 已加入案例列表 -->
    <div class="section">
      <h2>已加入案例（{{ items.length }} 筆）</h2>
      <div v-if="items.length === 0" class="empty">尚無案例{{ authStore.isEditor ? '，請從下方清單選擇加入' : '' }}</div>
      <table v-else class="data-table responsive-table case-table">
        <thead>
          <tr>
            <th>#</th>
            <th>案例編號</th>
            <th>名稱</th>
            <th>備註</th>
            <th v-if="authStore.isEditor">操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="(item, idx) in items" :key="item.item_id">
            <td data-label="順序" class="idx">{{ idx + 1 }}</td>
            <td data-label="案例編號" class="muted mono">{{ item.case_number ?? '-' }}</td>
            <td class="cell-title">{{ item.name ?? '-' }}</td>
            <td data-label="備註">
              <input
                v-if="authStore.isEditor"
                class="notes-input"
                :value="item.notes ?? ''"
                placeholder="加入備註..."
                @blur="onNotesBlur(item, ($event.target as HTMLInputElement).value)"
              />
              <span v-else>{{ item.notes || '-' }}</span>
            </td>
            <td v-if="authStore.isEditor" class="cell-actions row-actions">
              <button class="btn-secondary btn-sm btn-up" aria-label="上移" @click="moveUp(idx)" :disabled="idx === 0"><AppIcon name="asc" :size="16" /></button>
              <button class="btn-secondary btn-sm btn-down" aria-label="下移" @click="moveDown(idx)" :disabled="idx === items.length - 1"><AppIcon name="desc" :size="16" /></button>
              <button class="btn-danger btn-sm btn-danger-sm" @click="onRemove(item.test_case_id)">移除</button>
            </td>
          </tr>
        </tbody>
      </table>
      <button v-if="reorderDirty && authStore.isEditor" class="btn-primary save-order-btn" @click="saveOrder">
        儲存排序
      </button>
    </div>

    <div v-if="authStore.isEditor" class="section">
      <h2>測試案例清單</h2>
      <TestCaseList>
        <template #actions="{ item }">
          <button
            type="button"
            class="btn-sm btn-add"
            :class="isAlreadyAdded(item.id) ? 'btn-secondary' : 'btn-primary'"
            :disabled="!ready || !!addingId || isAlreadyAdded(item.id)"
            @click.stop="onAdd(item)"
          >
            {{ isAlreadyAdded(item.id) ? '已加入' : addingId === item.id ? '加入中…' : '加入清單' }}
          </button>
        </template>
      </TestCaseList>
    </div>
  </div>
</template>

<script setup lang="ts">
import AppIcon from '../components/AppIcon.vue'
import { ref, onMounted } from 'vue'
import { useRoute } from 'vue-router'
import { useAuthStore } from '../stores/authStore'
import { useChecklistOverviewStore } from '../stores/checklistOverviewStore'
import {
  getChecklistCases,
  addCaseToChecklist,
  removeCaseFromChecklist,
  patchChecklistCaseItem,
  reorderChecklistCases,
  getChecklist,
  type ChecklistCaseItem,
} from '../services/checklistApi'
import TestCaseList from '../components/TestCaseList/index.vue'
import type { TestCaseSummary } from '../services/caseApi'

const authStore = useAuthStore()
const overview = useChecklistOverviewStore()
const route = useRoute()
const checklistId = route.params.id as string

const items = ref<ChecklistCaseItem[]>([])
const checklistName = ref('')
const errorMsg = ref('')
const ready = ref(false)
const addingId = ref('')
const reorderDirty = ref(false)

onMounted(async () => {
  try {
    const [casesData, clData] = await Promise.all([
      getChecklistCases(checklistId),
      getChecklist(checklistId),
    ])
    items.value = [...casesData.items].sort((a, b) => a.position - b.position)
    checklistName.value = clData.name
    ready.value = true
  } catch {
    errorMsg.value = '載入失敗'
  }
})

function isAlreadyAdded(caseId: string) {
  return items.value.some((item) => item.test_case_id === caseId)
}

async function onAdd(c: TestCaseSummary) {
  if (!ready.value || addingId.value || isAlreadyAdded(c.id)) return
  addingId.value = c.id
  errorMsg.value = ''
  try {
    const added = await addCaseToChecklist(checklistId, c.id)
    items.value.push({
      ...added, test_case_id: c.id, case_number: c.case_number, name: c.name, notes: null,
    })
    overview.patch(checklistId, { case_count: items.value.length })
  } catch {
    errorMsg.value = '加入失敗，請重新整理後再試'
  } finally {
    addingId.value = ''
  }
}

async function onRemove(caseId: string) {
  errorMsg.value = ''
  try {
    await removeCaseFromChecklist(checklistId, caseId)
    items.value = items.value.filter((item) => item.test_case_id !== caseId)
    overview.patch(checklistId, { case_count: items.value.length })
  } catch {
    errorMsg.value = '移除失敗'
  }
}

async function onNotesBlur(item: ChecklistCaseItem, newNotes: string) {
  if (newNotes === (item.notes ?? '')) return
  try {
    await patchChecklistCaseItem(checklistId, item.test_case_id, { notes: newNotes })
    item.notes = newNotes
  } catch {
    errorMsg.value = '備註儲存失敗'
  }
}

function moveUp(idx: number) {
  if (idx === 0) return
  const arr = [...items.value]
  ;[arr[idx - 1], arr[idx]] = [arr[idx], arr[idx - 1]]
  items.value = arr
  reorderDirty.value = true
}

function moveDown(idx: number) {
  if (idx === items.value.length - 1) return
  const arr = [...items.value]
  ;[arr[idx], arr[idx + 1]] = [arr[idx + 1], arr[idx]]
  items.value = arr
  reorderDirty.value = true
}

async function saveOrder() {
  errorMsg.value = ''
  try {
    await reorderChecklistCases(checklistId, items.value.map((i) => i.test_case_id))
    reorderDirty.value = false
    // Refresh to get updated positions
    const casesData = await getChecklistCases(checklistId)
    items.value = [...casesData.items].sort((a, b) => a.position - b.position)
  } catch {
    errorMsg.value = '排序儲存失敗'
  }
}
</script>

<style scoped>
.page-header { overflow-wrap: anywhere; }
.subtitle { color: var(--ink-muted); }
.actions { display: flex; gap: 8px; }

.section { margin-bottom: 32px; }
.section h2 { margin-bottom: 12px; }

.idx { color: var(--ink-faint); }
@media (min-width: 768px) { .idx { width: 48px; } }
.notes-input { width: 100%; min-width: 0; padding: 5px 8px; }
.row-actions { white-space: nowrap; text-align: right; }
.row-actions button + button { margin-left: 6px; }

.empty { color: var(--ink-muted); padding: 16px 0; }
.error-banner { background: var(--fail-bg); color: var(--fail); padding: 10px 16px; border-radius: var(--radius); margin-bottom: 16px; }

.save-order-btn { margin-top: 12px; }
</style>
