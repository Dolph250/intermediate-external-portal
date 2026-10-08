// All calls to the public portal API live here, so pages never build URLs.
export const API = (import.meta.env.VITE_PUBLIC_API || 'http://localhost:8040').replace(/\/$/, '')
export const ACCESS_API = (import.meta.env.VITE_ACCESS_API || '').replace(/\/$/, '')

const TOKEN_KEY = 'rsa-portal-token'
export const getToken = () => { try { return localStorage.getItem(TOKEN_KEY) } catch { return null } }
export const setToken = (t) => { try { t ? localStorage.setItem(TOKEN_KEY, t) : localStorage.removeItem(TOKEN_KEY) } catch {} }

async function request(path, { method = 'GET', body, auth = false } = {}) {
  const headers = {}
  if (body !== undefined) headers['Content-Type'] = 'application/json'
  const token = getToken()
  if (auth && token) headers.Authorization = `Bearer ${token}`
  let res
  try {
    res = await fetch(`${API}${path}`, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) })
  } catch {
    throw new Error('The data portal could not be reached. Check your connection and try again.')
  }
  const data = await res.json().catch(() => ({}))
  if (!res.ok) {
    const err = new Error(data.detail || `Request failed (${res.status})`)
    err.status = res.status
    throw err
  }
  return data
}

const enc = (fqn) => encodeURIComponent(fqn)

// ---- catalogue
export const getStats = () => request('/stats')
export const getThemes = () => request('/themes')
export const getDatasets = () => request('/datasets')
export const getDataset = (fqn) => request(`/datasets/${enc(fqn)}`)
export const getSample = (fqn) => request(`/datasets/${enc(fqn)}/sample`)
export const getMapLayer = (fqn, limit = 5000) => request(`/datasets/${enc(fqn)}/map?limit=${limit}`)
export const countView = (fqn, visitor) => request(`/datasets/${enc(fqn)}/view`, { method: 'POST', body: { visitor } })
export const countShare = (fqn, platform) => request(`/datasets/${enc(fqn)}/share`, { method: 'POST', body: { platform } })

// ---- accounts
export const signUp = (form) => request('/auth/signup', { method: 'POST', body: form })
export const signIn = (email, password) => request('/auth/login', { method: 'POST', body: { email, password } })
export const getMe = () => request('/auth/me', { auth: true })
export const forgotPassword = (email) => request('/auth/forgot-password', { method: 'POST', body: { email } })
export const checkResetLink = (token) => request(`/auth/reset-password?token=${encodeURIComponent(token)}`)
export const resetPassword = (token, password) =>
  request('/auth/reset-password', { method: 'POST', body: { token, password } })
export const changePassword = (currentPassword, newPassword) =>
  request('/auth/change-password', { method: 'POST', body: { currentPassword, newPassword }, auth: true })

// ---- data access
export const requestAccess = (form) => request('/access/request', { method: 'POST', body: form, auth: true })
export const getMyAccess = () => request('/me/access', { auth: true })
export const submitDataRequest = (form) => request('/data-requests', { method: 'POST', body: form, auth: true })

// The first rows of a dataset with an approved token (data-access API, any server version):
// { data: [{column: value}], pagination: { page, limit, total, pages } }
export async function getDataRows(fqn, token, limit = 10) {
  const res = await fetch(`${ACCESS_API}/data/${fqn}?token=${encodeURIComponent(token)}&page=1&limit=${limit}`)
  const data = await res.json().catch(() => ({}))
  if (!res.ok) { const e = new Error(data.detail || `Request failed (${res.status})`); e.status = res.status; throw e }
  return data
}

// Download links for an approved token (served by the data-access API).
// format: 'csv' (attributes) or 'geojson' (attributes + geometry, EPSG:4326)
export const downloadUrl = (fqn, token, format = 'csv') =>
  `${ACCESS_API}/data/${fqn}/download.${format}?token=${encodeURIComponent(token)}`

// ---- "Ask the data" (local assistant while it has no server)
export const CHAT_ENABLED = import.meta.env.VITE_ENABLE_CHAT === 'true'
const ASSISTANT = (import.meta.env.VITE_ASSISTANT_URL || 'http://localhost:8000').replace(/\/$/, '')
export async function askTheData(q) {
  const res = await fetch(`${ASSISTANT}/ask`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ q }),
  })
  if (!res.ok) throw new Error(`The assistant returned ${res.status}`)
  return res.json()
}
