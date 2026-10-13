import { useMemo } from 'react'
import { useAppDispatch, useAppSelector } from '../store/hooks'
import { toggled } from '../store/slices/themeSlice'

// Light / dark mode, remembered per browser and applied as <html data-theme>. It lives in the
// Redux store (state.theme, store/slices/themeSlice.ts):  const { dark, toggle } = useTheme()
export function ThemeProvider({ children }: { children?: any }) { return children }

export const useTheme = () => {
  const dispatch = useAppDispatch()
  const dark = useAppSelector((s) => s.theme.dark)
  return useMemo(() => ({ dark, toggle: () => dispatch(toggled()) }), [dark, dispatch])
}
