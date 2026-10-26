import { useEffect, useMemo, useRef, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import DatasetCard from './DatasetCard'
import MapModal from './MapModalLazy'
import Icon from './Icon'
import { useCatalogue } from '../context/CatalogueContext'
import { THEMES, themeKey, themeOf } from '../data/themes'
import { Skel, SkelCards } from './Skeleton'

const SORTS = { newest: 'Newest first', popular: 'Most viewed', downloads: 'Most downloaded', name: 'Name A–Z' }

// Filters on the left, dataset cards on the right. Used on the home page (after the
// slider) and on /datasets. Filters live in the address (?theme=…&sort=…) so links can be shared.
// pageSize: how many cards show at first and per "Load more" (0 = show all).
export default function DatasetBrowser({ pageSize = 0 }: { pageSize?: any; children?: any }) {
  const { datasets, loading, error, themeCounts } = useCatalogue()
  const [params, setParams] = useSearchParams()
  const [mapOf, setMapOf] = useState(null)
  const [limit, setLimit] = useState(pageSize || Infinity)
  const [loadingMore, setLoadingMore] = useState(false)
  const timer = useRef(null)
  const q = params.get('q') || ''
  const rawTheme = params.get('theme') || ''
  const theme = rawTheme ? themeKey(rawTheme) : ''
  const sort = params.get('sort') || 'newest'
  const source = params.get('source') || ''

  const set = (k, v) => { const p = new URLSearchParams(params); v ? p.set(k, v) : p.delete(k); setParams(p, { replace: true, preventScrollReset: true }) }
  const sources = useMemo(() => [...new Set<string>(datasets.map((d) => d.source).filter(Boolean))], [datasets])

  const shown = useMemo(() => {
    const term = q.trim().toLowerCase()
    const out = datasets.filter((d) =>
      (!theme || d.theme === theme) && (!source || d.source === source) &&
      (!term || `${d.title} ${d.name} ${d.description} ${d.tags.join(' ')}`.toLowerCase().includes(term)))
    const by = {
      newest: (a, b) => (b.updatedAt || 0) - (a.updatedAt || 0),
      popular: (a, b) => b.views - a.views,
      downloads: (a, b) => b.downloads - a.downloads,
      name: (a, b) => a.title.localeCompare(b.title),
    }[sort] || (() => 0)
    return out.sort(by)
  }, [datasets, q, theme, source, sort])

  // a new filter or sort starts again from the first page
  useEffect(() => { setLimit(pageSize || Infinity) }, [q, theme, source, sort, pageSize])
  useEffect(() => () => clearTimeout(timer.current), [])

  const visible = shown.slice(0, limit)
  const remaining = shown.length - visible.length
  const loadMore = () => {
    if (loadingMore) return
    setLoadingMore(true)
    // brief loading state so new cards visibly arrive (and images start loading)
    timer.current = setTimeout(() => {
      setLimit((n) => n + pageSize)
      setLoadingMore(false)
    }, 450)
  }

  return (
    <div className="datasets-layout">
      <aside className="filters">
        <div className="filter-box">
          <label className="filter-search">
            <Icon name="search" size={16} />
            <input type="search" value={q} onChange={(e) => set('q', e.target.value)} placeholder="Filter by keyword" />
          </label>
        </div>
        <div className="filter-box">
          <h3>Theme</h3>
          <button className={!theme ? 'active' : ''} onClick={() => set('theme', '')}>All themes <em>{datasets.length}</em></button>
          {/* Every theme is listed, so the new ones show even before a dataset of theme is published;
              a theme with no published dataset is greyed out. Themes not in THEMES follow, by name. */}
          {[...Object.keys(THEMES).filter(k => k !== 'Other' || themeCounts[k]),
            ...Object.keys(themeCounts).filter(k => !THEMES[k]).sort()].map(k => {
            const t = themeOf(k), n = themeCounts[k] || 0
            return (
              <button key={k} className={(theme === k ? 'active' : '') + (n ? '' : ' empty')} disabled={!n && theme !== k}
                      title={n ? undefined : 'No published dataset in this theme yet'} onClick={() => set('theme', k)}>
                <i style={{ background: t.color }} />{t.label}<em>{n}</em></button>
            )
          })}
        </div>
        {sources.length > 1 && (
          <div className="filter-box">
            <h3>Source</h3>
            <button className={!source ? 'active' : ''} onClick={() => set('source', '')}>All sources</button>
            {sources.map((s) => <button key={s} className={source === s ? 'active' : ''} onClick={() => set('source', s)}>{s}</button>)}
          </div>
        )}
      </aside>

      <section>
        <div className="results-bar">
          <span>{loading ? <Skel w={90} h={14} style={{ display: 'inline-block', verticalAlign: 'middle' }} /> : <><b>{shown.length}</b> dataset{shown.length === 1 ? '' : 's'}</>}
            {theme && <> in <b>{themeOf(theme).label}</b></>}{q && <> matching “{q}”</>}</span>
          <label>Sort
            <select value={sort} onChange={(e) => set('sort', e.target.value)}>
              {Object.entries(SORTS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
            </select>
          </label>
        </div>
        {error && <p className="alert error">{error}</p>}
        {loading ? <SkelCards n={pageSize || 9} /> : shown.length === 0
          ? <p className="empty">No dataset matches. Try another keyword or theme.</p>
          : (
            <>
              <div className="card-grid">
                {visible.map((d, i) => (
                  <DatasetCard key={d.fqn} d={d} onMap={setMapOf}
                               className={pageSize && i >= limit - pageSize ? 'card-in' : ''} />
                ))}
              </div>
              {pageSize > 0 && remaining > 0 && (
                <div className="load-more">
                  <button type="button" className="btn btn-outline" onClick={loadMore}
                          disabled={loadingMore} aria-busy={loadingMore}>
                    {loadingMore
                      ? <><span className="spin small" aria-hidden="true" /> Loading…</>
                      : <>Load more <span className="muted">({Math.min(pageSize, remaining)} of {remaining} more)</span></>}
                  </button>
                  <p className="muted small">Showing {visible.length} of {shown.length}</p>
                </div>
              )}
            </>
          )}
      </section>
      <MapModal dataset={mapOf} onClose={() => setMapOf(null)} />
    </div>
  )
}
