<template>
  <div class="page execution-page">
    <div v-if="!executionId" class="no-execution">
      <p>無執行中的任務</p>
      <button @click="$router.push('/checklists')"><AppIcon name="back" :size="16" />返回清單</button>
    </div>

    <template v-else>
      <div class="page-heading">
        <h1>測試執行</h1>
        <button class="btn-secondary" @click="$router.push('/checklists')"><AppIcon name="back" :size="16" />返回清單</button>
      </div>

      <p class="muted">執行 ID <span class="mono">{{ executionId }}</span></p>
      <ExecutionProgress
        :execution-id="executionId"
        @completed="handleCompleted"
      />
    </template>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import AppIcon from '../components/AppIcon.vue'
import ExecutionProgress from '../components/ExecutionProgress/index.vue'

const route = useRoute()
const router = useRouter()

const executionId = computed(() => (route.params.id as string) || (route.query.execution_id as string) || null)

function handleCompleted() {
  if (executionId.value) {
    router.push(`/results/${executionId.value}`)
  }
}
</script>

<style scoped>
p { overflow-wrap: anywhere; padding-bottom: 16px; border-bottom: 1px solid var(--line); margin-bottom: 24px; }
</style>
