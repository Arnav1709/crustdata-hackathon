import { useCallback, useMemo, useState } from 'react'
import { useEvents } from '../../hooks/useEventStream'
import { useLiveQuery } from '../../hooks/useLiveQuery'
import { api, uid } from '../../lib/api'
import { useToast } from '../ui/Toast'
import { useT } from '../../i18n'

const asList = (data) => (Array.isArray(data) ? data : data?.messages || [])

// Chat state: history + live SSE + POST responses, deduped by event id, plus optimistic bubbles.
export function useChat() {
  const history = useLiveQuery('/chat/messages', { params: { limit: 100 } })
  const [live, setLive] = useState([])
  const [temps, setTemps] = useState([])
  const [pending, setPending] = useState(0)
  const toast = useToast()
  const { t } = useT()

  const merge = useCallback((events) => {
    const incoming = events.filter((e) => e?.type === 'chat.message')
    if (!incoming.length) return
    setLive((list) => [...list, ...incoming])
    const inbound = incoming.filter((e) => e.payload?.direction === 'in')
    if (inbound.length) {
      setTemps((list) =>
        list.filter((tmp) => !inbound.some((e) => (tmp.text && e.payload.text === tmp.text) || (tmp.file_name && e.payload.file_name === tmp.file_name))),
      )
    }
  }, [])

  useEvents(['chat.message'], (e) => merge([e]))

  const messages = useMemo(() => {
    const byId = new Map()
    for (const e of [...asList(history.data), ...live]) if (e?.id != null) byId.set(e.id, e)
    return [...byId.values()].sort((a, b) => a.id - b.id)
  }, [history.data, live])

  const run = useCallback(
    async (promise, temp) => {
      if (temp) setTemps((list) => [...list, temp])
      setPending((n) => n + 1)
      try {
        const res = await promise()
        merge(asList(res))
        if (temp) setTemps((list) => list.filter((x) => x.id !== temp.id))
        return res
      } catch (err) {
        if (temp) setTemps((list) => list.map((x) => (x.id === temp.id ? { ...x, failed: true } : x)))
        toast({ title: t('demo.chat.sendFailed'), body: err.status ? `HTTP ${err.status}` : t('common.backendDown'), tone: 'chili' })
        throw err
      } finally {
        setPending((n) => n - 1)
      }
    },
    [merge, toast, t],
  )

  const temp = (fields) => ({ id: `tmp-${uid()}`, direction: 'in', ...fields })

  return {
    messages,
    temps,
    typing: pending > 0,
    loading: history.loading,
    error: history.error,
    sendText: (text) => run(() => api.post('/chat/messages', { text }), temp({ kind: 'text', text })),
    sendFile: (file, { asVoice = false, caption, durationS } = {}) =>
      run(
        () => api.upload('/chat/upload', file, { caption, as_voice: asVoice ? 'true' : undefined }),
        temp({ kind: asVoice ? 'voice' : file.type?.startsWith('image/') ? 'photo' : 'document', file_name: file.name, text: caption, durationS }),
      ),
    sendAction: (action) => run(() => api.post('/chat/action', { action })),
    sendDemoFile: (file) =>
      run(
        () => api.post('/demo/send', { name: file.name }),
        temp({ kind: kindOf(file.name), file_name: file.name }),
      ),
  }
}

// action id → button text, from every bot message that offered it (callback echoes carry no label).
export function buttonLabels(events) {
  const labels = {}
  for (const e of events) for (const row of e?.payload?.buttons || []) for (const b of row) if (b.action) labels[b.action] = b.text
  return labels
}

export function kindOf(name = '') {
  const ext = name.split('.').pop().toLowerCase()
  if (['ogg', 'oga', 'opus', 'mp3', 'm4a', 'wav', 'webm'].includes(ext)) return 'voice'
  if (['jpg', 'jpeg', 'png', 'webp', 'heic'].includes(ext)) return 'photo'
  return 'document'
}
