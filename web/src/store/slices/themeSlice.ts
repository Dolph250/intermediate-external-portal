// Light / dark mode, remembered per browser and applied as <html data-theme> (see store/index.ts).
import { createSlice } from '@reduxjs/toolkit'

const initial = (): boolean => {
  try {
    const saved = localStorage.getItem('rsa-portal-theme')
    if (saved) return saved === 'dark'
  } catch {}
  return window.matchMedia?.('(prefers-color-scheme: dark)').matches || false
}

const themeSlice = createSlice({
  name: 'theme',
  initialState: { dark: initial() },
  reducers: { toggled: (s) => { s.dark = !s.dark } },
})
export const { toggled } = themeSlice.actions
export default themeSlice.reducer

export function applyTheme(dark: boolean): void {
  document.documentElement.dataset.theme = dark ? 'dark' : 'light'
  try { localStorage.setItem('rsa-portal-theme', dark ? 'dark' : 'light') } catch {}
}
