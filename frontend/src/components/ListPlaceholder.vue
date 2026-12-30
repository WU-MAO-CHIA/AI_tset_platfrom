<template>
  <div v-if="loading" class="skeleton" role="status" aria-label="載入中">
    <div v-for="i in 5" :key="i"><span></span><span></span><span></span></div>
  </div>
  <div v-else class="list-message" role="status">
    <template v-if="failed">
      <p>無法載入{{ subject }}，請稍後再試。</p>
      <button class="btn-secondary" @click="$emit('retry')">重新載入</button>
    </template>
    <template v-else-if="filtered">
      <p>沒有符合條件的{{ subject }}。</p>
      <button class="btn-secondary" @click="$emit('reset')">清除篩選</button>
    </template>
    <template v-else>
      <h2>還沒有{{ subject }}</h2>
      <p class="muted"><slot /></p>
    </template>
  </div>
</template>

<script setup lang="ts">
defineProps<{ loading: boolean; failed: boolean; filtered: boolean; subject: string }>()
defineEmits<{ retry: []; reset: [] }>()
</script>

<style scoped>
.list-message, .skeleton {
  background: var(--paper);
  border: 1px solid var(--line);
  border-radius: var(--radius-lg);
}
.list-message { display: grid; justify-items: center; text-align: center; padding: 64px 24px; gap: 10px; }
.skeleton div { display: grid; grid-template-columns: 15% 40% 20%; gap: 10%; padding: 20px 16px; }
.skeleton span { height: 14px; border-radius: 4px; background: var(--neutral-bg); }
</style>
