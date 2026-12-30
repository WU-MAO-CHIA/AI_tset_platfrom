<template>
  <section>
    <div class="section-heading">
      <h2>Webhook 投遞紀錄</h2>
      <button class="btn-secondary" type="button" :disabled="working" @click="load">
        <AppIcon name="refresh" :size="16" />重新整理
      </button>
    </div>
    <p v-if="working" role="status" class="muted">正在更新投遞紀錄…</p>
    <p v-if="enabled === false" class="muted">尚未啟用。請在後端設定 NOTIFICATION_WEBHOOK_URL 並重新啟動服務。</p>
    <p v-if="error" class="error-text" role="alert">{{ error }}</p>
    <p class="empty-state" v-if="!error && !working && enabled !== null && !items.length">目前沒有投遞紀錄。</p>
    <table class="data-table responsive-table" v-if="items.length">
      <thead><tr><th>時間</th><th>通知</th><th>狀態</th><th>嘗試次數</th><th>投遞錯誤</th><th class="align-end">操作</th></tr></thead>
      <tbody>
        <tr v-for="item in items" :key="item.id">
          <td class="mono muted" data-label="時間">{{ item.created_at ? formatDateTime(item.created_at) : '—' }}</td>
          <td class="cell-title">{{ item.message }}</td>
          <td data-label="狀態"><StatusBadge :status="item.status" :label="labels[item.status]" /></td>
          <td data-label="嘗試次數">{{ item.attempts }}</td>
          <td data-label="投遞錯誤">{{ item.last_error || '—' }}</td>
          <td class="cell-actions align-end"><button class="btn-secondary btn-sm" v-if="item.status === 'failed' && enabled" type="button" :disabled="working" @click="retry(item.id)">重新排入佇列</button></td>
        </tr>
      </tbody>
    </table>
  </section>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'
import AppIcon from './AppIcon.vue'
import StatusBadge from './StatusBadge/index.vue'
import apiClient from '../services/apiClient'
import { formatDateTime } from '../utils/format'

interface Delivery {
  id: string
  message: string
  status: string
  attempts: number
  created_at: string | null
  last_error: string | null
}

const endpoint = '/admin/notifications'
const labels: Record<string, string> = { pending: '等待中', sent: '已送達', failed: '已停止重試' }
const items = ref<Delivery[]>([])
const enabled = ref<boolean | null>(null)
const working = ref(false)
const error = ref('')

async function load() {
  working.value = true
  error.value = ''
  try {
    const { data } = await apiClient.get<{ enabled: boolean; items: Delivery[] }>(endpoint)
    enabled.value = data.enabled
    items.value = data.items
  } catch {
    error.value = '無法載入通知紀錄'
  } finally {
    working.value = false
  }
}

async function retry(id: string) {
  working.value = true
  error.value = ''
  try {
    await apiClient.post(`${endpoint}/${encodeURIComponent(id)}/retry`)
    await load()
  } catch {
    error.value = '無法重新排程投遞'
  } finally {
    working.value = false
  }
}

onMounted(load)
</script>

<style scoped>
section { overflow-wrap: anywhere; }
table { margin-top: 16px; }
button { white-space: nowrap; }
</style>
