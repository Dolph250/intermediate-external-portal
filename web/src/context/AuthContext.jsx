import { useEffect, useMemo } from 'react'
import { useDispatch, useSelector } from 'react-redux'
import { setToken, signIn as apiSignIn, signUp as apiSignUp } from '../services/api'
import { refreshUser, userSet } from '../store/slices/authSlice'

// Who is signed in. The visitor lives in the Redux store (state.auth, store/slices/authSlice.js);
// the token in localStorage. AuthProvider loads the visitor once; useAuth() reads it:
//   const { user, ready, signIn, signUp, signOut, refresh, setUser } = useAuth()
export function AuthProvider({ children }) {
  const dispatch = useDispatch()
  useEffect(() => { dispatch(refreshUser()) }, [dispatch])
  return children
}

export const useAuth = () => {
  const dispatch = useDispatch()
  const { user, ready } = useSelector((s) => s.auth)
  const actions = useMemo(() => ({
    signIn: async (email, password) => {
      const r = await apiSignIn(email, password)
      setToken(r.token); dispatch(userSet(r.user)); return r.user
    },
    signUp: async (form) => {
      const r = await apiSignUp(form)
      setToken(r.token); dispatch(userSet(r.user)); return r.user
    },
    signOut: () => { setToken(null); dispatch(userSet(null)) },
    refresh: () => dispatch(refreshUser()).unwrap(),
    setUser: (u) => dispatch(userSet(u)),
  }), [dispatch])
  return { user, ready, ...actions }
}
