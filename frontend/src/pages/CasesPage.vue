<template>
  <div class="page">
    <div class="page-header">
      <h1>測試案例管理</h1>
      <RouterLink v-if="authStore.isEditor" to="/cases/new" class="btn-primary"><AppIcon name="plus" />建立案例</RouterLink>
    </div>
    <TestCaseList ref="listRef" @select="onSelect" @edit="onEdit" @delete="onDelete" />

    <AppDialog v-if="deleteConfirm" :title="`刪除案例「${deleteConfirm.name}」？`" role="alertdialog"
      :busy="deleting" @dismiss="deleteConfirm = null">
      <div v-if="affectedChecklists.length" class="warning" role="alert">
        這個案例還在以下清單中，請先從清單移除再刪除：
        <ul>
          <li v-for="cl in affectedChecklists" :key="cl.id">{{ cl.name }}</li>
        </ul>
      </div>
      <p v-else class="muted">刪除後無法復原。</p>
      <p v-if="deleteError" class="error-text" role="alert">{{ deleteError }}</p>
      <div class="modal-actions">
        <button class="btn-secondary" autofocus :disabled="deleting" @click="deleteConfirm = null">
          {{ affectedChecklists.length ? '關閉' : '取消' }}
        </button>
        <button v-if="!affectedChecklists.length" class="btn-danger" :disabled="deleting" @click="confirmDelete">
          {{ deleting ? '刪除中…' : '刪除' }}
        </button>
      </div>
    </AppDialog>
  </div>
</template>

<script setup lang="ts">
import { ref } from 'vue'
import { useRouter, RouterLink } from 'vue-router'
import AppDialog from '../components/AppDialog.vue'
import AppIcon from '../components/AppIcon.vue'
import TestCaseList from '../components/TestCaseList/index.vue'
import { caseApi, type TestCaseSummary } from '../services/caseApi'
import { useAuthStore } from '../stores/authStore'

const authStore = useAuthStore()

const router = useRouter()
const listRef = ref<InstanceType<typeof TestCaseList> | null>(null)
const deleting = ref(false)
const deleteError = ref('')
const deleteConfirm = ref<TestCaseSummary | null>(null)
const affectedChecklists = ref<Array<{ id: string; name: string }>>([])

function onSelect(c: TestCaseSummary) {
  router.push(`/cases/${c.id}`)
}

function onEdit(c: TestCaseSummary) {
  router.push(`/cases/${c.id}`)
}

function onDelete(c: TestCaseSummary) {
  deleteError.value = ''
  deleteConfirm.value = c
  affectedChecklists.value = []
}

async function confirmDelete() {
  if (!deleteConfirm.value || deleting.value) return
  deleting.value = true
  deleteError.value = ''
  try {
    await caseApi.deleteCase(deleteConfirm.value.id)
    deleteConfirm.value = null
    listRef.value?.load()
  } catch (e: any) {
    const affected = e.detail?.affected_checklists
    if (Array.isArray(affected) && affected.length) affectedChecklists.value = affected
    else deleteError.value = '無法刪除案例，請稍後再試。'
  } finally {
    deleting.value = false
  }
}
</script>

<style scoped>
.page-header { display: flex; justify-content: space-between; align-items: center; gap: 16px; margin-bottom: 24px; }
.warning { color: var(--fail); }
.warning ul { margin: 8px 0 0 20px; color: var(--ink); }
</style>
