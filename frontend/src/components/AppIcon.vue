<template>
  <svg :width="size" :height="size" viewBox="0 0 24 24" fill="none" stroke="currentColor"
    stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
    <path :d="paths[name]" />
  </svg>
</template>

<script setup lang="ts">
const paths = {
  cases: 'M6 4h12a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2ZM9 2h6v4H9zM8 13l3 3 5-6',
  checklists: 'M8 6h13M8 12h13M8 18h13M3 6h.5M3 12h.5M3 18h.5',
  schedules: 'M8 2v4m8-4v4M4 10h16M5 4h14q2 0 2 2v13q0 2-2 2H5q-2 0-2-2V6q0-2 2-2ZM8 15h3',
  database: 'M4 6a8 3 0 1 0 16 0 8 3 0 1 0-16 0Zm0 0v12a8 3 0 0 0 16 0V6M4 12a8 3 0 0 0 16 0',
  dashboard: 'M2 12h5l3-9 4 18 3-9h5',
  runner: 'M4 4h16q2 0 2 2v10q0 2-2 2H4q-2 0-2-2V6q0-2 2-2ZM8 21h8m-4-3v3M7 9l2 2-2 2m5 0h4',
  admin: 'M12 3 4 6v5q0 7 8 11 8-4 8-11V6ZM9 12l2 2 4-5',
  panel: 'M5 4h14q2 0 2 2v12q0 2-2 2H5q-2 0-2-2V6q0-2 2-2Zm4 0v16',
  code: 'm7 7-5 5 5 5m10-10 5 5-5 5M14 4l-4 16',
  run: 'M6 4v16l14-8Z',
  compact: 'M3 5h18M3 10h18M3 15h18M3 20h18',
  comfortable: 'M3 5h18M3 12h18M3 19h18',
  diff: 'M9 4H5v16h4M15 4h4v16h-4M12 4v16',
  send: 'M12 20V4M5 11l7-7 7 7',
  account: 'M16 7a4 4 0 1 1-8 0 4 4 0 1 1 8 0ZM4 21v-1a6 6 0 0 1 6-6h4a6 6 0 0 1 6 6v1',
  lock: 'M7 10V7a5 5 0 0 1 10 0v3M6 10h12a2 2 0 0 1 2 2v7a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2v-7a2 2 0 0 1 2-2ZM12 15v2',
  eye: 'M2 12Q12-4 22 12Q12 28 2 12ZM15 12a3 3 0 1 1-6 0 3 3 0 1 1 6 0Z',
  hidden: 'M3 3l18 18M9 5q7-2 13 7l-3 4M5 8l-3 4q6 9 13 7M10 10a3 3 0 0 0 4 4',
  arrow: 'M4 12h16m-6-6 6 6-6 6',
  refresh: 'M20 4v6h-6M4 20v-6h6M4 9a8.5 8.5 0 0 1 16 1M20 15a8.5 8.5 0 0 1-16-1',
  download: 'M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5',
  back: 'M20 12H4m6-6-6 6 6 6',
  plus: 'M5 12h14M12 5v14',
  search: 'M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0Zm-2 5 6 6',
  menu: 'M3 5h18M3 12h18M3 19h18',
  close: 'M5 5l14 14M19 5 5 19',
  logout: 'M10 4H5a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h5M9 12h12m-5-5 5 5-5 5',
  edit: 'm4 16 12-12q2-2 4 0t0 4L8 20l-5 1Zm10-10 4 4M13 21h8',
  trash: 'M3 6h18M9 6V3h6v3M5 6l1 14q0 1 2 1h8q2 0 2-1l1-14M10 10v7m4-7v7',
  sort: 'm8 9 4-4 4 4M8 15l4 4 4-4',
  asc: 'M6 11l6-6 6 6M12 5v14',
  desc: 'M6 13l6 6 6-6M12 5v14',
}
withDefaults(defineProps<{ name: keyof typeof paths; size?: number }>(), { size: 18 })
</script>
