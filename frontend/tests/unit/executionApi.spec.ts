import { describe, it, expect, vi, afterEach } from 'vitest'
import { isTerminalEvent, streamExecution } from '../../src/services/executionApi'

describe('isTerminalEvent', () => {
  it.each(['execution_completed', 'execution_error', 'execution_interrupted', 'execution_cancelled'])('%s ends the stream', (event) => {
    expect(isTerminalEvent({ event })).toBe(true)
  })

  it.each(['execution_started', 'execution_queued', 'case_started', 'case_completed', 'pabot_started'])('%s does not', (event) => {
    expect(isTerminalEvent({ event })).toBe(false)
  })

  it('handles malformed data', () => {
    expect(isTerminalEvent(null)).toBe(false)
    expect(isTerminalEvent({})).toBe(false)
  })
})

describe('streamExecution', () => {
  const originalEventSource = globalThis.EventSource

  afterEach(() => {
    globalThis.EventSource = originalEventSource
  })

  it('allows transient reconnects and fails only after repeated errors or CLOSED state', () => {
    const instances: any[] = []
    class FakeEventSource {
      static CLOSED = 2
      readyState = 0
      onmessage: ((e: MessageEvent) => void) | null = null
      onerror: (() => void) | null = null
      close = vi.fn(() => { this.readyState = 2 })
      constructor(public url: string, public opts: any) {
        instances.push(this)
      }
    }
    globalThis.EventSource = FakeEventSource as any

    const events: unknown[] = []
    streamExecution('exec-1', (d) => events.push(d))
    const es = instances[0]

    // 暫時斷線 (readyState = 0 CONNECTING) 不應立刻 close
    es.onerror?.()
    es.onerror?.()
    expect(es.close).not.toHaveBeenCalled()
    expect(events).toEqual([])

    // 收到訊息後重設錯誤計數
    es.onmessage?.({ data: JSON.stringify({ event: 'case_started', case_number: 'TC-1' }) } as MessageEvent)
    es.onerror?.()
    es.onerror?.()
    expect(es.close).not.toHaveBeenCalled()

    // 連續 3 次失敗才關閉並送出 execution_error
    es.onerror?.()
    expect(es.close).toHaveBeenCalledTimes(1)
    expect(events.at(-1)).toEqual({ event: 'execution_error', message: 'SSE connection failed' })
  })
})
