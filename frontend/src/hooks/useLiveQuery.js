import { useCallback, useEffect, useRef, useState } from 'react'
import { api } from '../lib/api'
import { useEvents, useEventStream } from './useEventStream'
import { useShop } from './useShop'

// Fetch `path` and refetch (debounced) whenever one of `refreshOn` event types arrives.
export function useLiveQuery(path, { params, refreshOn = [], debounceMs = 300 } = {}) {
  const { shopId, ready } = useShop()
  const { connected } = useEventStream()
  const key = JSON.stringify([shopId, path, params || null])
  const [state, setState] = useState({ key: null, data: undefined, error: null })
  const [tick, setTick] = useState(0)
  const timer = useRef(null)

  useEffect(() => {
    if (!path || !ready) return
    let cancelled = false
    const [, p, prm] = JSON.parse(key)
    api
      .get(p, prm || undefined)
      .then((data) => !cancelled && setState({ key, data, error: null }))
      .catch((error) => !cancelled && setState((s) => ({ key, data: s.key === key ? s.data : undefined, error })))
    return () => {
      cancelled = true
    }
  }, [key, path, ready, tick])

  const refetch = useCallback(() => setTick((n) => n + 1), [])

  useEvents(refreshOn, () => {
    clearTimeout(timer.current)
    timer.current = setTimeout(refetch, debounceMs)
  })
  useEffect(() => () => clearTimeout(timer.current), [])

  // Catch up on anything missed while the stream was down (not on the first connect).
  const lost = useRef(false)
  const everConnected = useRef(false)
  useEffect(() => {
    if (connected) {
      if (lost.current) refetch()
      lost.current = false
      everConnected.current = true
    } else if (everConnected.current) {
      lost.current = true
    }
  }, [connected, refetch])

  const fresh = state.key === key
  return {
    data: fresh ? state.data : undefined,
    error: fresh ? state.error : null,
    loading: Boolean(path) && !fresh,
    refetch,
    setData: (updater) =>
      setState((s) => (s.key === key ? { ...s, data: typeof updater === 'function' ? updater(s.data) : updater } : s)),
  }
}
