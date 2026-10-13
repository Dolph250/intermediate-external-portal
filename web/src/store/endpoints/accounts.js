// Visitor accounts (public_api.py /auth/*). The signed-in visitor lives in state.auth.
import { api } from '../api'
import { publicReq } from '../requests'

export const accountsApi = api.injectEndpoints({
  endpoints: (b) => ({
    signUp: b.mutation({ query: ([form]) => publicReq('/auth/signup', { method: 'POST', body: form }) }),
    signIn: b.mutation({ query: ([email, password]) => publicReq('/auth/login', { method: 'POST', body: { email, password } }) }),
    getMe: b.query({ query: () => publicReq('/auth/me', { auth: true }) }),
    forgotPassword: b.mutation({ query: ([email]) => publicReq('/auth/forgot-password', { method: 'POST', body: { email } }) }),
    checkResetLink: b.query({ query: ([token]) => publicReq(`/auth/reset-password?token=${encodeURIComponent(token)}`) }),
    resetPassword: b.mutation({ query: ([token, password]) => publicReq('/auth/reset-password', { method: 'POST', body: { token, password } }) }),
    changePassword: b.mutation({ query: ([currentPassword, newPassword]) =>
      publicReq('/auth/change-password', { method: 'POST', body: { currentPassword, newPassword }, auth: true }) }),
  }),
})
