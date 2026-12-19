import { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react'

const LANG_KEY = 'ss.lang'
const modules = import.meta.glob('./locales/*.js', { eager: true })

// { ns: { en: {...}, hi: {...} } }, ns = file name
const catalog = Object.fromEntries(
  Object.entries(modules).map(([path, mod]) => [path.match(/([^/]+)\.js$/)[1], mod.default]),
)

function lookup(lang, key) {
  const dot = key.indexOf('.')
  const table = catalog[key.slice(0, dot)]?.[lang]
  if (!table) return undefined
  const rest = key.slice(dot + 1)
  if (rest in table) return table[rest]
  return rest.split('.').reduce((node, part) => (node == null ? undefined : node[part]), table)
}

function interpolate(str, vars) {
  if (!vars || typeof str !== 'string') return str
  return str.replace(/\{(\w+)\}/g, (m, k) => (vars[k] ?? m))
}

const I18nContext = createContext(null)

export function I18nProvider({ children }) {
  const [lang, setLangState] = useState(() => localStorage.getItem(LANG_KEY) || 'en')

  useEffect(() => {
    document.documentElement.lang = lang
  }, [lang])

  const setLang = useCallback((next) => {
    localStorage.setItem(LANG_KEY, next)
    setLangState(next)
  }, [])

  // The shop's language applies until someone taps EN/हि on this device.
  const followShop = useCallback((next) => {
    if (!localStorage.getItem(LANG_KEY) && (next === 'hi' || next === 'en')) setLangState(next)
  }, [])

  const t = useCallback(
    (key, vars) => interpolate(lookup(lang, key) ?? lookup('en', key) ?? key, vars),
    [lang],
  )

  const value = useMemo(() => ({ t, lang, setLang, followShop }), [t, lang, setLang, followShop])
  return <I18nContext.Provider value={value}>{children}</I18nContext.Provider>
}

export function useT() {
  return useContext(I18nContext)
}
