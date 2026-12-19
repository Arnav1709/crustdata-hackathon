import { Bell, CloudSunRain, FileSpreadsheet, FileText, Image, Mic, Plus, RotateCcw, Sparkles } from 'lucide-react'
import { useState } from 'react'
import { useLiveQuery } from '../../hooks/useLiveQuery'
import { useShop } from '../../hooks/useShop'
import { useT } from '../../i18n'
import { api } from '../../lib/api'
import { kindOf } from '../chat/useChat'
import Button from '../ui/Button'
import Card from '../ui/Card'
import { useToast } from '../ui/Toast'
import JobsTicker from './JobsTicker'

const FILE_ICON = { voice: Mic, photo: Image, document: FileText }
const fileIcon = (name) => (/\.(xlsx|xls|csv)$/i.test(name) ? FileSpreadsheet : FILE_ICON[kindOf(name)])
const kb = (size) => (size ? `${Math.max(1, Math.round(size / 1024))} KB` : '')

export default function DemoControls({ chat, jobs, disabled }) {
  const { t } = useT()
  const toast = useToast()
  const { shop, online, setShopId, refresh } = useShop()
  const files = useLiveQuery('/demo/files')
  const [busy, setBusy] = useState(null)
  const [hidden, setHidden] = useState({})

  const demoApi = files.error?.status !== 404
  const jobsApi = jobs.error?.status !== 404

  // quiet404: the endpoint exists but this job type isn't registered yet, so just hide the control.
  const call = async (id, fn, okTitle, quiet404 = false) => {
    setBusy(id)
    try {
      const res = await fn()
      if (okTitle) toast({ title: okTitle, tone: 'jade' })
      return res
    } catch (err) {
      if (err.status === 404) setHidden((h) => ({ ...h, [id]: true }))
      if (!(quiet404 && err.status === 404)) toast({ title: t('demo.controls.failed'), body: err.status ? `HTTP ${err.status}` : t('common.backendDown'), tone: 'chili' })
    } finally {
      setBusy(null)
    }
  }

  const simulate = (id, jobType) => call(id, () => api.post('/jobs', { job_type: jobType }), t('demo.controls.queued', { job: jobType }), true).then(() => jobs.refetch())

  const newShop = async () => {
    const created = await call('new', () => api.post('/shops', {}), t('demo.controls.shopCreated'))
    if (created?.id) {
      setShopId(created.id)
      refresh()
    }
  }

  const reset = async () => {
    const ok = await call('reset', () => api.post('/demo/preload', { reset: true }), t('demo.controls.resetQueued'))
    if (ok !== undefined) refresh()
  }

  const fileList = Array.isArray(files.data) ? files.data : []

  return (
    <Card title={t('demo.controls.title')} icon={Sparkles} bodyClassName="flex flex-col gap-3 p-4">
      <div className="flex flex-wrap gap-2">
        {jobsApi && !hidden.signals && (
          <Button variant="violet" size="sm" icon={CloudSunRain} loading={busy === 'signals'} disabled={disabled} onClick={() => simulate('signals', 'signals.daily')}>
            {t('demo.controls.signals')}
          </Button>
        )}
        {jobsApi && !hidden.morning && (
          <Button variant="marigold" size="sm" icon={Bell} loading={busy === 'morning'} disabled={disabled} onClick={() => simulate('morning', 'alerts.morning')}>
            {t('demo.controls.morning')}
          </Button>
        )}
        <span className="flex-1" />
        {demoApi && !hidden.reset && (
          <Button size="sm" icon={RotateCcw} loading={busy === 'reset'} disabled={!online} onClick={reset} title={shop?.is_demo === false ? t('demo.controls.resetHint') : undefined}>
            {t('demo.controls.reset')}
          </Button>
        )}
        {!hidden.new && (
          <Button size="sm" variant="ghost" icon={Plus} loading={busy === 'new'} disabled={!online} onClick={newShop}>
            {t('demo.controls.newShop')}
          </Button>
        )}
      </div>

      {demoApi && fileList.length > 0 && (
        <div>
          <p className="mb-1.5 text-xs font-bold uppercase tracking-wide text-muted">{t('demo.controls.files')}</p>
          <ul className="flex flex-wrap gap-2">
            {fileList.map((f) => {
              const Icon = fileIcon(f.name)
              return (
                <li key={f.name}>
                  <button
                    type="button"
                    disabled={disabled}
                    onClick={() => chat.sendDemoFile(f).catch(() => {})}
                    title={`${f.name}${f.size ? ` · ${kb(f.size)}` : ''}`}
                    aria-label={t('demo.controls.sendFile', { name: f.label || f.name })}
                    className="press flex max-w-[14rem] items-center gap-1.5 rounded-full border-2 bg-surface-2 py-0.5 pl-0.5 pr-2.5 text-13 font-semibold shadow-hard-xs disabled:opacity-50"
                  >
                    <span className="grid h-6 w-6 shrink-0 place-items-center rounded-full border-1.5 bg-surface">
                      <Icon aria-hidden className="h-3 w-3" strokeWidth={2.4} />
                    </span>
                    <span className="truncate">{f.label || f.name}</span>
                  </button>
                </li>
              )
            })}
          </ul>
        </div>
      )}

      <div className="border-t-2 border-dashed border-ink/25 pt-3">
        <JobsTicker initial={jobs.data} />
      </div>
    </Card>
  )
}
