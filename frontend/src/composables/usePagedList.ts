import { onBeforeMount, onUnmounted, ref, shallowRef } from 'vue'

interface Query {
  page: number
  page_size: number
  sort_by: string
  order: 'asc' | 'desc'
}

type Page<T> = { items: T[]; total: number }

export function usePagedList<T>(
  fetchPage: (query: Query) => Promise<Page<T>>,
  options: { pageSize?: number; cachedPage?: (query: Query) => Page<T> | undefined } = {},
) {
  const items = shallowRef<T[]>([])
  const total = ref(0)
  const page = ref(1)
  const pageSize = options.pageSize ?? 20
  const sortBy = ref('created_at')
  const order = ref<Query['order']>('desc')
  const loading = ref(true)
  const failed = ref(false)
  let timer: ReturnType<typeof setTimeout>
  let request = 0

  async function load() {
    clearTimeout(timer)
    const current = ++request
    const query = { page: page.value, page_size: pageSize, sort_by: sortBy.value, order: order.value }
    const cached = options.cachedPage?.(query)
    items.value = cached?.items ?? []
    total.value = cached?.total ?? 0
    loading.value = !cached
    failed.value = false
    try {
      const result = await fetchPage(query)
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

  onBeforeMount(load)
  onUnmounted(() => {
    clearTimeout(timer)
    request++
  })

  return { items, total, page, pageSize, sortBy, order, loading, failed, load, search, toggleSort }
}
