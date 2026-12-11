<template>
  <div>
    <p v-if="error" role="alert">{{ error }}</p>
    <p v-if="notice" role="status">{{ notice }}</p>
    <section>
      <h2>受測環境變數集</h2>
      <button type="button" :disabled="working" @click="editProfile()">新增變數集</button>
      <ul><li v-for="item in profiles" :key="item.id"><button type="button" @click="editProfile(item)">{{ item.name }}</button></li></ul>
      <form v-if="profile" @submit.prevent="saveProfile">
        <label>變數集名稱<input v-model.trim="profile.name" required maxlength="100" /></label>
        <div v-for="(item, index) in profile.rows" :key="index" class="variable-row">
          <label>變數名稱<input v-model.trim="item.name" pattern="[A-Za-z][A-Za-z0-9_]{0,63}" required /></label>
          <label>值<input v-model="item.value" :type="item.secret ? 'password' : 'text'" autocomplete="new-password"
            :placeholder="item.storedSecret ? '留空以保留既有值' : ''" maxlength="4096" /></label>
          <label><input v-model="item.secret" type="checkbox" /> 機密</label>
          <button v-if="profile.rows.length > 1" type="button" @click="profile.rows.splice(index, 1)">移除</button>
        </div>
        <button type="button" :disabled="profile.rows.length >= 40" @click="profile.rows.push(newVariable())">新增變數</button>
        <button type="submit" :disabled="working">儲存變數集</button>
        <button v-if="profile.id" type="button" :disabled="working" @click="removeProfile">刪除變數集</button>
      </form>
    </section>
    <section>
      <h2>共用 Robot Keyword</h2>
      <button type="button" :disabled="working" @click="resource = { name: '', content: '' }; selectedResource = null">新增資源</button>
      <ul><li v-for="item in resources" :key="item.name"><button type="button" @click="editResource(item)">{{ item.name }}</button></li></ul>
      <form v-if="resource" @submit.prevent="saveResource">
        <label>檔名<input v-model.trim="resource.name" :readonly="!!selectedResource" pattern="[a-z][a-z0-9_\-]{0,79}\.resource" required placeholder="login.resource" /></label>
        <label>Robot Framework 資源<textarea v-model="resource.content" required rows="8" maxlength="65536" placeholder="*** Keywords ***" /></label>
        <p v-if="resource.name">案例可匯入 <code>{{ resourceImport }}</code></p>
        <button type="submit" :disabled="working">儲存資源</button>
        <button v-if="selectedResource" type="button" :disabled="working" @click="removeResource">刪除資源</button>
      </form>
    </section>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { confirmAction } from '../composables/useConfirm'
import apiClient from '../services/apiClient'

interface Profile { id: string; name: string; variables: Record<string, { secret: boolean; value: string | null }> }
interface Variable { name: string; value: string; secret: boolean; storedSecret: boolean }
interface Resource { name: string; content: string }

const profiles = ref<Profile[]>([])
const resources = ref<Resource[]>([])
const profile = ref<{ id?: string; name: string; rows: Variable[] } | null>(null)
const resource = ref<Resource | null>(null)
const selectedResource = ref<string | null>(null)
const working = ref(false)
const error = ref('')
const notice = ref('')
const newVariable = (): Variable => ({ name: '', value: '', secret: false, storedSecret: false })
const resourceImport = computed(() => '${CURDIR}/../resources/' + resource.value?.name)

async function load() {
  const [p, r] = await Promise.all([
    apiClient.get<{ items: Profile[] }>('/environment-profiles'), apiClient.get<{ items: Resource[] }>('/shared-resources'),
  ])
  profiles.value = p.data.items
  resources.value = r.data.items
}

async function run(action: () => Promise<void>) {
  working.value = true
  error.value = ''
  notice.value = ''
  try {
    await action()
  } catch (e: any) {
    const detail = e?.response?.data?.detail
    error.value = typeof detail === 'string' ? detail : '無法完成設定操作'
  } finally { working.value = false }
}

function editProfile(item?: Profile) {
  profile.value = item ? {
    id: item.id, name: item.name, rows: Object.entries(item.variables).map(([name, data]) => ({
      name, value: data.value ?? '', secret: data.secret, storedSecret: data.secret,
    })),
  } : { name: '', rows: [newVariable()] }
}

async function saveProfile() {
  const selected = profile.value
  if (!selected) return
  await run(async () => {
    const variables = Object.fromEntries(selected.rows.map(item => [item.name, {
      secret: item.secret, value: item.secret && item.storedSecret && !item.value ? null : item.value,
    }]))
    if (Object.keys(variables).length !== selected.rows.length) { error.value = '請使用不同的變數名稱'; return }
    const body = { name: selected.name, variables }
    if (selected.id) await apiClient.put(`/environment-profiles/${selected.id}`, body)
    else await apiClient.post('/environment-profiles', body)
    profile.value = null
    await load()
    notice.value = '已儲存變數集。'
  })
}

async function removeProfile() {
  const id = profile.value?.id
  if (!id || !await confirmAction({ title: '刪除此變數集？', danger: true })) return
  await run(async () => {
    await apiClient.delete(`/environment-profiles/${id}`)
    profile.value = null
    await load()
  })
}

function editResource(item: Resource) {
  selectedResource.value = item.name
  resource.value = { ...item }
}

async function saveResource() {
  const selected = resource.value
  if (!selected) return
  await run(async () => {
    await apiClient.put(`/shared-resources/${encodeURIComponent(selected.name)}`, { content: selected.content })
    await load()
    selectedResource.value = selected.name
    notice.value = '已儲存共用資源。'
  })
}

async function removeResource() {
  const name = selectedResource.value
  if (!name || !await confirmAction({ title: `刪除 ${name}？`, danger: true })) return
  await run(async () => {
    await apiClient.delete(`/shared-resources/${encodeURIComponent(name)}`)
    selectedResource.value = null
    resource.value = null
    await load()
  })
}

onMounted(() => run(load))
</script>

<style scoped>
section { margin-bottom: 1.5rem; }
form { display: grid; gap: .65rem; max-width: 52rem; margin: .75rem 0; }
label { display: flex; align-items: center; gap: .5rem; }
.variable-row { display: flex; flex-wrap: wrap; gap: .75rem; }
</style>
