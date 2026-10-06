import { createContext, useContext, useEffect, useState } from 'react'

// Light / dark mode, remembered per browser and applied as <html data-theme>.
const ThemeContext = createContext({ dark: false, toggle: () => {} })

export function ThemeProvider({ children }) {
  const [dark, setDark] = useState(() => {
    try {
      const saved = localStorage.getItem('rsa-portal-theme')
      if (saved) return saved === 'dark'
    } catch {}
    return window.matchMedia?.('(prefers-color-scheme: dark)').matches || false
  })
  useEffect(() => {
    document.documentElement.dataset.theme = dark ? 'dark' : 'light'
    try { localStorage.setItem('rsa-portal-theme', dark ? 'dark' : 'light') } catch {}
  }, [dark])
  return <ThemeContext.Provider value={{ dark, toggle: () => setDark((d) => !d) }}>{children}</ThemeContext.Provider>
}
export const useTheme = () => useContext(ThemeContext)
