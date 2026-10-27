// The signed-in visitor. The token is remembered in this browser (config/services.ts);
// the visitor's details are reloaded from GET /auth/me. Read with useAuth() (context/AuthContext.tsx),
// which also offers signIn / signUp / signOut.
import { createAsyncThunk, createSlice, type PayloadAction } from '@reduxjs/toolkit'
import type { User } from '../types'

export interface AuthState { user: User | null; ready: boolean }
import { getMe, getToken, setToken } from '../../services/api'

export const refreshUser = createAsyncThunk<User | null>('auth/refresh', async () => {
  if (!getToken()) return null
  try { return await getMe() } catch { setToken(null); return null }
})

const authSlice = createSlice({
  name: 'auth',
  initialState: { user: null, ready: false } as AuthState,
  reducers: {
    userSet: (s, a: PayloadAction<User | null>) => { s.user = a.payload },
  },
  extraReducers: (b) => {
    b.addCase(refreshUser.fulfilled, (s, a) => { s.user = a.payload; s.ready = true })
     .addCase(refreshUser.rejected, (s) => { s.user = null; s.ready = true })
  },
})
export const { userSet } = authSlice.actions
export default authSlice.reducer
