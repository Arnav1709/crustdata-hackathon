import { useEffect, useRef, useState } from 'react'

const TYPES = [
  ['audio/ogg;codecs=opus', 'ogg'],
  ['audio/webm;codecs=opus', 'webm'],
  ['audio/mp4', 'm4a'],
]

// MediaRecorder wrapper; stop() resolves to a File (or null when cancelled).
export function useRecorder() {
  const [recording, setRecording] = useState(false)
  const [seconds, setSeconds] = useState(0)
  const rec = useRef(null)
  const supported = typeof window !== 'undefined' && 'MediaRecorder' in window && !!navigator.mediaDevices?.getUserMedia

  useEffect(() => {
    if (!recording) return
    const started = Date.now()
    const id = setInterval(() => setSeconds(Math.floor((Date.now() - started) / 1000)), 250)
    return () => clearInterval(id)
  }, [recording])

  useEffect(() => () => rec.current?.stream.getTracks().forEach((tr) => tr.stop()), [])

  const start = async () => {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true })
    const [mimeType, ext] = TYPES.find(([type]) => MediaRecorder.isTypeSupported(type)) || ['', 'webm']
    const recorder = new MediaRecorder(stream, mimeType ? { mimeType } : undefined)
    const chunks = []
    recorder.ondataavailable = (e) => e.data.size && chunks.push(e.data)
    rec.current = { recorder, stream, chunks, ext, mimeType: recorder.mimeType || mimeType }
    recorder.start()
    setSeconds(0)
    setRecording(true)
  }

  const finish = (keep) =>
    new Promise((resolve) => {
      const r = rec.current
      if (!r) return resolve(null)
      r.recorder.onstop = () => {
        r.stream.getTracks().forEach((tr) => tr.stop())
        rec.current = null
        setRecording(false)
        if (!keep || !r.chunks.length) return resolve(null)
        const type = r.mimeType.split(';')[0] || 'audio/webm'
        resolve(new File(r.chunks, `voice-${Date.now()}.${r.ext}`, { type }))
      }
      r.recorder.stop()
    })

  return { supported, recording, seconds, start, stop: () => finish(true), cancel: () => finish(false) }
}
