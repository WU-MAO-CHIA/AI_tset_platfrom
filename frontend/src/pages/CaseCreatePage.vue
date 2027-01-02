<template>
  <div class="page">
    <h1>建立測試案例</h1>

    <!-- Tab 導覽 -->
    <div class="tabs case-tabs">
      <button
        class="tab-btn"
        :class="{ active: activeTab === 'basic' }"
        @click="activeTab = 'basic'"
      >
        基本資訊
      </button>
      <button
        class="tab-btn"
        :class="{ active: activeTab === 'steps' }"
        @click="activeTab = 'steps'"
      >
        測試步驟
      </button>
    </div>

    <!-- Tab 1：基本資訊 -->
    <div v-show="activeTab === 'basic'" class="tab-content">
      <TestCaseForm
        ref="formRef"
        :has-draft-script="!!rfCode"
        :main-steps="mainSteps"
        :selected-model="selectedModel"
        @update:main-steps="mainSteps = $event"
        @rf-buffered="onBuffered"
        @saved="onSaved"
        @trial-run="onTrialRun"
      />
    </div>

    <!-- Tab 2：測試步驟（左：AI Chat，右：RF 預覽） -->
    <div v-show="activeTab === 'steps'" class="tab-content">
      <ScriptWorkspace>
        <template #chat>
          <AIChatPanel
            :selected-model="selectedModel"
            :rf-code-context="uploadedRfCode ?? (rfCode || null)"
            @rf-updated="rfCode = $event"
          />
        </template>
        <template #script>
          <RFCodePreview
            :main-steps="mainSteps"
            :selected-model="selectedModel"
            :rf-code-override="rfCode || uploadedRfCode || undefined"
            :chat-mode="true"
            @script-applied="applyDraft"
          />
        </template>
      </ScriptWorkspace>
      <div class="tab2-save-bar">
        <span v-if="uploadedRfCode && rfCode && uploadedRfCode !== rfCode" class="muted">儲存時會使用上傳的腳本。若要改用預覽內容，請先在「編輯腳本」中套用。</span>
        <span v-if="saveRfError" class="error">{{ saveRfError }}</span>
        <button class="btn-save-tab2 btn-primary" :disabled="savingRf" @click="saveFromTab2">
          {{ savingRf ? '儲存中...' : '儲存案例' }}
        </button>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, onMounted, nextTick } from 'vue'
import { useRouter } from 'vue-router'
import apiClient from '../services/apiClient'
import { caseApi } from '../services/caseApi'
import TestCaseForm from '../components/TestCaseForm/index.vue'
import ScriptWorkspace from '../components/ScriptWorkspace.vue'
import AIChatPanel from '../components/AIChatPanel/index.vue'
import RFCodePreview from '../components/RFCodePreview/index.vue'

const router = useRouter()
const activeTab = ref<'basic' | 'steps'>('basic')
const mainSteps = ref('')
// 模型集中於 /admin 管理：建立案例頁採用全域預設模型（FR-012 / FR-027），不提供選擇器
const selectedModel = ref('')
const rfCode = ref('')
const uploadedRfCode = ref<string | null>(null)
const savedCaseId = ref('')
const savingRf = ref(false)
const saveRfError = ref('')
const formRef = ref<InstanceType<typeof TestCaseForm> | null>(null)

onMounted(async () => {
  try {
    const { data } = await apiClient.get('/llm-models')
    selectedModel.value = data.default
  } catch {
    selectedModel.value = 'claude-sonnet-4-6'
  }
})

function onBuffered(content: string | null) {
  uploadedRfCode.value = content
  if (content) rfCode.value = ''
}

function applyDraft(content: string) {
  if (uploadedRfCode.value) formRef.value?.onRfFileLoaded(content)
  else rfCode.value = content
}

async function saveFromTab2() {
  const form = formRef.value?.$el as HTMLFormElement | undefined
  if (!form) return
  // 讓瀏覽器在可見的分頁提示缺少的必填欄位。
  if (!form.checkValidity()) {
    activeTab.value = 'basic'
    await nextTick()
    form.reportValidity()
    return
  }
  form.querySelector<HTMLButtonElement>('button[type="submit"]')?.click()
}

async function onSaved(id: string) {
  savedCaseId.value = id
  // 案例已建立：把 RF 程式碼持久化後再導頁，否則 AI 生成碼會被無聲丟棄。
  // 優先順序：Tab1 明確上傳的檔案 > Tab2 AI 生成的碼。
  const pendingUpload = formRef.value?.takePendingRfCode?.() ?? null
  const codeToSave = pendingUpload || rfCode.value || ''
  if (!codeToSave.trim()) {
    router.push(`/cases/${id}`)
    return
  }
  savingRf.value = true
  saveRfError.value = ''
  try {
    await caseApi.saveRobotScript(id, codeToSave)
    router.push(`/cases/${id}`)
  } catch (e: any) {
    // 留在原頁讓使用者重試（程式碼仍保留在畫面上，不會遺失）
    saveRfError.value = `RF 程式碼儲存失敗：${e?.message || '未知錯誤'}，請重試`
  } finally {
    savingRf.value = false
  }
}

function onTrialRun(executionId: string) {
  router.push(`/executions/${executionId}`)
}
</script>

<style scoped>
h1 { margin-bottom: 16px; }

.tab2-save-bar {
  display: flex;
  flex-wrap: wrap;
  justify-content: flex-end;
  align-items: center;
  gap: 12px;
  padding: 12px 0 0;
}

.tab2-save-bar .error { color: var(--fail); font-size: 13px; }
</style>
