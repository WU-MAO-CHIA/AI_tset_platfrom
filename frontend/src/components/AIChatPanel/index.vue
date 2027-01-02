<template>
  <div class="ai-chat-panel">
    <div class="chat-header">
      <h2>測試對話</h2>
      <div class="rf-context-indicator" v-if="hasRfCode">
        <label for="context-mode">腳本內容</label>
        <select
          v-model="contextMode"
          id="context-mode" class="context-mode-select"
          data-testid="rf-context-mode-select"
        >
          <option value="full">完整</option>
          <option value="summary">摘要</option>
          <option value="none">無</option>
        </select>
      </div>

    </div>

    <div class="chat-messages" ref="messagesContainer">
      <div v-if="messages.length === 0" class="empty-hint">
        <p>描述操作步驟與預期結果，AI 會據此產生測試腳本。</p>
        <p class="example">例如「將商品加入購物車，確認數量從 0 變成 1。」</p>
        <button v-if="!inputText && !loading" type="button" class="cross-example" @click="fillCrossSystemExample">
          帶入 Web、API、SQL 比對範例
        </button>
        <p class="example-note">SQL 需先在 Runner 設定唯讀 SQLite 測試檔。請勿在對話中輸入帳密。</p>
      </div>
      <div
        v-for="(msg, idx) in messages"
        :key="idx"
        class="chat-bubble"
        :class="[
          msg.role === 'user' ? 'bubble-user' : 'bubble-assistant',
          msg.type === 'trial_run_result' ? 'bubble-trial-result' : ''
        ]"
      >
        <span class="sender">{{ msg.role === 'user' ? '你' : 'AI' }}</span>
        <div v-if="msg.type === 'trial_run_result'" class="bubble-content trial-result">
          <TrialRunResult :result="parseTrialResult(msg.content)" />
        </div>
        <div v-else class="bubble-content">{{ displayContent(msg) }}</div>
      </div>
      <div v-if="loading" class="chat-bubble bubble-assistant loading-bubble">
        <div class="bubble-content">AI 思考中...</div>
      </div>
      <div v-if="trialStreamMessage" class="chat-bubble bubble-assistant" role="status">
        <div class="bubble-content">{{ trialStreamMessage }}</div>
      </div>
      <div v-else-if="trialInProgress" class="chat-bubble bubble-assistant loading-bubble">
        <div class="bubble-content">
          <template v-if="trialQueueAhead === null">試跑執行中，完成後將自動顯示結果...</template>
          <template v-else-if="trialQueueAhead === 0">試跑排隊中（下一個就輪到），完成後將自動顯示結果...</template>
          <template v-else>試跑排隊中（前面還有 {{ trialQueueAhead }} 筆），完成後將自動顯示結果...</template>
        </div>
      </div>
    </div>

    <div class="chat-input-area">
      <textarea
        ref="input"
        v-model="inputText"
        aria-label="測試需求" placeholder="輸入測試需求或修改指示…"
        rows="3"
        @keydown.ctrl.enter.prevent="sendMessage"
      />
      <div class="compose-actions">
        <span>Ctrl + Enter</span>
        <button
          class="btn-primary" type="button"
          data-testid="send-btn"
          :disabled="!inputText.trim() || loading"
          @click="sendMessage"
        >
          送出<AppIcon name="send" :size="15" />
        </button>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
defineOptions({ name: 'AIChatPanel' })

import { ref, onMounted, onUnmounted, watch, nextTick } from 'vue'
import { caseApi } from '../../services/caseApi'
import { isTerminalEvent, streamExecution } from '../../services/executionApi'
import type { ChatMessage } from '../../services/caseApi'
import AppIcon from '../AppIcon.vue'
import TrialRunResult from './TrialRunResult.vue'

const props = defineProps<{
  caseId?: string
  selectedModel: string
  watchExecutionId?: string
  elementCatalog?: Array<Record<string, any>>
  rfCodeContext?: string | null
}>()

const emit = defineEmits<{
  (e: 'rf-updated', rfCode: string): void
}>()

const messages = ref<ChatMessage[]>([])
const inputText = ref('')
const input = ref<HTMLTextAreaElement>()

function fillCrossSystemExample() {
  const url = 'https://shop.example.test'
  inputText.value = [
    `開啟 ${url}，從 #order-id 取得訂單編號，從 #amount 取得金額。`,
    '以同一編號向同一網站發出 GET /orders/{訂單編號}，讀取 JSON 欄位 amount。',
    '用 Query Test Value 執行 SELECT amount FROM orders WHERE id = ?，以訂單編號綁定參數。',
    '用 Check Cross System Value 確認畫面、API 及資料庫的金額相同。',
  ].join('\n')
  const start = inputText.value.indexOf(url)
  input.value?.focus()
  nextTick(() => input.value?.setSelectionRange(start, start + url.length))
}
const loading = ref(false)
const trialInProgress = ref(false)
const trialStreamMessage = ref<string | null>(null)
// 試跑排隊時前面還有幾筆；開始執行後為 null
const trialQueueAhead = ref<number | null>(null)
const messagesContainer = ref<HTMLElement | null>(null)

/** RF context mode: full, summary, none */
const contextMode = ref<'full' | 'summary' | 'none'>('full')

/** Check if case has RF code available */
const hasRfCode = ref(false)

let evtSource: EventSource | null = null

async function loadHistory() {
  if (!props.caseId) return
  try {
    const res = await caseApi.getChatHistory(props.caseId)
    messages.value = res.data.messages
    scrollToBottom()
  } catch {
    // no history yet
  }
}

async function checkRfCodeAvailability() {
  if (!props.caseId) return
  try {
    const res = await caseApi.getRobotScript(props.caseId)
    hasRfCode.value = !!res.data.rf_code
  } catch {
    hasRfCode.value = false
  }
}

onMounted(async () => {
  await loadHistory()
  await checkRfCodeAvailability()
})

watch(() => props.watchExecutionId, (executionId) => {
  if (!executionId) return
  evtSource?.close()
  trialInProgress.value = true
  trialStreamMessage.value = null
  trialQueueAhead.value = null
  evtSource = streamExecution(executionId, (data) => {
    const event = data as { event?: string; ahead?: number; message?: string; retrying?: boolean }
    if (event.event === 'stream_error') {
      trialStreamMessage.value = event.message ?? null
      if (event.retrying === false) {
        evtSource = null
        trialInProgress.value = false
        loadHistory()
      }
    } else if (event.event === 'stream_reconnected') {
      trialStreamMessage.value = null
    } else if (event.event === 'execution_queued') {
      trialQueueAhead.value = event.ahead ?? 0
    } else if (event.event === 'case_started') {
      trialQueueAhead.value = null
    }
    if (isTerminalEvent(data)) {
      evtSource = null
      trialInProgress.value = false
      trialStreamMessage.value = null
      trialQueueAhead.value = null
      loadHistory()
    }
  })
})

onUnmounted(() => evtSource?.close())

async function sendMessage() {
  const text = inputText.value.trim()
  if (!text || loading.value) return

  // Build stateless history BEFORE pushing: backend already appends the
  // current message, so including it here would duplicate the turn.
  const history = messages.value
    .filter((m) => (m.role === 'user' || m.role === 'assistant') && m.type !== 'trial_run_result')
    .map((m) => ({ role: m.role as string, content: m.content }))
  messages.value.push({ role: 'user', content: text, created_at: new Date().toISOString() })
  inputText.value = ''
  loading.value = true
  scrollToBottom()

  try {
    let assistant_message: string
    let rf_code: string
    if (props.caseId) {
      const res = await caseApi.chatWithAI(props.caseId, text, props.selectedModel, contextMode.value, props.elementCatalog)
      ;({ assistant_message, rf_code } = res.data)
    } else {
      // Case-creation page: stateless chat, history kept locally, nothing persisted
      const res = await caseApi.chatPreview({
        message: text,
        llm_model: props.selectedModel,
        rf_context_mode: contextMode.value,
        history,
        catalog: props.elementCatalog ?? null,
        rf_code: props.rfCodeContext ?? null,
      })
      ;({ assistant_message, rf_code } = res.data)
    }
    messages.value.push({ role: 'assistant', content: assistant_message, created_at: new Date().toISOString() })
    if (rf_code) {
      emit('rf-updated', rf_code)
    }
  } catch (e: any) {
    const detail = e?.message ? `：${e.message}` : ''
    messages.value.push({ role: 'assistant', content: `發生錯誤${detail}，請稍後再試。`, created_at: new Date().toISOString() })
  } finally {
    loading.value = false
    scrollToBottom()
  }
}

function displayContent(msg: ChatMessage): string {
  if (msg.role !== 'assistant') return msg.content
  const rfIdx = msg.content.indexOf('---RF_CODE---')
  return rfIdx !== -1 ? msg.content.slice(0, rfIdx).trim() : msg.content
}

// Phase 27: Parse trial run result from JSON content
function parseTrialResult(content: string): any {
  try {
    return JSON.parse(content)
  } catch {
    return { status: 'error', error_message: 'Failed to parse trial result' }
  }
}

async function scrollToBottom() {
  await nextTick()
  if (messagesContainer.value) {
    messagesContainer.value.scrollTop = messagesContainer.value.scrollHeight
  }
}
</script>

<style scoped>
.ai-chat-panel {
  display: flex;
  flex-direction: column;
  height: 100%;
  border: 1px solid var(--line);
  border-radius: var(--radius-lg);
  overflow: hidden;
}
.chat-header, .rf-context-indicator, .compose-actions { display: flex; align-items: center; gap: 8px; }
.chat-header {
  justify-content: space-between;
  min-height: 51px;
  padding: 8px 16px;
  flex-wrap: wrap;
  border-bottom: 1px solid var(--line);
}
h2 { font-size: var(--fs-14); }
.rf-context-indicator, .compose-actions { color: var(--ink-muted); font-size: var(--fs-12); }
.context-mode-select { font-size: 0.8125rem; padding: 4px 8px; }
.chat-messages { flex: 1; min-height: 0; overflow-y: auto; padding: 18px; }
.empty-hint { line-height: 1.8; color: var(--ink-muted); }
.example { margin-top: 10px; }
.cross-example { margin-top: 18px; color: var(--brand-strong); }
.example-note { margin-top: 6px; font-size: var(--fs-12); }
.chat-bubble + .chat-bubble { margin-top: 20px; }
.sender { display: block; font-size: 0.8125rem; font-weight: 600; color: var(--ink-muted); margin-bottom: 4px; }
.bubble-assistant .sender { color: var(--brand-strong); }
.bubble-content { white-space: pre-wrap; overflow-wrap: anywhere; line-height: 1.7; }
.loading-bubble { color: var(--ink-muted); }
.chat-input-area {
  border: 1px solid var(--control-line);
  border-radius: var(--radius-lg);
  margin: 12px;
  padding: 10px;
}
.chat-input-area:focus-within { border-color: var(--brand); }
.chat-input-area textarea {
  display: block;
  width: 100%;
  resize: none;
  padding: 0;
  border: 0;
  line-height: 1.6;
  outline: none;
}
.compose-actions { justify-content: space-between; margin-top: 8px; }
.compose-actions button { min-height: 32px; padding-inline: 12px; }
.compose-actions button:disabled { background: var(--surface); border-color: var(--line); color: var(--ink-muted); opacity: 1; }
@media (max-width: 767px) {
  .compose-actions span { display: none; }
  .compose-actions button { min-height: 40px; margin-left: auto; }
  .chat-input-area textarea { font-size: 1rem; }
}
</style>
