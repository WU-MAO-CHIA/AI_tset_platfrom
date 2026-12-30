import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { usePagedList } from '../../src/composables/usePagedList'

type Page = { items: string[]; total: number }

function setupList(fetchPage: () => Promise<Page>) {
  let list!: ReturnType<typeof usePagedList<string>>
  const wrapper = mount({
    setup() {
      list = usePagedList(fetchPage)
      return () => null
    },
  })
  return { list, wrapper }
}

describe('usePagedList', () => {
  afterEach(() => vi.useRealTimers())

  it('keeps the latest sort when the first request finishes last', async () => {
    let finish!: (page: Page) => void
    const fetchPage = vi.fn()
      .mockImplementationOnce(() => new Promise<Page>(resolve => { finish = resolve }))
      .mockResolvedValueOnce({ items: ['new'], total: 1 })
    const { list, wrapper } = setupList(fetchPage)
    list.toggleSort('name')
    await flushPromises()
    finish({ items: ['old'], total: 1 })
    await flushPromises()
    expect(fetchPage).toHaveBeenLastCalledWith(expect.objectContaining({ sort_by: 'name', order: 'asc' }))
    expect(list.items.value).toEqual(['new'])
    expect(list.loading.value).toBe(false)
    wrapper.unmount()
  })

  it('returns to the previous page after deleting the last result on a page', async () => {
    const fetchPage = vi.fn()
      .mockResolvedValueOnce({ items: ['first'], total: 21 })
      .mockResolvedValueOnce({ items: [], total: 20 })
      .mockResolvedValueOnce({ items: ['first'], total: 20 })
    const { list, wrapper } = setupList(fetchPage)
    await flushPromises()
    list.page.value = 2
    await list.load()
    expect(list.page.value).toBe(1)
    expect(list.items.value).toEqual(['first'])
    expect(list.total.value).toBe(20)
    wrapper.unmount()
  })

  it('allows retry after a failed request', async () => {
    const fetchPage = vi.fn()
      .mockRejectedValueOnce(new Error('offline'))
      .mockResolvedValueOnce({ items: [], total: 0 })
    const { list, wrapper } = setupList(fetchPage)
    await flushPromises()
    expect(list.failed.value).toBe(true)
    await list.load()
    expect(list.failed.value).toBe(false)
    expect(list.loading.value).toBe(false)
    wrapper.unmount()
  })

  it('combines rapid searches and cancels pending searches on unmount', async () => {
    vi.useFakeTimers()
    const fetchPage = vi.fn().mockResolvedValue({ items: [], total: 0 })
    const { list, wrapper } = setupList(fetchPage)
    list.search()
    list.search()
    await vi.advanceTimersByTimeAsync(300)
    expect(fetchPage).toHaveBeenCalledTimes(2)
    list.search()
    wrapper.unmount()
    await vi.advanceTimersByTimeAsync(300)
    expect(fetchPage).toHaveBeenCalledTimes(2)
  })
})
