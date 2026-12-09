// The one place the portal talks to its servers. Every API call - catalogue, accounts, data access,
// assistant - is a Redux Toolkit Query request that ends here (downloads use secureFetch below).
//
// Why one place: the security rules are applied to every request, not remembered per call:
//   * only the portal's own services: the URL must be on SERVICE_ORIGINS (or this site), so a
//     crafted value can never send the session token or data to another site;
//   * only http(s) URLs, no credentials in the URL, no javascript:/data: tricks;
//   * no cookies are sent (credentials 'omit'): the portal signs in with a Bearer token;
//   * nothing is cached by the browser (cache 'no-store') - answers can hold restricted data;
//   * every request times out (30 s, the assistant 120 s) instead of hanging;
//   * error messages from the server are shortened and stripped of HTML before they are shown.
// The transport underneath is the browser's built-in fetch (as in every Redux Toolkit app).
import type { BaseQueryFn } from '@reduxjs/toolkit/query'
import { SERVICE_ORIGINS } from '../config/services'
import type { ApiError, Req } from '../types/api'


const trusted = new Set<string>()
const originOf = (u: string): string | null => { try { return new URL(u, location.href).origin } catch { return null } }
SERVICE_ORIGINS.forEach(u => { const o = originOf(u); if (o) trusted.add(o) })
trusted.add(location.origin)

export function checkUrl(url: string): string {
  let u: URL
  try { u = new URL(url, location.href) } catch { throw new Error('Blocked: not a valid address.') }
  if (u.protocol !== 'https:' && u.protocol !== 'http:') throw new Error('Blocked: only http(s) requests are allowed.')
  if (u.username || u.password) throw new Error('Blocked: credentials in a URL are not allowed.')
  if (!trusted.has(u.origin)) throw new Error(`Blocked: ${u.origin} is not a portal service.`)
  return u.toString()
}

const clean = (s: unknown): string => String(s ?? '').replace(/<[^>]*>/g, ' ').replace(/\s+/g, ' ').trim().slice(0, 500)

// args: { url, method, headers, body (string), credentials, timeout, label, errorText,
//         detailKeys, ignoreDetail, strictJson }
export const hardenedBaseQuery: BaseQueryFn<Req, unknown, ApiError> = async (args) => {
  const { url, method = 'GET', headers = {}, body, credentials = 'omit', timeout = 30000,
          label = '', errorText, detailKeys = ['detail'], ignoreDetail = false, strictJson = false,
          networkError, fallback: template } = args
  let target
  try { target = checkUrl(url) } catch (e) { return { error: { status: 'BLOCKED', message: e.message } } }
  const ctrl = new AbortController()
  const timer = setTimeout(() => ctrl.abort(), timeout)
  let r: Response
  try {
    r = await fetch(target, { method, headers, body, credentials, cache: 'no-store',
                              referrerPolicy: 'strict-origin-when-cross-origin', signal: ctrl.signal })
  } catch (e) {
    clearTimeout(timer)
    const msg = e?.name === 'AbortError' ? `No answer within ${Math.round(timeout / 1000)} s.` : (networkError || e?.message || 'Network error')
    return { error: { status: 'FETCH_ERROR', message: msg } }
  }
  clearTimeout(timer)
  let data: any
  if (strictJson && r.ok) {
    try { data = await r.json() } catch (e) { return { error: { status: 'PARSING_ERROR', message: e.message } } }
  } else {
    data = await r.json().catch(() => ({}))
  }
  if (!r.ok) {
    const detail = ignoreDetail ? null : detailKeys.map(k => data?.[k]).find(v => typeof v === 'string' && v)
    const fallback = template ? template.replace('{status}', String(r.status))
      : errorText ? `${errorText} ${r.status}` : `${label} -> ${r.status}`
    return { error: { status: r.status, message: clean(detail || fallback) } }
  }
  return { data }
}

// For files (ZIP, CSV, GeoJSON downloads): the same address check, timeout and no-store, but the
// answer is returned as a Response and kept out of the Redux state (files are not app state).
export async function secureFetch(url: string, { timeout = 120000 }: { timeout?: number } = {}): Promise<Response> {
  const target = checkUrl(url)
  const ctrl = new AbortController()
  const timer = setTimeout(() => ctrl.abort(), timeout)
  try {
    return await fetch(target, { credentials: 'omit', cache: 'no-store',
                                 referrerPolicy: 'strict-origin-when-cross-origin', signal: ctrl.signal })
  } finally { clearTimeout(timer) }
}
