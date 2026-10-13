// Shared types for the store and the API helpers.

/** One request, as built in requests.ts and sent by hardenedBaseQuery (baseQuery.ts). */
export interface Req {
  url: string
  method?: string
  headers?: Record<string, string>
  /** already JSON-encoded */
  body?: string
  credentials?: RequestCredentials
  /** milliseconds; 30 s unless set */
  timeout?: number
  label?: string
  /** "<errorText> <status>" when the server gives no message */
  errorText?: string
  /** "Request failed ({status})" style message when the server gives no message */
  fallback?: string
  /** shown when the server cannot be reached at all */
  networkError?: string
  detailKeys?: string[]
  ignoreDetail?: boolean
  strictJson?: boolean
}

/** What a failed request gives back inside Redux. */
export interface ApiError {
  status: number | 'BLOCKED' | 'FETCH_ERROR' | 'PARSING_ERROR'
  message: string
}

/** What the plain API functions throw: an Error with the HTTP status when there is one. */
export interface HttpError extends Error {
  status?: ApiError['status']
}

/** Arguments of an endpoint: the plain API functions pass theirs through as one array. */
export type Args = any[]

/** A signed-in visitor (GET /auth/me). */
export interface User {
  email: string
  name?: string
  firstName?: string
  lastName?: string
  organisation?: string
  phone?: string
  [key: string]: unknown
}

/** A published dataset as listed by GET /datasets (more fields come per dataset). */
export interface Dataset {
  fqn: string
  name?: string
  theme?: string
  [key: string]: any
}
