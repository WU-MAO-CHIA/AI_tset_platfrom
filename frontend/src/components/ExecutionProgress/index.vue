<template>
  <div class="execution-progress">
    <div class="progress-header">
      <h3>執行進度</h3>
      <StatusBadge class="status-badge" :status="store.executionStatus" :label="statusLabel" />
      <button
        v-if="auth.isEditor && ['pending', 'running'].includes(store.executionStatus ?? '')"
        class="btn-danger"
        data-testid="cancel-execution"
        :disabled="cancelling"
        @click="handleCancel"
      >
        {{ cancelling ? '取消中...' : store.executionStatus === 'pending' ? '取消排隊' : '停止執行' }}
      </button>
    </div>

    <p v-if="store.executionStatus === 'pending'" class="queue-notice" data-testid="queue-notice">{{ queueText }}</p>

    <div class="overall-progress">
      <div class="progress-bar" role="progressbar" aria-label="案例進度" :aria-valuenow="progressPercent">
        <div class="progress-fill" :style="{ width: progressPercent + '%' }" />
      </div>
      <span class="progress-text">{{ store.completedCases }} / {{ store.totalCases }}</span>
    </div>

    <div class="stats">
      <span class="stat pass">通過 {{ store.passedCases }}</span>
      <span class="stat fail">失敗 {{ store.failedCases }}</span>
      <span v-if="store.runningCases.length > 0" class="stat running">
        執行中：{{ store.runningCases.join(', ') }}
      </span>
    </div>

    <div v-if="store.errorMessage" class="error-message">
      {{ store.errorMessage }}
    </div>
    <div v-if="store.streamMessage" role="status">
      {{ store.streamMessage }}
    </div>
  </div>
</template>

<script setup lang="ts">
defineOptions({ name: 'ExecutionProgress' })

import { computed, onMounted, onUnmounted, ref } from 'vue'
import { useAuthStore } from '../../stores/authStore'
import { useExecutionStore } from '../../stores/executionStore'
import { cancelExecution, isTerminalEvent, streamExecution } from '../../services/executionApi'
import StatusBadge from '../StatusBadge/index.vue'

const props = defineProps<{ executionId: string }>()
const emit = defineEmits<{ (e: 'completed'): void }>()

const store = useExecutionStore()
const auth = useAuthStore()
const cancelling = ref(false)

const STATUS_LABELS: Record<string, string> = {
  idle: '待命',
  pending: '排隊中',
  running: '執行中',
  completed: '完成',
  failed: '失敗',
  error: '錯誤',
  interrupted: '已中斷',
  cancelled: '已取消',
}

const statusLabel = computed(() => STATUS_LABELS[store.executionStatus] ?? store.executionStatus)

const queueText = computed(() => {
  if (store.queueAhead === null) return '排隊中'
  if (store.queueAhead === 0) return '排隊中（下一個就輪到）'
  return `排隊中（前面還有 ${store.queueAhead} 筆）`
})

async function handleCancel() {
  cancelling.value = true
    store.errorMessage = ''
  try {
    await cancelExecution(props.executionId)
    // 狀態由串流的 execution_cancelled 事件更新
  } catch (e: any) {
    store.errorMessage = e?.response?.data?.detail?.message || e?.message || '取消失敗'
  } finally {
    cancelling.value = false
  }
}

const progressPercent = computed(() => {
  if (!store.totalCases) return 0
  return Math.round((store.completedCases / store.totalCases) * 100)
})

let evtSource: EventSource | null = null

onMounted(() => {
  store.startExecution(props.executionId)
  evtSource = streamExecution(props.executionId, (data) => {
    store.handleSSEEvent(data as Record<string, unknown>)
    const event = data as { event?: string }
    // 後端執行錯誤留在此頁，供使用者查看失敗原因。
    if (isTerminalEvent(data) && event.event !== 'execution_error') {
      emit('completed')
    }
  }, true)
})

onUnmounted(() => {
  evtSource?.close()
})
</script>

<style scoped>
.execution-progress { display: flex; flex-direction: column; gap: 12px; }
.progress-header button { margin-left: auto; }
.progress-header { display: flex; flex-wrap: wrap; align-items: center; gap: 12px; }
.progress-header h3 { font-size: var(--fs-16); font-weight: 600; }

.queue-notice {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 10px 14px;
  border-radius: var(--radius);
  background: var(--queued-bg);
  color: var(--queued);
}

.overall-progress { display: flex; align-items: center; gap: 12px; }
.progress-bar { flex: 1; height: 6px; border-radius: 5px; background: var(--neutral-bg); overflow: hidden; }
.progress-fill { height: 100%; background: var(--brand); transition: width 0.3s; }
.progress-text { color: var(--ink-muted); font: 13px var(--font-mono); }

.stats { display: flex; flex-wrap: wrap; gap: 16px; overflow-wrap: anywhere; font-size: var(--fs-14); }
.stat.pass { color: var(--pass); }
.stat.fail { color: var(--fail); }
.stat.running { color: var(--running); }

.error-message { color: var(--fail); background: var(--fail-bg); padding: 10px 14px; border-radius: var(--radius); }
</style>
