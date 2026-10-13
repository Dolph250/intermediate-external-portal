import { useMemo } from 'react'
import { useDispatch, useSelector } from 'react-redux'
import { toggled } from '../store/slices/themeSlice'

// Light / dark mode, remembered per browser and applied as <html data-theme>. It lives in the
// Redux store (state.theme, store/slices/themeSlice.js):  const { dark, toggle } = useTheme()
export function ThemeProvider({ children }) { return children }

export const useTheme = () => {
  const dispatch = useDispatch()
  const dark = useSelector((s) => s.theme.dark)
  return useMemo(() => ({ dark, toggle: () => dispatch(toggled()) }), [dark, dispatch])
}
