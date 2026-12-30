import { onMounted, onUnmounted, ref, shallowRef } from 'vue'

interface Query {
  page: number
  page_size: number
  sort_by: string
  order: 'asc' | 'desc'
}

export function usePagedList<T>(fetchPage: (query: Query) => Promise<{ items: T[]; total: number }>) {
  const items = shallowRef<T[]>([])
  const total = ref(0)
  const page = ref(1)
  const pageSize = 20
  const sortBy = ref('created_at')
  const order = ref<Query['order']>('desc')
  const loading = ref(true)
  const failed = ref(false)
  let timer: ReturnType<typeof setTimeout>
  let request = 0

  async function load() {
    clearTimeout(timer)
    const current = ++request
    loading.value = true
    failed.value = false
    try {
      const result = await fetchPage({
        page: page.value, page_size: pageSize, sort_by: sortBy.value, order: order.value,
      })
      if (current !== request) return
      // 刪除末頁最後一筆時，回到仍有資料的頁面。
      const lastPage = Math.max(1, Math.ceil(result.total / pageSize))
      if (page.value > lastPage) {
        page.value = lastPage
        await load()
        return
      }
      items.value = result.items
      total.value = result.total
    } catch {
      if (current === request) failed.value = true
    } finally {
      if (current === request) loading.value = false
    }
  }

  function search() {
    clearTimeout(timer)
    timer = setTimeout(() => {
      page.value = 1
      load()
    }, 300)
  }

  function toggleSort(column: string) {
    order.value = sortBy.value === column && order.value === 'asc' ? 'desc' : 'asc'
    sortBy.value = column
    page.value = 1
    load()
  }

  onMounted(load)
  onUnmounted(() => {
    clearTimeout(timer)
    request++
  })

  return { items, total, page, pageSize, sortBy, order, loading, failed, load, search, toggleSort }
}
