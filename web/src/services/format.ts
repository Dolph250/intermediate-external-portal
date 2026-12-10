import { inRwanda } from '../utils/time'
export const fmtNumber = (n: unknown): string => (n == null ? '—' : Number(n).toLocaleString())
export const fmtDate = (ms?: number | string | null): string => (ms ? new Date(ms).toLocaleDateString(undefined, inRwanda({ year: 'numeric', month: 'short', day: 'numeric' })) : '—')
export const fmtDateTime = (ms?: number | string | null): string => (ms ? new Date(ms).toLocaleString(undefined, inRwanda()) : '—')
export const datasetPath = (fqn: string): string => `/datasets/${encodeURIComponent(fqn)}`

// Anonymous, per-browser id so a view is counted once per visitor per day.
export function visitorId(): string {
  try {
    let v = localStorage.getItem('rsa-portal-visitor')
    if (!v) { v = Math.random().toString(36).slice(2) + Date.now().toString(36); localStorage.setItem('rsa-portal-visitor', v) }
    return v
  } catch { return 'anonymous' }
}

// Copy to the clipboard; quietly does nothing where the browser refuses.
export const copyText = (text: string): void => { try { navigator.clipboard?.writeText(text)?.catch(() => {}) } catch {} }
