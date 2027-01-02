<template>
  <form class="case-form" @submit.prevent="onSubmit">
    <div v-if="!caseId" class="field templates">
      <label for="acceptance-template">驗收範本</label>
      <div class="inline-actions">
        <select id="acceptance-template" v-model="templateId">
          <option value="">從空白案例開始</option>
          <option v-for="item in templates" :key="item.id" :value="item.id">{{ item.name }}</option>
        </select>
        <button v-if="chosen" type="button" class="btn-secondary" @click="applyTemplate">套用範本</button>
      </div>
      <p v-if="chosen" class="hint">{{ chosen.setup }}。套用後可在「測試步驟」編輯 RF 腳本。</p>
    </div>
    <!-- 編輯時顯示自動生成的案例編號（唯讀）；建立時由後端自動生成，無需輸入 -->
    <div v-if="caseId && initialData?.case_number" class="field">
      <label for="case-number">案例編號</label>
      <input id="case-number" :value="initialData.case_number" disabled />
    </div>

    <div class="field">
      <label for="case-name">名稱 *</label>
      <input id="case-name" v-model="form.name" required placeholder="測試案例名稱" />
    </div>

    <div class="settings">
      <div class="field">
        <label for="case-category">系統別</label>
        <select id="case-category" v-model="form.system_category">
          <option value="">（不指定）</option>
          <option v-for="cat in categories" :key="cat" :value="cat">{{ cat }}</option>
        </select>
      </div>

      <div class="field">
        <label for="case-env">執行環境</label>
        <RunnerEnvironmentSelect
          id="case-env"
          v-model="form.runner_environment_id"
          :environments="environments"
          :placeholder="form.runner_environment_id ? '選擇執行環境' : '原本的環境已刪除，請重新選擇'"
          data-testid="case-env-select"
        />
        <span class="hint">選 Linux 容器為網頁測試，選 Windows 為桌面應用程式測試。</span>
        <span v-if="libraryMismatch" class="warn" data-testid="env-library-warning">{{ libraryMismatch }}</span>
      </div>
    </div>

    <div class="field">
      <label for="case-description">描述</label>
      <input id="case-description" v-model="form.description" placeholder="（選填）測試目的說明" />
    </div>

    <div class="field">
      <label for="case-preconditions">前置條件</label>
      <textarea id="case-preconditions" v-model="form.precondition_steps" rows="2" placeholder="（選填）" />
    </div>

    <!-- 主要步驟：總是顯示，支援雙向綁定 -->
    <div class="field">
      <label for="case-steps">主要步驟 *</label>
      <textarea
        id="case-steps"
        :value="effectiveMainSteps"
        @input="handleMainStepsInput"
        rows="6"
        required
        placeholder="1. 開啟登入頁面&#10;2. 輸入帳號密碼"
      />
    </div>

    <!-- RF 程式碼上傳與預覽區塊：上傳控制永遠顯示（支援覆寫既有程式碼），有內容即顯示預覽 -->
    <div class="field">
      <label>RF 程式碼</label>
      <RFCodeUpload
        :case-id="caseId"
        @file-loaded="onRfFileLoaded"
        @file-cleared="onRfFileCleared"
        data-testid="rf-upload"
      />
      <RFCodePreview
        v-if="rfCode"
        :main-steps="effectiveMainSteps"
        :selected-model="selectedModel"
        :rf-code-override="rfCode"
        :case-id="caseId"
        :chat-mode="false"
        data-testid="rf-preview"
        @script-applied="onScriptApplied"
      />
    </div>

    <div class="field">
      <label>媒體附件</label>
      <MediaUploader ref="mediaUploaderRef" :case-id="caseId" @uploaded="onAttachmentUploaded" />
    </div>

    <div class="actions">
      <button type="submit" class="btn-primary" :disabled="saving">{{ saving ? '儲存中...' : '儲存案例' }}</button>
      <button v-if="caseId" class="btn-secondary" type="button" :disabled="trialRunning" @click="onTrialRun">
        {{ trialRunning ? '試跑中...' : '立即試跑' }}
      </button>
    </div>
    <p v-if="saveError" class="error">{{ saveError }}</p>
  </form>
</template>

<script setup lang="ts">
defineOptions({ name: 'TestCaseForm' })

import { ref, reactive, computed, onMounted } from 'vue'
import MediaUploader from '../MediaUploader/index.vue'
import RFCodeUpload from '../RFCodeUpload/index.vue'
import RFCodePreview from '../RFCodePreview/index.vue'
import RunnerEnvironmentSelect from '../RunnerEnvironmentSelect/index.vue'
import { caseApi } from '../../services/caseApi'
import health from '../../templates/health.robot?raw'
import payment from '../../templates/payment.robot?raw'
import stock from '../../templates/stock.robot?raw'
import {
  BUILTIN_ENVIRONMENT_ID, kindOf, listEnvironments, type RunnerEnvironment,
} from '../../services/runnerEnvironmentApi'

const props = defineProps<{
  caseId?: string
  initialData?: Record<string, any>
  mainSteps?: string
  selectedModel?: string
  hasDraftScript?: boolean
}>()

const emit = defineEmits<{
  (e: 'saved', id: string): void
  (e: 'trial-run', executionId: string): void
  (e: 'update:main-steps', value: string): void
  (e: 'script-saved', content: string): void
  (e: 'rf-buffered', content: string | null): void
}>()

/** True when CaseCreatePage provides mainSteps via prop (two-column layout). */
const externalSteps = computed(() => props.mainSteps !== undefined)

/** Used only when parent does NOT pass mainSteps (e.g. CaseDetailPage edit). */
const internalMainSteps = ref('')

const effectiveMainSteps = computed(() =>
  externalSteps.value ? props.mainSteps! : internalMainSteps.value
)

const form = reactive({
  name: '',
  description: '',
  precondition_steps: '',
  system_category: '',
  tags: [] as string[],
  runner_environment_id: BUILTIN_ENVIRONMENT_ID as string | null,
})
const environments = ref<RunnerEnvironment[]>([])
const templates = [
  { id: 'health', name: '服務狀態與環境識別', code: health,
    setup: '在執行環境設定 BASE_URL 與 EXPECTED_ENV',
    steps: '1. GET /health，確認 HTTP 200。\n2. 確認 status 為 ok，environment 與 EXPECTED_ENV 一致。' },
  { id: 'payment', name: '金融付款狀態驗收', code: payment,
    setup: '設定 BASE_URL、PAYMENT_ID、EXPECTED_STATUS，使用已存在的測試付款紀錄',
    steps: '1. GET /payments/{PAYMENT_ID}，確認 HTTP 200。\n2. 比對 status 和 EXPECTED_STATUS。' },
  { id: 'stock', name: '零售庫存一致性驗收', code: stock,
    setup: '設定 BASE_URL、SKU，並在 Runner 提供含 inventory 表的唯讀 SQLite 測試檔',
    steps: '1. 以 SKU 查詢 inventory 表的 quantity。\n2. GET /inventory/{SKU}，確認 API 的 quantity 與資料庫相同。' },
]
const templateId = ref('')
const chosen = computed(() => templates.find(t => t.id === templateId.value))

function applyTemplate() {
  const item = chosen.value
  if (!item) return
  if ((form.name || form.precondition_steps || effectiveMainSteps.value || rfCode.value || props.hasDraftScript)
    && !window.confirm('套用範本會取代名稱、前置條件、主要步驟與 RF 腳本。確定要繼續嗎？')) return
  form.name = item.name
  form.precondition_steps = item.setup + '。BASE_URL 結尾不加斜線，請依受測系統調整端點及欄位。'
  internalMainSteps.value = item.steps
  emit('update:main-steps', item.steps)
  onRfFileLoaded(item.code)
}

// 既有腳本使用的函式庫與所選環境的類型不符時提醒（網頁用 Browser、桌面用 FlaUI）
const libraryMismatch = computed(() => {
  const kind = kindOf(environments.value, form.runner_environment_id)
  const code = rfCode.value ?? ''
  if (kind === 'windows' && /Library\s+Browser\b/.test(code)) {
    return '目前的 RF 程式碼是網頁測試（Browser library），在 Windows 環境需要改寫成桌面程式的腳本。'
  }
  if (kind === 'linux' && /Library\s+FlaUILibrary\b/.test(code)) {
    return '目前的 RF 程式碼是桌面程式測試，Linux 容器只能執行網頁測試。'
  }
  return ''
})

const saving = ref(false)
const saveError = ref('')
const trialRunning = ref(false)
const categories = ref<string[]>([])
const mediaUploaderRef = ref<InstanceType<typeof MediaUploader> | null>(null)

/** Buffer for uploaded RF file content before case is created. */
const pendingRfContent = ref<string | null>(null)
/** RF code to display in preview (from upload or existing case). */
const rfCode = ref<string | null>(null)
/** Whether RF code has been saved to backend (persisted). */
const savedRfCode = ref(false)
const selectedModel = ref(props.selectedModel || '')

onMounted(async () => {
  try {
    const res = await caseApi.listCategories()
    categories.value = res.data.items
  } catch {
    // silently ignore; select will be empty
  }
  // 不必等待：讀不到時只剩已選的值，儲存不受影響
  listEnvironments().then((items) => { environments.value = items }).catch(() => {})
  if (props.initialData) {
    Object.assign(form, props.initialData)
    if (!externalSteps.value && props.initialData.main_steps) {
      internalMainSteps.value = props.initialData.main_steps
    }
  }
  // Load existing RF script if editing
  if (props.caseId) {
    try {
      const res = await caseApi.getRobotScript(props.caseId)
      rfCode.value = res.data.rf_code
      savedRfCode.value = true
    } catch {
      // no saved script yet
    }
  }
})

async function onSubmit() {
  saving.value = true
  saveError.value = ''
  try {
    const { runner_environment_id, ...fields } = form
    const payload = {
      ...fields,
      main_steps: effectiveMainSteps.value,
      // null 表示尚未重新選擇，後端視為不變
      ...(runner_environment_id ? { runner_environment_id } : {}),
    }
    if (props.caseId) {
      await caseApi.updateCase(props.caseId, payload)
      // If there's pending RF content, upload it
      if (pendingRfContent.value) {
        await uploadPendingRfCode(props.caseId)
      }
      emit('saved', props.caseId)
    } else {
      const res = await caseApi.createCase(payload)
      // 建立案例前暫存的媒體附件／網址，於此一併上傳到新案例
      await mediaUploaderRef.value?.flushPending(res.data.id)
      // RF 程式碼由父層（CaseCreatePage.onSaved）統一持久化：
      // Tab1 上傳檔優先，其次 Tab2 AI 生成碼。不可在此直接上傳，
      // 否則 AI 生成碼會被無聲丟棄。
      emit('saved', res.data.id)
    }
  } catch (e: any) {
    saveError.value = e.message
  } finally {
    saving.value = false
  }
}

async function uploadPendingRfCode(caseId: string) {
  if (!pendingRfContent.value) return
  try {
    // Create a File object from the buffered content
    const file = new File([pendingRfContent.value], 'upload.robot', { type: 'text/plain' })
    const res = await caseApi.uploadRobotScript(caseId, file)
    onScriptApplied(res.data.rf_code)
  } catch (e: any) {
    saveError.value = `RF 程式碼上傳失敗：${e.message}`
  }
}

async function onTrialRun() {
  if (!props.caseId) return
  trialRunning.value = true
  try {
    const res = await caseApi.trialRun(props.caseId)
    emit('trial-run', res.data.execution_id)
  } catch (e: any) {
    saveError.value = e.message
  } finally {
    trialRunning.value = false
  }
}

function onAttachmentUploaded(_att: object) {}

function handleMainStepsInput(e: Event) {
  const value = (e.target as HTMLTextAreaElement).value
  internalMainSteps.value = value
  if (externalSteps.value) {
    emit('update:main-steps', value)
  }
}

function acceptSavedScript(content: string) {
  rfCode.value = content
  savedRfCode.value = true
  pendingRfContent.value = null
}

function onScriptApplied(content: string) {
  if (!props.caseId) return onRfFileLoaded(content)
  acceptSavedScript(content)
  emit('script-saved', content)
}

function onRfFileLoaded(content: string) {
  pendingRfContent.value = content
  rfCode.value = content
  savedRfCode.value = false
  // Let the creation page forward the buffered code to AI chat as context
  emit('rf-buffered', content)
}

function onRfFileCleared() {
  pendingRfContent.value = null
  rfCode.value = null
  savedRfCode.value = false
  emit('rf-buffered', null)
}

/** 取出暫存的上傳內容並清空（供建立頁在案例建立後統一儲存）。 */
function takePendingRfCode(): string | null {
  const content = pendingRfContent.value
  pendingRfContent.value = null
  return content
}

defineExpose({ takePendingRfCode, acceptSavedScript, onRfFileLoaded })
</script>

<style scoped>
.case-form { display: flex; flex-direction: column; gap: 20px; min-width: 0; container-type: inline-size; }
.templates { padding: 14px; background: var(--brand-soft); border-radius: var(--radius-lg); }
.templates .inline-actions { flex-wrap: wrap; }
.templates select { max-width: 100%; }
.settings { display: grid; grid-template-columns: 1fr 1fr; gap: 20px; }
@container (max-width: 680px) {
  .settings { grid-template-columns: 1fr; }
}
.field { display: flex; flex-direction: column; gap: 7px; min-width: 0; }
.field > label { font-weight: 500; }
.field > textarea { resize: vertical; line-height: 1.65; }
.field > input, .field > select { min-height: 40px; }
.field .env-select { min-width: 0; }
.field :deep(.el-select__wrapper) {
  min-height: 40px;
  border-radius: var(--radius);
  --el-border-color: var(--control-line);
  --el-color-primary: var(--brand);
  --el-text-color-regular: var(--ink);
}
.actions { display: flex; gap: 12px; padding-top: 18px; border-top: 1px solid var(--line); }
.error { color: var(--fail); font-size: 13px; }
.hint { color: var(--ink-faint); font-size: var(--fs-12); }
.warn { color: var(--queued); font-size: var(--fs-12); }
</style>
