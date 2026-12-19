import { createContext, useCallback, useContext, useMemo, useState } from 'react'

const THEME_KEY = 'ss.theme'
const ThemeContext = createContext({ theme: 'light', setTheme: () => {} })

export function ThemeProvider({ children }) {
  // index.html sets data-theme before first paint.
  const [theme, setThemeState] = useState(() => document.documentElement.dataset.theme || 'light')
  const setTheme = useCallback((next) => {
    document.documentElement.dataset.theme = next
    document.querySelector('meta[name="theme-color"]')?.setAttribute('content', next === 'dark' ? '#14110F' : '#FFF8EC')
    localStorage.setItem(THEME_KEY, next)
    setThemeState(next)
  }, [])
  const value = useMemo(() => ({ theme, setTheme }), [theme, setTheme])
  return <ThemeContext.Provider value={value}>{children}</ThemeContext.Provider>
}

// Charts call this so they re-render (and re-read CSS vars) on theme change.
export function useTheme() {
  return useContext(ThemeContext)
}
