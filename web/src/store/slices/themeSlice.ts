// Light / dark mode, remembered per browser and applied as <html data-theme> (see store/index.ts).
import { createSlice } from '@reduxjs/toolkit'

// The portal is light only (decided November 2026): the toggle is gone and a dark choice saved
// earlier is ignored. The dark styles stay in the CSS should it come back.
const initial = (): boolean => false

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
