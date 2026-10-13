// The Redux Toolkit Query API: one "api" slice in the store, with endpoints grouped by area in
// src/store/endpoints/*.js (catalogue, quality, governance, access, assistant, auth, ...).
//
// Two ways to use it:
//   * in a component, the generated hooks (cached, re-rendered automatically):
//       const { data, isLoading, error } = useGetExploreQuery()
//   * anywhere else, the plain functions in src/api (getExplore(), saveDataset(...)) - they
//     dispatch the same endpoints through call() below, so existing pages work unchanged.
import { createApi } from '@reduxjs/toolkit/query/react'
import { hardenedBaseQuery } from './baseQuery'

export const api = createApi({
  reducerPath: 'api',
  baseQuery: hardenedBaseQuery,
  keepUnusedDataFor: 30,
  endpoints: (b) => ({
    // Generic request, for the few calls that are built at run time (OpenMetadata pass-through,
    // sign-in helpers). Same rules as every named endpoint.
    request: b.mutation({ query: (req) => req }),
  }),
})

let storeRef = null
export const bindStore = (store) => { storeRef = store }

// Run an endpoint outside React and get its data back like the old fetch helpers did:
// a fresh answer (no stale cache), a mutable copy, and an Error with .status on failure.
export async function call(endpoint, arg) {
  if (!storeRef) throw new Error('The Redux store is not ready yet.')
  const isQuery = typeof endpoint.useQuery === 'function'
  const action = isQuery
    ? endpoint.initiate(arg, { subscribe: false, forceRefetch: true })
    : endpoint.initiate(arg, { track: false })
  try {
    const data = await storeRef.dispatch(action).unwrap()
    return data === undefined || data === null ? data : structuredClone(data)
  } catch (e) {
    const err = new Error(e?.message || e?.error || 'Request failed')
    err.status = e?.status
    throw err
  }
}

// A request descriptor (see requests.js) sent through the generic endpoint.
export const request = (req) => call(api.endpoints.request, req)
