import { Save } from 'lucide-react'
import { useState } from 'react'
import { useShop } from '../../hooks/useShop'
import { useT } from '../../i18n'
import { api } from '../../lib/api'
import Button from '../ui/Button'
import { useToast } from '../ui/Toast'

const FIELDS = ['name', 'shop_type', 'phone', 'city', 'language']
const input = 'h-10 w-full rounded-control border-2 bg-bg px-3 text-sm focus:outline-none focus-visible:ring-2 focus-visible:ring-jade'

function Field({ label, children }) {
  return (
    <label className="flex flex-col gap-1 text-sm">
      <span className="font-semibold">{label}</span>
      {children}
    </label>
  )
}

// Remount (key) with a new shop to reset the form.
export default function ShopForm({ shop, onSaved }) {
  const { t } = useT()
  const toast = useToast()
  const { refresh } = useShop()
  const [form, setForm] = useState(() => Object.fromEntries(FIELDS.map((f) => [f, shop[f] ?? ''])))
  const [saving, setSaving] = useState(false)
  const set = (k) => (e) => setForm((f) => ({ ...f, [k]: e.target.value }))
  const changed = FIELDS.filter((f) => (shop[f] ?? '') !== form[f])

  const save = async (e) => {
    e.preventDefault()
    setSaving(true)
    try {
      await api.patch('/shop', Object.fromEntries(changed.map((f) => [f, form[f] === '' ? null : form[f]])))
      toast({ title: t('settings.saved'), tone: 'jade' })
      refresh()
      onSaved?.()
    } catch (err) {
      toast({ title: t('settings.saveFailed'), body: err.status ? err.message : t('common.backendDown'), tone: 'chili' })
    } finally {
      setSaving(false)
    }
  }

  return (
    <form onSubmit={save} className="grid gap-4 sm:grid-cols-2">
      <Field label={t('settings.field.name')}>
        <input className={input} value={form.name} onChange={set('name')} required />
      </Field>
      <Field label={t('settings.field.type')}>
        <select className={input} value={form.shop_type} onChange={set('shop_type')}>
          <option value="">—</option>
          {['pharmacy', 'kirana', 'general', 'electrical', 'shoes', 'clothing', 'hardware', 'other'].map((v) => (
            <option key={v} value={v}>
              {t(`settings.type.${v}`)}
            </option>
          ))}
        </select>
      </Field>
      <Field label={t('settings.field.phone')}>
        <input className={input} value={form.phone} onChange={set('phone')} type="tel" inputMode="tel" placeholder="+91…" />
      </Field>
      <Field label={t('settings.field.city')}>
        <input className={input} value={form.city} onChange={set('city')} />
      </Field>
      <Field label={t('settings.field.language')}>
        <select className={input} value={form.language} onChange={set('language')}>
          <option value="hi">हिन्दी</option>
          <option value="en">English</option>
        </select>
      </Field>
      <div className="flex items-end justify-end">
        <Button type="submit" variant="primary" icon={Save} loading={saving} disabled={!changed.length}>
          {t('settings.save')}
        </Button>
      </div>
    </form>
  )
}
