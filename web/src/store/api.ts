// The Redux Toolkit Query API: one "api" slice in the store, with endpoints grouped by area in
// src/store/endpoints/*.ts (catalogue, quality, governance, access, assistant, auth, ...).
//
// Two ways to use it:
//   * in a component, the generated hooks (cached, re-rendered automatically):
//       const { data, isLoading, error } = useGetExploreQuery()
//   * anywhere else, the plain functions in src/api (getExplore(), saveDataset(...)) - they
//     dispatch the same endpoints through call() below, so existing pages work unchanged.
import { createApi } from '@reduxjs/toolkit/query/react'
import type { EnhancedStore } from '@reduxjs/toolkit'
import { hardenedBaseQuery } from './baseQuery'

import { getToken } from '../config/services'
import type { HttpError, Req } from '../types/api'

export const api = createApi({
  reducerPath: 'api',
  baseQuery: hardenedBaseQuery,
  keepUnusedDataFor: 30,
  endpoints: (b) => ({
    // Generic request, for the few calls that are built at run time (OpenMetadata pass-through,
    // sign-in helpers). Same rules as every named endpoint.
    request: b.mutation<unknown, Req>({ query: (req) => req }),
  }),
})

let storeRef: EnhancedStore | null = null
export const bindStore = (store: EnhancedStore): void => { storeRef = store }

// Any endpoint of the api slice (query or mutation); typed loosely on purpose, call() handles both.
// eslint-disable-next-line @typescript-eslint/no-explicit-any
type AnyEndpoint = { initiate: (arg: any, opts?: any) => any; useQuery?: unknown }

// Run an endpoint outside React and get its data back like the old fetch helpers did:
// a fresh answer (no stale cache), a mutable copy, and an Error with .status on failure.
// Answers to read-only queries are kept for a few minutes, so going back to a tab (sample rows,
// metadata, map) or to a dataset shows it at once instead of asking the server again. Two calls
// at the same time share one request. The visitor's sign-in is part of the key; their own
// access list and account are always asked fresh.
const QUERY_TTL_MS = 5 * 60 * 1000
const NEVER_KEEP = new Set(['getMyAccess', 'getMe', 'checkResetLink'])
const kept = new Map<string, { at: number; p: Promise<unknown> }>()
export const forgetKeptAnswers = (): void => kept.clear()

export async function call<T = any>(endpoint: AnyEndpoint, arg?: unknown): Promise<T> {
  if (!storeRef) throw new Error('The Redux store is not ready yet.')
  const isQuery = typeof endpoint.useQuery === 'function'
  const name = (endpoint as any).name as string | undefined
  if (isQuery && name && !NEVER_KEEP.has(name)) {
    const token = getToken() || ''
    const key = `${name}|${token}|${JSON.stringify(arg ?? null)}`
    const hit = kept.get(key)
    if (hit && Date.now() - hit.at < QUERY_TTL_MS) {
      const data = await hit.p
      return (data === undefined || data === null ? data : structuredClone(data)) as T
    }
    const p = fetchOnce<T>(endpoint, arg, true)
    kept.set(key, { at: Date.now(), p })
    if (kept.size > 200) kept.delete(kept.keys().next().value as string)
    p.catch(() => kept.delete(key))
    const data = await p
    return (data === undefined || data === null ? data : structuredClone(data)) as T
  }
  return fetchOnce<T>(endpoint, arg, isQuery)
}

async function fetchOnce<T>(endpoint: AnyEndpoint, arg: unknown, isQuery: boolean): Promise<T> {
  if (!storeRef) throw new Error('The Redux store is not ready yet.')
  const action = isQuery
    ? endpoint.initiate(arg, { subscribe: false, forceRefetch: true })
    : endpoint.initiate(arg, { track: false })
  try {
    const data = await (storeRef.dispatch(action) as any).unwrap()
    return data === undefined || data === null ? data : structuredClone(data)
  } catch (e) {
    const err: HttpError = new Error(e?.message || e?.error || 'Request failed')
    err.status = e?.status
    throw err
  }
}

// A request descriptor (see requests.ts) sent through the generic endpoint.
export const request = <T = any>(req: Req): Promise<T> => call<T>(api.endpoints.request, req)
