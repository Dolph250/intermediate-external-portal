// Visitor accounts (public_api.py /auth/*). The signed-in visitor lives in state.auth.
import { api } from '../api'

import { publicReq } from '../requests'
import type { Args } from '../../types/api'

export const accountsApi = api.injectEndpoints({
  endpoints: (b) => ({
    signUp: b.mutation<any, Args>({ query: ([form]) => publicReq('/auth/signup/start', { method: 'POST', body: form }) }),
    resendSignupCode: b.mutation<any, Args>({ query: ([email]) => publicReq('/auth/signup/resend', { method: 'POST', body: { email } }) }),
    verifySignup: b.mutation<any, Args>({ query: ([email, code]) => publicReq('/auth/signup/verify', { method: 'POST', body: { email, code } }) }),
    signIn: b.mutation<any, Args>({ query: ([email, password]) => publicReq('/auth/login', { method: 'POST', body: { email, password } }) }),
    getMe: b.query<any, Args>({ query: () => publicReq('/auth/me', { auth: true }) }),
    forgotPassword: b.mutation<any, Args>({ query: ([email]) => publicReq('/auth/forgot-password', { method: 'POST', body: { email } }) }),
    checkResetLink: b.query<any, Args>({ query: ([token]) => publicReq(`/auth/reset-password?token=${encodeURIComponent(token)}`) }),
    resetPassword: b.mutation<any, Args>({ query: ([token, password]) => publicReq('/auth/reset-password', { method: 'POST', body: { token, password } }) }),
    changePassword: b.mutation<any, Args>({ query: ([currentPassword, newPassword]) =>
      publicReq('/auth/change-password', { method: 'POST', body: { currentPassword, newPassword }, auth: true }) }),
  }),
})
