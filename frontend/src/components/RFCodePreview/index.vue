<template>
  <div class="rf-preview" :class="{ embedded: !chatMode && !viewOnly }">
    <div class="rf-header">
      <span class="rf-title"><AppIcon name="code" />Robot Framework</span>
      <div class="rf-actions">
        <button
          v-if="!chatMode && !viewOnly"
          type="button"
          data-testid="rf-translate-btn"
          :disabled="!mainSteps.trim() || loading"
          @click="onTranslate"
        >
          {{ loading ? '翻譯中...' : '翻譯為 Robot Framework' }}
        </button>
        <button
          v-if="caseId && rfCode && !viewOnly"
          type="button"
          class="btn-save"
          data-testid="rf-save-btn"
          :disabled="saving"
          @click="onSave(rfCode)"
        >
          {{ saving ? '儲存中…' : (saved ? '已儲存' : '儲存 RF 程式碼') }}
        </button>
        <!-- Phase 27: Trial run button -->
        <button
          v-if="caseId && chatMode"
          type="button"
          class="btn-trial-run"
          data-testid="rf-trial-run-btn"
          :disabled="!rfCode || trialRunning"
          :title="!rfCode ? 'RF 程式碼為空，請先透過 Chat 生成程式碼' : ''"
          @click="onTrialRun"
        >
          <AppIcon name="run" :size="14" />{{ trialRunning ? '試跑中…' : '立即試跑' }}
        </button>
      </div>
    </div>
    <p v-if="error && !chatMode" data-testid="rf-error" class="error">{{ error }}</p>
    <p v-if="saveError && !editing" class="error">{{ saveError }}</p>
    <p v-if="trialError" class="error" role="alert">{{ trialError }}</p>
    <RFCodeEditor v-if="rfCode" :key="compare ? 'diff' : 'preview'" :model-value="rfCode"
      :original="compare ? previous : undefined" read-only class="code-block" />
    <div v-else class="placeholder">
      <span v-if="viewOnly">尚無 RF 程式碼</span>
      <span v-else-if="chatMode">產生的腳本會顯示在這裡。</span>
      <span v-else>選擇「翻譯為 Robot Framework」即可預覽腳本。</span>
    </div>
    <footer>
      <button v-if="previous && rfCode" type="button" class="compare" :aria-pressed="compare"
        @click="compare = !compare">
        <AppIcon name="diff" :size="15" />{{ compare ? '返回預覽' : '與前一版比較' }}
      </button>
      <span v-if="rfCode" class="lines">{{ rfCode.split('\n').length }} 行</span>
      <button v-if="!viewOnly && (rfCode || chatMode)" type="button" class="edit" :disabled="loading || saving"
        @click="editing = true; saveError = ''">
        <AppIcon name="edit" :size="14" />{{ rfCode ? '編輯腳本' : '撰寫腳本' }}
      </button>
      <span v-else class="read-only"><AppIcon name="lock" :size="13" />唯讀</span>
    </footer>
    <ScriptEditorDialog v-if="editing" :source="rfCode" :saving="saving" :error="saveError"
      :persist="!!caseId" @cancel="editing = false; saveError = ''" @apply="onSave" />
  </div>
</template>

<script setup lang="ts">
defineOptions({ name: 'RFCodePreview' })

import { ref, watch, computed, onMounted, nextTick } from 'vue'
import { caseApi } from '../../services/caseApi'
import ScriptEditorDialog from '../ScriptEditorDialog.vue'
import AppIcon from '../AppIcon.vue'
import RFCodeEditor from '../RFCodeEditor/index.vue'

const props = defineProps<{
  mainSteps: string
  selectedModel: string
  rfCodeOverride?: string
  chatMode?: boolean
  viewOnly?: boolean
  caseId?: string
  // 試跑改用的執行環境（spec 005），未指定時用案例的預設環境
  environmentId?: string | null
}>()

const emit = defineEmits<{ 'trial-started': [executionId: string]; 'script-applied': [code: string] }>()
const editing = ref(false)

const loading = ref(false)
const translatedCode = ref('')
const error = ref('')
const saving = ref(false)
const saved = ref(false)
const saveError = ref('')
const trialRunning = ref(false)
const trialError = ref('')
const previous = ref('')
const compare = ref(false)

const rfCode = computed(() => props.rfCodeOverride || translatedCode.value)

watch(rfCode, (val, before) => {
  previous.value = before
  compare.value = false
  trialError.value = ''
  saveError.value = ''
  if (val) {
    error.value = ''
    saved.value = false
  }
})

onMounted(async () => {
  if (props.caseId && !props.rfCodeOverride) {
    try {
      const res = await caseApi.getRobotScript(props.caseId)
      translatedCode.value = res.data.rf_code
    } catch {
      // no saved script yet — that's fine
    }
  }
})

async function onTranslate() {
  if (!props.mainSteps.trim()) return
  loading.value = true
  error.value = ''
  saved.value = false
  try {
    const res = await caseApi.previewRfCode({
      main_steps: props.mainSteps,
      llm_model: props.selectedModel,
    })
    translatedCode.value = res.data.rf_code
  } catch {
    error.value = '翻譯失敗，請稍後重試'
  } finally {
    loading.value = false
  }
}

async function onSave(code: string) {
  if (!code.trim() || saving.value) return
  saving.value = true
  saveError.value = ''
  try {
    if (props.caseId) await caseApi.saveRobotScript(props.caseId, code)
    emit('script-applied', code)
    editing.value = false
    await nextTick()
    saved.value = !!props.caseId && code === rfCode.value
  } catch {
    saveError.value = '儲存失敗，請稍後重試'
  } finally {
    saving.value = false
  }
}

// Phase 27: Trial run from RF code preview
async function onTrialRun() {
  if (!props.caseId || !rfCode.value) return
  trialError.value = ''
  trialRunning.value = true
  const startTime = Date.now()
  try {
    const res = await caseApi.runTrialFromCode(props.caseId, rfCode.value, undefined, props.environmentId)
    emit('trial-started', res.data.execution_id)
  } catch (err) {
    trialError.value = err instanceof Error ? err.message : '無法開始試跑，請稍後再試。'
  } finally {
    trialRunning.value = false
    const elapsed = Date.now() - startTime
    // SC-011: Verify execution within 60 seconds
    if (elapsed > 60000) {
      console.warn(`Trial run took ${elapsed}ms, exceeds 60s SLA`)
    }
  }
}
</script>

<style scoped>
.rf-preview {
  display: flex;
  flex-direction: column;
  height: 100%;
  overflow: hidden;
  border-radius: var(--radius-lg);
  background: var(--editor-bg);
  color: var(--editor-text);
}
.embedded { height: clamp(360px, 55vh, 680px); }
.rf-header, footer {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
  background: var(--editor-bar);
  padding: 9px 16px;
  border-bottom: 1px solid var(--editor-line);
  min-height: 52px;
}
.rf-header { justify-content: space-between; }
.rf-title, .rf-actions, button, .read-only { display: inline-flex; align-items: center; gap: 8px; }
.rf-title { font-weight: 500; }
.rf-title svg { color: var(--editor-blue); }
.rf-actions { flex-wrap: wrap; gap: 6px; }
button {
  font-size: 0.8125rem;
  padding: 4px 10px;
  color: var(--editor-text);
  background: #303745;
  border: 1px solid #465064;
}
button:hover:not(:disabled), button[aria-pressed="true"] { background: #404c63; color: white; }
button:focus-visible { outline-color: var(--editor-blue); }
.btn-trial-run { color: var(--editor-mint); gap: 4px; }
.code-block { flex: 1; }
.placeholder { flex: 1; color: var(--editor-muted); padding: 20px; font-size: 0.875rem; }
.error { color: #ffabb3; padding: 8px 16px; overflow-wrap: anywhere; max-height: 25%; overflow: auto; }
@media (max-width: 405px) { footer:has(.compare) .lines { display: none; } }
footer {
  flex-shrink: 0;
  border-bottom: 0;
  border-top: 1px solid var(--editor-line);
  padding-block: 4px;
  justify-content: flex-end;
  color: var(--editor-muted);
  min-height: 36px;
  font-size: var(--fs-12);
  gap: 16px;
}
.compare { margin-left: -6px; margin-right: auto; }
.compare, .edit { font-size: inherit; padding: 2px 6px; min-height: 28px; border: 0; background: none; }
@media (max-width: 767px) { button, .compare, .edit { min-height: 40px; } }
</style>
