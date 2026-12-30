<template>
  <th scope="col" :aria-sort="active ? (order === 'asc' ? 'ascending' : 'descending') : undefined">
    <button type="button" @click="$emit('sort')">
      <slot />
      <AppIcon :name="active ? order : 'sort'" :size="16" />
    </button>
  </th>
</template>

<script setup lang="ts">
import AppIcon from './AppIcon.vue'
defineProps<{ active: boolean; order: 'asc' | 'desc' }>()
defineEmits<{ sort: [] }>()
</script>

<style scoped>
th button {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font: inherit;
  white-space: nowrap;
  color: inherit;
  background: none;
  border: 0;
  margin: -6px;
  padding: 0 6px;
}
th button:hover, th[aria-sort] button { color: var(--brand-strong); }
</style>
