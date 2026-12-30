<template>
  <div class="page" v-if="caseData">
    <div class="page-header">
      <div>
        <p class="case-number">{{ caseData.case_number }}</p>
        <h1>{{ caseData.name }}</h1>
      </div>
      <div class="actions">
        <button v-if="!editing && authStore.isEditor" class="btn-secondary" @click="startEdit">編輯</button>
        <template v-else-if="editing">
          <button class="btn-secondary btn-cancel" @click="cancelEdit">取消</button>
          <button class="btn-primary btn-save-edit" @click="saveFromPageHeader">儲存案例</button>
        </template>
        <RunnerEnvironmentSelect
          v-if="!editing && authStore.isEditor"
          v-model="trialEnvironmentId"
          :environments="environments"
          :kind="caseKind"
          placeholder="選擇試跑環境"
          data-testid="trial-env-select"
        />
        <button v-if="!editing" class="btn-primary" @click="onTrialRun" :disabled="trialRunning || !trialEnvironmentId">
          {{ trialRunning ? '試跑中...' : '立即試跑' }}
        </button>
      </div>
    </div>

    <!-- 編輯模式：Tab 分頁結構（與 CaseCreatePage 相同） -->
    <template v-if="editing">
      <div class="tabs case-tabs">
        <button
          class="tab-btn"
          :class="{ active: editTab === 'basic' }"
          @click="editTab = 'basic'"
        >
          基本資訊
        </button>
        <button
          class="tab-btn"
          :class="{ active: editTab === 'steps' }"
          @click="editTab = 'steps'"
        >
          測試步驟
        </button>
        <button
          class="tab-btn"
          :class="{ active: editTab === 'explore' }"
          @click="editTab = 'explore'"
        >
          頁面探索
        </button>
      </div>

      <!-- Tab 1：基本資訊 -->
      <div v-show="editTab === 'basic'" class="tab-content">
        <TestCaseForm
          ref="formRef"
          @script-saved="rfCode = $event"
          :case-id="caseData.id"
          :initial-data="editInitialData"
          :main-steps="mainSteps"
          :selected-model="selectedModel"
          @update:main-steps="mainSteps = $event"
          @saved="onSaved"
          @trial-run="onTrialRunFromForm"
        />

        <!-- 測試資料區塊（編輯模式） -->
        <div class="section test-data-section">
          <h2>測試資料</h2>
          <table class="test-data-table data-table responsive-table" v-if="editTestData.length > 0">
            <thead>
              <tr>
                <th>易讀名稱</th>
                <th>RF 變數</th>
                <th>預設值</th>
                <th>說明</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="(row, idx) in editTestData" :key="idx">
                <td data-label="易讀名稱">
                  <input
                    aria-label="易讀名稱"
                    v-model="row.field_name"
                    class="td-input"
                    placeholder="易讀名稱"
                    @input="onFieldNameInput(idx)"
                  />
                </td>
                <td data-label="RF 變數">
                  <input
                    aria-label="RF 變數"
                    v-model="row.rf_variable"
                    class="td-input"
                    placeholder="${易讀名稱}"
                    @input="row._rf_auto = false"
                  />
                </td>
                <td data-label="預設值">
                  <input
                    aria-label="預設值"
                    v-model="row.field_value"
                    class="td-input"
                    placeholder="預設值"
                  />
                </td>
                <td data-label="說明">
                  <input
                    aria-label="說明"
                    v-model="row.description"
                    class="td-input"
                    placeholder="說明"
                  />
                </td>
                <td class="cell-actions">
                  <button class="btn-del-row" @click="deleteTestDataRow(idx)" title="刪除此列">✕</button>
                </td>
              </tr>
            </tbody>
          </table>
          <div v-else class="empty td-empty">（無測試資料）</div>
          <button class="btn-add-row" @click="addTestDataRow">＋ 新增列</button>
        </div>
      </div>

      <!-- Tab 2：測試步驟（左：AI Chat，右：RF 預覽） -->
      <ScriptWorkspace v-show="editTab === 'steps'">
        <template #chat>
          <AIChatPanel
            :case-id="caseData.id"
            :selected-model="selectedModel"
            :watch-execution-id="trialExecutionId"
            :element-catalog="exploreCatalog"
            @rf-updated="rfCode = $event"
          />
        </template>
        <template #script>
          <RFCodePreview
            :case-id="caseData.id"
            :main-steps="mainSteps"
            :selected-model="selectedModel"
            :rf-code-override="rfCode"
            :chat-mode="true"
            :environment-id="trialOverride"
            @script-applied="onScriptSaved"
            @trial-started="trialExecutionId = $event"
          />
        </template>
      </ScriptWorkspace>

      <!-- Tab 3：頁面探索（AI 駕駛無頭瀏覽器找元素定位器） -->
      <div v-show="editTab === 'explore'" class="tab-content">
        <p v-if="exploreApplied" class="explore-hint">✓ 元素目錄已帶入 AI 對話，切到「測試步驟」頁籤提問即可使用真實定位器。</p>
        <PageExplorer :case-id="caseData.id" @catalog-ready="onCatalogReady" />
      </div>
    </template>

    <!-- 檢視模式：Tab 分頁結構 -->
    <template v-else>
      <div class="tabs case-tabs">
        <button
          class="tab-btn"
          :class="{ active: viewTab === 'basic' }"
          @click="viewTab = 'basic'"
        >
          基本資訊
        </button>
        <button
          class="tab-btn"
          :class="{ active: viewTab === 'steps' }"
          @click="viewTab = 'steps'"
        >
          測試步驟
        </button>
      </div>

      <!-- Tab 1：基本資訊（唯讀） -->
      <div v-show="viewTab === 'basic'" class="tab-content">
        <div class="section">
          <h2>基本資訊</h2>
          <dl>
            <dt>系統別</dt><dd>{{ caseData.system_category || '-' }}</dd>
            <dt>執行環境</dt><dd data-testid="case-env-name">{{ environmentName }}</dd>
            <dt>版本</dt><dd>v{{ caseData.version }}</dd>
            <dt>建立者</dt><dd>{{ caseData.created_by }}</dd>
            <dt>更新時間</dt><dd>{{ formatDateTime(caseData.updated_at) }}</dd>
          </dl>
        </div>
        <div class="section">
          <h2>前置條件</h2>
          <pre>{{ caseData.precondition_steps || '（無）' }}</pre>
        </div>
        <div class="section">
          <h2>主要步驟</h2>
          <pre>{{ caseData.main_steps }}</pre>
        </div>

        <!-- 測試資料區塊（唯讀） -->
        <div class="section">
          <h2>測試資料</h2>
          <div v-if="!caseData.test_data || caseData.test_data.length === 0" class="empty">（無測試資料）</div>
          <table v-else class="test-data-table data-table responsive-table">
            <thead>
              <tr>
                <th>易讀名稱</th>
                <th>RF 變數</th>
                <th>預設值</th>
                <th>說明</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="td in caseData.test_data" :key="td.id">
                <td data-label="易讀名稱">{{ td.field_name }}</td>
                <td data-label="RF 變數">{{ td.rf_variable ?? '' }}</td>
                <td data-label="預設值">{{ td.field_value ?? '' }}</td>
                <td data-label="說明">{{ td.description ?? '' }}</td>
              </tr>
            </tbody>
          </table>
        </div>

        <DbTestDataForm v-if="authStore.isEditor" :case-id="caseId" class="section" />

        <div class="section">
          <h2>媒體附件</h2>
          <ul v-if="attachments.length" class="attachment-list">
            <li v-for="att in attachments" :key="att.id">
              <a v-if="att.attachment_type === 'url'" :href="att.url ?? undefined" target="_blank" rel="noopener">
                🔗 {{ att.url }}
              </a>
              <a
                v-else-if="att.download_url || att.file_path"
                :href="att.download_url || `/api/v1/media/attachments/${caseId}/${attachmentFilename(att.file_path!)}`"
                target="_blank"
                rel="noopener"
                :download="att.filename ?? undefined"
              >
                {{ att.attachment_type === 'video' ? '🎬' : '📷' }} {{ att.filename }}
              </a>
              <span v-else>📎 {{ att.filename }}</span>
            </li>
          </ul>
          <p v-else class="empty">（無）</p>
        </div>
      </div>

      <!-- Tab 2：測試步驟（唯讀）：左右分欄，各自有滾輪 -->
      <ScriptWorkspace v-show="viewTab === 'steps'">
        <template #chat>
          <!-- 左：AI 對話歷史 -->
          <div class="steps-left">
            <div class="steps-panel-header">AI 對話歷史</div>
            <div class="steps-panel-body">
              <div v-if="chatMessages.length === 0" class="empty-chat">尚無對話紀錄</div>
              <div v-else class="chat-history">
                <div
                  v-for="(msg, idx) in chatMessages"
                  :key="idx"
                  class="chat-bubble"
                  :class="msg.role"
                >
                  <span class="bubble-role">{{ msg.role === 'user' ? '使用者' : 'AI' }}</span>
                  <p>{{ chatDisplayText(msg) }}</p>
                </div>
              </div>
            </div>
          </div>
        </template>
        <template #script>
          <RFCodePreview :rf-code-override="rfCode" :main-steps="mainSteps" :selected-model="selectedModel" view-only />
        </template>
      </ScriptWorkspace>
    </template>

    <div class="section" v-show="!editing">
      <h2>測試資料匯入</h2>
      <FileImporter :case-id="caseData.id" @imported="reloadTestData" />
    </div>

    <div class="section" v-show="!editing">
      <h2>執行歷史</h2>
      <button @click="loadHistory">載入執行歷史</button>
      <table v-if="history.length" class="history-table data-table responsive-table">
        <thead><tr><th>執行 ID</th><th>狀態</th><th>開始時間</th><th>通過</th><th>失敗</th></tr></thead>
        <tbody>
          <tr v-for="h in history" :key="h.execution_id" class="clickable" @click="$router.push(`/results/${h.execution_id}`)">
            <td class="cell-title"><button class="history-id mono" @click.stop="$router.push(`/results/${h.execution_id}`)">{{ h.execution_id.slice(0, 8) }}</button></td>
            <td data-label="狀態"><StatusBadge :status="h.status" :failed-count="h.failed_count" /></td>
            <td data-label="開始時間"><span class="mono">{{ formatDateTime(h.started_at) }}</span></td>
            <td data-label="通過">{{ h.passed_count }}</td>
            <td data-label="失敗">{{ h.failed_count }}</td>
          </tr>
        </tbody>
      </table>
      <p v-else-if="historyLoaded" class="empty">尚無執行紀錄</p>
    </div>
  </div>
  <p v-else>載入中...</p>
</template>

<script setup lang="ts">
import { ref, computed, onMounted, nextTick } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { caseApi, type TestCaseDetail, type AttachmentRecord, type TestDataItem } from '../services/caseApi'
import FileImporter from '../components/FileImporter/index.vue'
import TestCaseForm from '../components/TestCaseForm/index.vue'
import DbTestDataForm from '../components/DbTestDataForm.vue'
import AIChatPanel from '../components/AIChatPanel/index.vue'
import RFCodePreview from '../components/RFCodePreview/index.vue'
import ScriptWorkspace from '../components/ScriptWorkspace.vue'
import PageExplorer from '../components/PageExplorer/index.vue'
import RunnerEnvironmentSelect from '../components/RunnerEnvironmentSelect/index.vue'
import { kindOf, listEnvironments, type RunnerEnvironment } from '../services/runnerEnvironmentApi'
import type { ExploreElement } from '../services/caseApi'
import { useAuthStore } from '../stores/authStore'
import StatusBadge from '../components/StatusBadge/index.vue'
import { formatDateTime } from '../utils/format'

const authStore = useAuthStore()

const route = useRoute()
const router = useRouter()
const caseId = route.params.id as string

const caseData = ref<TestCaseDetail | null>(null)
const history = ref<any[]>([])
const historyLoaded = ref(false)
const trialRunning = ref(false)
const trialExecutionId = ref<string | undefined>(undefined)
const editing = ref(false)
const editTab = ref<'basic' | 'steps' | 'explore'>('basic')
const viewTab = ref<'basic' | 'steps'>('basic')
const mainSteps = ref('')
const selectedModel = ref('claude-sonnet-4-6')
const rfCode = ref('')
const formRef = ref<InstanceType<typeof TestCaseForm> | null>(null)

function onScriptSaved(content: string) {
  rfCode.value = content
  formRef.value?.acceptSavedScript(content)
}

const exploreCatalog = ref<ExploreElement[]>([])
const exploreApplied = ref(false)
const chatMessages = ref<Array<{ role: string; content: string; created_at: string }>>([])
const attachments = ref<AttachmentRecord[]>([])

interface EditTestDataRow {
  id?: string
  field_name: string
  rf_variable: string
  field_value: string
  description: string
  _rf_auto: boolean
}

const editTestData = ref<EditTestDataRow[]>([])

function initEditTestData(testData: TestDataItem[]) {
  editTestData.value = testData.map(td => ({
    id: td.id,
    field_name: td.field_name,
    rf_variable: td.rf_variable ?? '',
    field_value: td.field_value ?? '',
    description: td.description ?? '',
    _rf_auto: false,
  }))
}

function onFieldNameInput(idx: number) {
  const row = editTestData.value[idx]
  if (row._rf_auto || !row.rf_variable) {
    row.rf_variable = row.field_name ? `\${${row.field_name}}` : ''
    row._rf_auto = true
  }
}

function addTestDataRow() {
  editTestData.value.push({
    field_name: '',
    rf_variable: '',
    field_value: '',
    description: '',
    _rf_auto: true,
  })
}

function deleteTestDataRow(idx: number) {
  editTestData.value.splice(idx, 1)
}

async function loadAttachments() {
  try {
    const res = await caseApi.listAttachments(caseId)
    attachments.value = res.data.items
  } catch {
    attachments.value = []
  }
}

async function reloadTestData() {
  const res = await caseApi.getCase(caseId)
  caseData.value = res.data
}

const editInitialData = computed(() => caseData.value ? { ...caseData.value } : undefined)

// 執行環境（spec 005）：試跑預設用案例的環境，可改選同類型的其他環境
const environments = ref<RunnerEnvironment[]>([])
const trialEnvironmentId = ref<string | null>(null)
const caseKind = computed(() => kindOf(environments.value, caseData.value?.runner_environment_id))
const environmentName = computed(() => {
  const id = caseData.value?.runner_environment_id
  if (!id) return '原本的環境已刪除，請編輯案例重新選擇'
  return environments.value.find((e) => e.id === id)?.name ?? id
})
// 與案例預設相同時不必送出，後端會用案例的環境
const trialOverride = computed(() =>
  trialEnvironmentId.value && trialEnvironmentId.value !== caseData.value?.runner_environment_id
    ? trialEnvironmentId.value
    : null,
)

async function loadEnvironments() {
  try {
    environments.value = await listEnvironments()
  } catch {
    // 讀不到時試跑仍用案例的預設環境
  }
}

onMounted(async () => {
  const res = await caseApi.getCase(caseId)
  caseData.value = res.data
  trialEnvironmentId.value = res.data.runner_environment_id
  await Promise.all([loadAttachments(), loadEnvironments()])

  try {
    const scriptRes = await caseApi.getRobotScript(caseId)
    rfCode.value = scriptRes.data.rf_code
  } catch {
    // 404 = no script saved yet
  }

  try {
    const histRes = await caseApi.getChatHistory(caseId)
    chatMessages.value = histRes.data.messages ?? []
    if (!rfCode.value && histRes.data.messages.length > 0) {
      const lastMessage = histRes.data.messages[histRes.data.messages.length - 1]
      if (lastMessage.role === 'assistant' && lastMessage.content.includes('---RF_CODE---')) {
        const rfIdx = lastMessage.content.indexOf('---RF_CODE---')
        const endIdx = lastMessage.content.indexOf('---END---')
        if (rfIdx !== -1 && endIdx !== -1) {
          rfCode.value = lastMessage.content.slice(rfIdx + 13, endIdx).trim()
        }
      }
    }
  } catch {
    // Silently fail
  }
})

const RF_BUILTINS = new Set([
  'CURDIR', 'EXECDIR', 'TEMPDIR', 'OUTPUT_DIR', 'OUTPUT_FILE',
  'LOG_FILE', 'REPORT_FILE', 'DEBUG_FILE', 'SUITE_NAME', 'SUITE_SOURCE',
  'SUITE_DOCUMENTATION', 'SUITE_STATUS', 'SUITE_MESSAGE', 'TEST_NAME',
  'TEST_DOCUMENTATION', 'TEST_STATUS', 'TEST_MESSAGE', 'PREV_TEST_NAME',
  'PREV_TEST_STATUS', 'PREV_TEST_MESSAGE', 'LOG_LEVEL',
  'True', 'False', 'None', 'null', 'EMPTY', 'SPACE',
])

function extractRFVariables(rfCode: string): string[] {
  const seen = new Set<string>()
  const result: string[] = []
  for (const m of rfCode.matchAll(/\$\{([^}]+)\}/g)) {
    const name = m[1]
    if (!RF_BUILTINS.has(name) && !seen.has(name.toUpperCase())) {
      seen.add(name.toUpperCase())
      result.push(name)
    }
  }
  return result
}

async function startEdit() {
  mainSteps.value = caseData.value?.main_steps ?? ''
  initEditTestData(caseData.value?.test_data ?? [])
  editTab.value = 'basic'
  editing.value = true

  try {
    const scriptRes = await caseApi.getRobotScript(caseId)
    const vars = extractRFVariables(scriptRes.data.rf_code)
    const existingKeys = new Set(
      editTestData.value.map(r => (r.rf_variable || `\${${r.field_name}}`).toUpperCase())
    )
    for (const name of vars) {
      const rfVar = `\${${name}}`
      if (!existingKeys.has(rfVar.toUpperCase())) {
        editTestData.value.push({
          field_name: name,
          rf_variable: rfVar,
          field_value: '',
          description: '',
          _rf_auto: false,
        })
        existingKeys.add(rfVar.toUpperCase())
      }
    }
  } catch {
    // 404 or no RF script yet: silently skip
  }
}

function cancelEdit() {
  editing.value = false
}

async function onSaved(_id: string) {
  // save test_data changes (full replace)
  await caseApi.updateCase(caseId, {
    test_data: editTestData.value.map((row, idx) => ({
      field_name: row.field_name,
      rf_variable: row.rf_variable || null,
      field_value: row.field_value || null,
      description: row.description || null,
      row_index: idx,
    })),
  })
  const res = await caseApi.getCase(caseId)
  caseData.value = res.data
  trialEnvironmentId.value = res.data.runner_environment_id
  await loadAttachments()
  editing.value = false
}

async function loadHistory() {
  const res = await caseApi.getExecutionHistory(caseId)
  history.value = res.data.items
  historyLoaded.value = true
}

async function onTrialRun() {
  trialRunning.value = true
  try {
    const res = await caseApi.trialRun(caseId, trialOverride.value)
    router.push(`/executions/${res.data.execution_id}`)
  } finally {
    trialRunning.value = false
  }
}

function onTrialRunFromForm(executionId: string) {
  router.push(`/executions/${executionId}`)
}

function onCatalogReady(catalog: ExploreElement[]) {
  exploreCatalog.value = catalog
  exploreApplied.value = catalog.length > 0
}

function chatDisplayText(msg: { role: string; content: string }) {
  if (msg.role !== 'assistant') return msg.content
  const rfIdx = msg.content.indexOf('---RF_CODE---')
  return rfIdx !== -1 ? msg.content.slice(0, rfIdx).trim() : msg.content
}

function attachmentFilename(filePath: string): string {
  return filePath.replace(/\\/g, '/').split('/').pop() ?? filePath
}

function saveFromPageHeader() {
  const form = formRef.value?.$el as HTMLFormElement | undefined
  if (form && !form.checkValidity()) editTab.value = 'basic'
  nextTick(() => form?.querySelector<HTMLButtonElement>('button[type="submit"]')?.click())
}
</script>

<style scoped>
.page-header { display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 12px; margin-bottom: 16px; }
.page-header h1 { overflow-wrap: anywhere; }
.case-number { font: var(--fs-12) var(--font-mono); color: var(--ink-muted); margin-bottom: 6px; }
.actions { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; max-width: 100%; }
.actions :deep(.env-select) { width: 220px; }
.steps-left { display: flex; flex-direction: column; height: 100%; border-radius: var(--radius-lg); border: 1px solid var(--line); }
.steps-panel-header { font-weight: 600; padding: 14px 16px; border-bottom: 1px solid var(--line); }
.steps-panel-body { flex: 1; overflow-y: auto; padding: 18px; }
.section { margin-block: 24px 32px; }
.section h2 { margin-bottom: 12px; }
dl { display: grid; grid-template-columns: 100px 1fr; gap: 6px 16px; overflow-wrap: anywhere; }
dt { font-weight: 600; color: var(--ink-muted); }
pre { white-space: pre-wrap; overflow-wrap: anywhere; background: var(--surface); padding: 12px; border-radius: var(--radius); }
.empty { color: var(--ink-muted); }
.attachment-list { list-style: none; padding: 0; margin: 0; }
.attachment-list li { padding: 4px 0; font-size: 14px; }
.attachment-list a { color: var(--brand-strong); text-decoration: none; }
.attachment-list a:hover { text-decoration: underline; }

.chat-history { display: grid; gap: 20px; }
.chat-bubble p { white-space: pre-wrap; overflow-wrap: anywhere; }
.bubble-role { font-size: 0.8125rem; font-weight: 600; color: var(--ink-muted); display: block; margin-bottom: 4px; }
.assistant .bubble-role { color: var(--brand-strong); }
.empty-chat { color: var(--ink-muted); }

/* 測試資料表格 */
.test-data-section { margin-top: 24px; }

@media (min-width: 768px) {
  .test-data-table td:has(input) { padding: 6px 8px; }
}
.td-input { width: 100%; min-width: 0; padding: 6px 8px; font-size: 13px; }

.btn-del-row {
  background: none;
  border: none;
  color: var(--fail);
  cursor: pointer;
  font-size: 14px;
  padding: 2px 6px;
  border-radius: 3px;
}
.btn-del-row:hover { background: var(--fail-bg); }

.btn-add-row {
  margin-top: 8px;
  background: none;
  border: 1px dashed var(--control-line);
  color: var(--ink-muted);
  cursor: pointer;
  font-size: 13px;
  padding: 5px 14px;
  border-radius: 4px;
}
.btn-add-row:hover { border-color: var(--brand-strong); color: var(--brand-strong); }

.td-empty { font-size: 13px; margin-bottom: 8px; }

.explore-hint { font-size: 13px; color: var(--pass); background: var(--pass-bg); border-radius: 4px; padding: 8px 12px; margin: 0 0 12px; }
</style>
