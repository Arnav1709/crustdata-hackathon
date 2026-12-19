import { createContext, useContext, useEffect, useEffectEvent, useMemo, useRef, useState } from 'react'
import { buildUrl } from '../lib/api'
import { useShop } from './useShop'

const EventStreamContext = createContext({ connected: false, subscribe: () => () => {} })

export function EventStreamProvider({ children }) {
  const { shopId, ready } = useShop()
  const [connected, setConnected] = useState(false)
  const listeners = useRef(new Set())

  useEffect(() => {
    if (!ready) return
    let source
    let retry
    let delay = 1000
    let closed = false

    const open = () => {
      source = new EventSource(buildUrl('/stream', { shop_id: shopId }))
      source.onopen = () => {
        delay = 1000
        setConnected(true)
      }
      source.onmessage = (msg) => {
        let event
        try {
          event = JSON.parse(msg.data)
        } catch {
          return
        }
        for (const l of listeners.current) if (!l.types || l.types.includes(event.type)) l.fn(event)
      }
      source.onerror = () => {
        setConnected(false)
        // The browser retries on its own unless the response was an HTTP error (readyState CLOSED).
        if (source.readyState === EventSource.CLOSED && !closed) {
          retry = setTimeout(open, delay)
          delay = Math.min(delay * 2, 15000)
        }
      }
    }
    open()
    return () => {
      closed = true
      clearTimeout(retry)
      source?.close()
      setConnected(false)
    }
  }, [shopId, ready])

  const value = useMemo(
    () => ({
      connected,
      subscribe: (types, fn) => {
        const entry = { types: types?.length ? types : null, fn }
        listeners.current.add(entry)
        return () => listeners.current.delete(entry)
      },
    }),
    [connected],
  )
  return <EventStreamContext.Provider value={value}>{children}</EventStreamContext.Provider>
}

export function useEventStream() {
  return useContext(EventStreamContext)
}

// types: [] or null = every event
export function useEvents(types, handler) {
  const { subscribe } = useContext(EventStreamContext)
  const onEvent = useEffectEvent(handler)
  const key = (types || []).join(',')
  useEffect(() => subscribe(key ? key.split(',') : null, (e) => onEvent(e)), [subscribe, key])
}
