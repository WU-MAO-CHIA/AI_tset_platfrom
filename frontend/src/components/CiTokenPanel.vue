<template>
  <section>
    <h2>CI/CD 憑證</h2>
    <p>憑證可觸發這份清單，並讀取該憑證建立的執行結果。</p>
    <form class="token-form" @submit.prevent="create">
      <label>名稱<input v-model.trim="name" maxlength="100" required /></label>
      <label>有效天數<input v-model.number="days" type="number" min="1" max="365" required /></label>
      <button type="submit" :disabled="working">建立憑證</button>
    </form>
    <p v-if="error" role="alert">{{ error }}</p>
    <div v-if="createdToken" class="token-secret" role="status">
      <label>僅顯示一次，請存入 CI 的機密變數。<input :value="createdToken" readonly autocomplete="off" spellcheck="false" /></label>
      <button type="button" @click="createdToken = ''">已保存</button>
    </div>
    <table v-if="tokens.length">
      <thead><tr><th>名稱</th><th>到期</th><th>狀態</th><th>操作</th></tr></thead>
      <tbody>
        <tr v-for="token in tokens" :key="token.id">
          <td>{{ token.name }}</td>
          <td>{{ formatDateTime(token.expires_at) }}</td>
          <td>{{ token.revoked_at ? '已撤銷' : Date.parse(token.expires_at) <= Date.now() ? '已到期' : '有效' }}</td>
          <td><button v-if="!token.revoked_at" type="button" :disabled="working" @click="revoke(token)">撤銷</button></td>
        </tr>
      </tbody>
    </table>
  </section>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'
import apiClient from '../services/apiClient'
import { formatDateTime } from '../utils/format'
import { confirmAction } from '../composables/useConfirm'

interface TokenRecord {
  id: string
  name: string
  expires_at: string
  revoked_at: string | null
}

const props = defineProps<{ checklistId: string }>()
const endpoint = '/admin/ci-tokens'
const tokens = ref<TokenRecord[]>([])
const name = ref('')
const days = ref(90)
const createdToken = ref('')
const error = ref('')
const working = ref(false)

async function load() {
  const { data } = await apiClient.get<{ items: TokenRecord[] }>(endpoint, { params: { checklist_id: props.checklistId } })
  tokens.value = data.items
}

async function run(action: () => Promise<void>, errorMessage: string) {
  working.value = true
  error.value = ''
  try {
    await action()
  } catch {
    error.value = errorMessage
  } finally {
    working.value = false
  }
}

async function create() {
  await run(async () => {
    const { data } = await apiClient.post<TokenRecord & { token: string }>(endpoint, {
      name: name.value, expires_in_days: days.value, checklist_id: props.checklistId,
    })
    const { token, ...record } = data
    createdToken.value = token
    tokens.value = [record, ...tokens.value]
    name.value = ''
  }, '無法建立 CI 憑證')
}

async function revoke(token: TokenRecord) {
  if (!await confirmAction({ title: `撤銷 CI 憑證「${token.name}」？`, danger: true })) return
  await run(async () => {
    await apiClient.delete(`${endpoint}/${token.id}`)
    token.revoked_at = new Date().toISOString()
    createdToken.value = ''
  }, '無法撤銷 CI 憑證')
}

onMounted(() => run(load, '無法載入 CI 憑證'))
</script>

<style scoped>
.token-form { display: flex; flex-wrap: wrap; gap: .75rem; align-items: end; }
label { display: grid; gap: .5rem; }
.token-secret { display: grid; gap: .5rem; max-width: 40rem; margin: .75rem 0; }
table { width: 100%; margin-top: 1rem; border-collapse: collapse; text-align: left; }
td, th { padding: .5rem; border-bottom: 1px solid var(--border, #ddd); }
</style>
