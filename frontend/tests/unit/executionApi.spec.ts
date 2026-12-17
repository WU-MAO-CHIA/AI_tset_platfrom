import { describe, it, expect, vi, afterEach } from 'vitest'
import { isTerminalEvent, streamExecution } from '../../src/services/executionApi'

describe('isTerminalEvent', () => {
  it.each(['execution_completed', 'execution_error', 'execution_interrupted', 'execution_cancelled'])('%s ends the stream', (event) => {
    expect(isTerminalEvent({ event })).toBe(true)
  })

  it.each(['execution_started', 'execution_queued', 'case_started', 'case_completed', 'pabot_started', 'stream_error', 'stream_reconnected'])('%s does not', (event) => {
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

  it('keeps reconnecting and reports a permanent disconnect separately from execution failure', () => {
    const instances: any[] = []
    class FakeEventSource {
      static CLOSED = 2
      readyState = 0
      onmessage: ((e: MessageEvent) => void) | null = null
      onopen: (() => void) | null = null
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

    es.onerror?.()
    es.onerror?.()
    es.onerror?.()
    es.onerror?.()
    expect(es.close).not.toHaveBeenCalled()
    expect(events).toEqual([expect.objectContaining({ event: 'stream_error', retrying: true })])

    es.onopen?.()
    expect(events.at(-1)).toEqual({ event: 'stream_reconnected' })
    es.onmessage?.({ data: JSON.stringify({ event: 'case_started', case_number: 'TC-1' }) } as MessageEvent)
    expect(events.at(-1)).toEqual({ event: 'case_started', case_number: 'TC-1' })

    es.readyState = FakeEventSource.CLOSED
    es.onerror?.()
    expect(events.at(-1)).toEqual(expect.objectContaining({ event: 'stream_error', retrying: false }))
  })
})
