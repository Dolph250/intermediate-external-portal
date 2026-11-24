import { useEffect, useMemo } from 'react'
import { useAppDispatch, useAppSelector } from '../store/hooks'
import { setToken, signIn as apiSignIn, signUp as apiSignUp, verifySignup as apiVerifySignup } from '../services/api'
import { refreshUser, userSet } from '../store/slices/authSlice'

// Who is signed in. The visitor lives in the Redux store (state.auth, store/slices/authSlice.ts);
// the token in localStorage. AuthProvider loads the visitor once; useAuth() reads it:
//   const { user, ready, signIn, signUp, verifySignUp, signOut, refresh, setUser } = useAuth()
export function AuthProvider({ children }: { children?: any }) {
  const dispatch = useAppDispatch()
  useEffect(() => { dispatch(refreshUser()) }, [dispatch])
  return children
}

export const useAuth = () => {
  const dispatch = useAppDispatch()
  const { user, ready } = useAppSelector((s) => s.auth)
  const actions = useMemo(() => ({
    signIn: async (email, password) => {
      const r = await apiSignIn(email, password)
      setToken(r.token); dispatch(userSet(r.user)); return r.user
    },
    // step 1: the form; the server emails a code and answers {verify, email, digits, minutes, resendIn}
    signUp: async (form) => apiSignUp(form),
    // step 2: the code from the email creates the account and signs in
    verifySignUp: async (email, code) => {
      const r = await apiVerifySignup(email, code)
      setToken(r.token); dispatch(userSet(r.user)); return r.user
    },
    signOut: () => { setToken(null); dispatch(userSet(null)) },
    refresh: () => dispatch(refreshUser()).unwrap(),
    setUser: (u) => dispatch(userSet(u)),
  }), [dispatch])
  return { user, ready, ...actions }
}
