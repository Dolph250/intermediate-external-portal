// Every feature of a dataset, page by page, like the internal portal's map: a small first page is
// drawn at once and the next pages are added while they arrive (the following page is already
// being fetched while one is drawn). Pages: GET /datasets/{fqn}/map/page (public_api.py), which
// sends only the columns the public may see. Servers without it: one answer from /map instead.
import { API, getToken } from '../config/services'
import { secureFetch } from '../store/baseQuery'

export interface MapPage { features: any[]; fields?: string[]; numberMatched?: number | null; next?: string | null }

const pageUrl = (fqn: string, after: string, limit: number) => {
  const s = getToken()
  return `${API}/datasets/${encodeURIComponent(fqn)}/map/page?limit=${limit}`
    + (after ? `&after=${encodeURIComponent(after)}` : '') + (s ? `&session=${encodeURIComponent(s)}` : '')
}

async function getPage(fqn: string, after: string, limit: number): Promise<MapPage> {
  const r = await secureFetch(pageUrl(fqn, after, limit), { timeout: 300000 })
  if (!r.ok) {
    let detail = `Map not available (${r.status})`
    try { const j = await r.json(); if (typeof j.detail === 'string') detail = j.detail } catch {}
    const e: any = new Error(detail); e.status = r.status
    throw e
  }
  return r.json()
}

// Pages already loaded in this visit: opening the same map again draws at once.
const loaded = new Map<string, { pages: MapPage[]; done: boolean }>()

// A browser holds about a million simple features; past that the map stops adding pages
// (the full dataset is the download).
export const MAX_FEATURES = 1_000_000

/** Calls onPage for every page until the last one (or until alive() turns false, or
 *  MAX_FEATURES are on the map). Resolves with the number of features loaded. */
export async function loadMapPages(fqn: string, onPage: (p: MapPage, soFar: number) => void,
                                   alive: () => boolean = () => true): Promise<number> {
  const key = `${fqn}|${getToken() || ''}`
  const known = loaded.get(key)
  if (known?.done) {
    let n = 0
    for (const p of known.pages) { if (!alive()) return n; n += p.features.length; onPage(p, n) }
    return n
  }
  const pages: MapPage[] = []
  let n = 0, keep = true
  let pending = getPage(fqn, '', 2000)
  while (true) {
    const page = await pending
    if (!alive()) return n
    const more = !!page.next && n + page.features.length < MAX_FEATURES
    if (more) pending = getPage(fqn, page.next as string, 10000)   // fetch ahead while this one draws
    n += page.features.length
    if (keep) pages.push(page)
    if (n > 300_000) { keep = false; pages.length = 0 }          // too big to keep a second copy
    onPage(page, n)
    if (!more) break
  }
  if (keep && !pages.at(-1)?.next) {
    if (loaded.size > 6) loaded.delete(loaded.keys().next().value as string)
    loaded.set(key, { pages, done: true })
  }
  return n
}
