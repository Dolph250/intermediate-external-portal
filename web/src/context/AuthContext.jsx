import { createContext, useCallback, useContext, useEffect, useState } from 'react'
import { getMe, getToken, setToken, signIn as apiSignIn, signUp as apiSignUp } from '../services/api'

// Who is signed in. The token lives in localStorage; the user is reloaded from /auth/me.
const AuthContext = createContext(null)

export function AuthProvider({ children }) {
  const [user, setUser] = useState(null)
  const [ready, setReady] = useState(false)

  const refresh = useCallback(async () => {
    if (!getToken()) { setUser(null); setReady(true); return null }
    try { const me = await getMe(); setUser(me); return me }
    catch { setToken(null); setUser(null); return null }
    finally { setReady(true) }
  }, [])

  useEffect(() => { refresh() }, [refresh])

  const signIn = async (email, password) => {
    const r = await apiSignIn(email, password)
    setToken(r.token); setUser(r.user); return r.user
  }
  const signUp = async (form) => {
    const r = await apiSignUp(form)
    setToken(r.token); setUser(r.user); return r.user
  }
  const signOut = () => { setToken(null); setUser(null) }

  return <AuthContext.Provider value={{ user, ready, signIn, signUp, signOut, refresh, setUser }}>{children}</AuthContext.Provider>
}
export const useAuth = () => useContext(AuthContext)
