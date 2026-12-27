import { defineStore } from 'pinia'
import { shallowRef } from 'vue'
import { listChecklists, type ChecklistListResponse } from '../services/checklistApi'

export const CHECKLIST_PAGE_SIZE = 20

// 只預載預設排序的第一頁，搜尋與其他分頁不共用這份資料。
export const useChecklistOverviewStore = defineStore('checklistOverview', () => {
  const firstPage = shallowRef<ChecklistListResponse>()
  let pending: Promise<ChecklistListResponse> | undefined

  function clear() {
    pending = undefined
    firstPage.value = undefined
  }

  async function refresh() {
    if (pending) return pending
    const request = listChecklists(1, CHECKLIST_PAGE_SIZE, undefined, 'created_at', 'desc')
    pending = request
    try {
      const data = await request
      // 登出或清單變更後，較早發出的請求不可覆蓋新資料。
      if (pending === request) firstPage.value = data
      return data
    } finally {
      if (pending === request) pending = undefined
    }
  }

  function patch(id: string, changes: { name?: string; case_count?: number }) {
    pending = undefined
    if (!firstPage.value) return
    firstPage.value = {
      ...firstPage.value,
      items: firstPage.value.items.map(item => item.id === id ? { ...item, ...changes } : item),
    }
  }

  return { firstPage, clear, refresh, patch }
})
