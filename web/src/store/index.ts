// The public portal's Redux store: all global state lives here.
//
//   state.auth       the signed-in visitor (slices/authSlice.ts)
//   state.catalogue  published datasets and headline figures (slices/catalogueSlice.ts)
//   state.theme      light / dark mode (slices/themeSlice.ts)
//   state.api        every server answer, managed by Redux Toolkit Query (api.ts + endpoints/)
//
// Open the Redux DevTools browser extension (npm run dev) to watch every request and change.
import { configureStore } from '@reduxjs/toolkit'
import { setupListeners } from '@reduxjs/toolkit/query'
import { api, bindStore } from './api'
import auth from './slices/authSlice'
import catalogue from './slices/catalogueSlice'
import theme, { applyTheme } from './slices/themeSlice'
import './endpoints'

export const store = configureStore({
  reducer: { auth, catalogue, theme, [api.reducerPath]: api.reducer },
  middleware: (getDefault) => getDefault().concat(api.middleware),
  devTools: import.meta.env.DEV,
})
bindStore(store)

export type RootState = ReturnType<typeof store.getState>
export type AppDispatch = typeof store.dispatch
setupListeners(store.dispatch)

let lastDark: boolean | null = null
const syncTheme = () => {
  const dark = store.getState().theme.dark
  if (dark !== lastDark) { lastDark = dark; applyTheme(dark) }
}
syncTheme()
store.subscribe(syncTheme)
