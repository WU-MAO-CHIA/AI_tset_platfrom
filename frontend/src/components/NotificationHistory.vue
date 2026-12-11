<template>
  <section>
    <h2>Webhook 投遞紀錄</h2>
    <button type="button" :disabled="working" @click="load">重新整理</button>
    <p v-if="enabled === false">尚未啟用。請在後端設定 NOTIFICATION_WEBHOOK_URL 並重新啟動服務。</p>
    <p v-if="error" role="alert">{{ error }}</p>
    <p v-if="!working && enabled !== null && !items.length">目前沒有投遞紀錄。</p>
    <table v-if="items.length">
      <thead><tr><th>時間</th><th>通知</th><th>狀態</th><th>嘗試次數</th><th>投遞錯誤</th><th>操作</th></tr></thead>
      <tbody>
        <tr v-for="item in items" :key="item.id">
          <td>{{ item.created_at ? formatDateTime(item.created_at) : '—' }}</td>
          <td>{{ item.message }}</td><td>{{ labels[item.status] || item.status }}</td>
          <td>{{ item.attempts }}</td><td>{{ item.last_error || '—' }}</td>
          <td><button v-if="item.status === 'failed' && enabled" type="button" :disabled="working" @click="retry(item.id)">重新排入佇列</button></td>
        </tr>
      </tbody>
    </table>
  </section>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'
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
table { width: 100%; margin-top: 1rem; border-collapse: collapse; text-align: left; }
td, th { padding: .5rem; border-bottom: 1px solid var(--border, #ddd); }
</style>
