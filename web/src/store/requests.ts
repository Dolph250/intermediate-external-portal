// How each service is called: address, headers and error wording. These only describe a
// request; src/store/baseQuery.ts sends it.
import { ACCESS_API, API, ASSISTANT, getToken } from '../config/services'
import type { Req } from './types'

export interface PublicOpts { method?: string; body?: unknown; auth?: boolean }
export interface AssistantOpts { method?: string; body?: unknown; ignoreDetail?: boolean; strictJson?: boolean }

const UNREACHABLE = 'The data portal could not be reached. Check your connection and try again.'

// public_api.py. auth: send the visitor's Bearer token (only to the portal's own API).
export const publicReq = (path: string, { method = 'GET', body, auth = false }: PublicOpts = {}): Req => {
  const headers: Record<string, string> = {}
  if (body !== undefined) headers['Content-Type'] = 'application/json'
  const token = getToken()
  if (auth && token) headers.Authorization = `Bearer ${token}`
  return { url: `${API}${path}`, method, headers, body: body === undefined ? undefined : JSON.stringify(body),
           fallback: 'Request failed ({status})', networkError: UNREACHABLE }
}

// data rows with an approved token (access_api.py)
export const dataRowsReq = (fqn: string, token: string, limit = 10): Req => ({
  url: `${ACCESS_API}/data/${fqn}?token=${encodeURIComponent(token)}&page=1&limit=${limit}`,
  fallback: 'Request failed ({status})' })

// "Ask the data" (assistant_api.py) - answers can take a while
export const assistantReq = (path: string, { method = 'GET', body, ignoreDetail = false, strictJson = false }: AssistantOpts = {}): Req => ({
  url: `${ASSISTANT}${path}`, method, headers: body === undefined ? {} : { 'Content-Type': 'application/json' },
  body: body === undefined ? undefined : JSON.stringify(body), timeout: 120000,
  errorText: 'The assistant returned', ignoreDetail, strictJson })

// map layer GeoJSON for the dataset map (MapModal)
export const mapReq = (fqn: string): Req => {
  const token = getToken()
  return { url: `${API}/datasets/${encodeURIComponent(fqn)}/map`, timeout: 120000, fallback: '{status}',
           headers: token ? { Authorization: `Bearer ${token}` } : {} }
}
