<template>
  <div class="toolbar" :class="{ compact }">
    <label class="search-bar">
      <AppIcon name="search" />
      <input v-model="keyword" type="search" :aria-label="label" :placeholder="label" data-testid="search-input" />
    </label>
    <slot />
    <span class="count" role="status">{{ total == null ? '' : `共 ${total} 筆` }}</span>
    <button type="button" class="density" :aria-pressed="compact" aria-label="緊湊表格"
      :title="compact ? '切換為舒適間距' : '切換為緊湊間距'" @click="compact = !compact">
      <AppIcon :name="compact ? 'compact' : 'comfortable'" :size="16" />
      {{ compact ? '緊湊' : '舒適' }}
    </button>
  </div>
</template>

<script setup lang="ts">
import { useLocalStorage } from '@vueuse/core'
import AppIcon from './AppIcon.vue'

const compact = useLocalStorage('platform.table.compact', false)
defineProps<{ label: string; total?: number }>()
const keyword = defineModel<string>({ required: true })
</script>

<style scoped>
.toolbar { display: flex; align-items: center; gap: 12px; margin-bottom: 16px; }
.search-bar { position: relative; width: min(340px, 50%); display: flex; align-items: center; }
.search-bar svg { position: absolute; left: 12px; pointer-events: none; color: var(--ink-muted); }
.search-bar input { padding-left: 38px; width: 100%; height: 36px; min-width: 0; }
.toolbar :slotted(select) { height: 36px; min-width: 144px; max-width: 32%; }
.count { margin-left: auto; color: var(--ink-muted); white-space: nowrap; font-size: 0.8125rem; }
.density { display: inline-flex; align-items: center; gap: 7px; padding-inline: 10px; height: 36px; color: var(--ink-muted); font-size: 0.8125rem; }
.density:hover { color: var(--ink); background: var(--surface); }
@media (max-width: 767px) {
  .density { display: none; }
  .toolbar { flex-wrap: wrap; gap: 10px; }
  .search-bar { flex: 1 1 65%; }
  .toolbar :slotted(select) { max-width: calc(100% - 88px); }
  .search-bar input, .toolbar :slotted(select) { font-size: 1rem; height: 44px; }
}
</style>
