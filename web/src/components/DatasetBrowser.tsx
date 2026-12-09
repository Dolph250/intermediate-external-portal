import { useEffect, useMemo, useRef, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import DatasetCard from './DatasetCard'
import DatasetRow from './DatasetRow'
import MapModal from './MapModalLazy'
import Icon from './Icon'
import { useCatalogue } from '../context/CatalogueContext'
import { THEMES } from '../constants/themes'
import { themeKey, themeOf } from '../utils/themes'
import { Skel, SkelCards } from './Skeleton'
import Button from './ui/Button'

const VIEW_KEY = 'gdp.view'
const savedView = () => { try { return localStorage.getItem(VIEW_KEY) === 'list' ? 'list' : 'grid' } catch { return 'grid' } }

const SORTS = { newest: 'Newest first', popular: 'Most viewed', downloads: 'Most downloaded', name: 'Name A–Z' }

// Filters on the left, dataset cards on the right. Used on the home page (after the
// slider) and on /datasets. Filters live in the address (?theme=…&sort=…) so links can be shared.
// pageSize: how many cards show at first and per "Load more" (0 = show all).
export default function DatasetBrowser({ pageSize = 0, title = 'Explore datasets' }: { pageSize?: any; title?: string; children?: any }) {
  const { datasets, loading, error, themeCounts } = useCatalogue()
  const [params, setParams] = useSearchParams()
  const [mapOf, setMapOf] = useState(null)
  const [limit, setLimit] = useState(pageSize || Infinity)
  const [loadingMore, setLoadingMore] = useState(false)
  const timer = useRef(null)
  const searchRef = useRef<HTMLInputElement>(null)
  const viewRef = useRef<HTMLDivElement>(null)
  const q = params.get('q') || ''
  const rawTheme = params.get('theme') || ''
  const theme = rawTheme ? themeKey(rawTheme) : ''
  const sort = params.get('sort') || 'newest'
  const source = params.get('source') || ''
  // grid (default) or list; ?view=list in a shared link wins, otherwise the visitor's last choice
  const view = params.get('view') === 'list' || (!params.get('view') && savedView() === 'list') ? 'list' : 'grid'
  const setView = (v) => {
    try { localStorage.setItem(VIEW_KEY, v) } catch { /* private window */ }
    set('view', v === 'list' ? 'list' : '')
  }

  const set = (k, v) => { const p = new URLSearchParams(params); v ? p.set(k, v) : p.delete(k); setParams(p, { replace: true, preventScrollReset: true }) }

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
  // ?focus=search / ?focus=view (the tiles on the home page): put the visitor on that control
  useEffect(() => {
    const f = params.get('focus')
    if (f !== 'search' && f !== 'view') return
    const t = setTimeout(() => {
      const el = f === 'search' ? searchRef.current : viewRef.current
      el?.scrollIntoView({ behavior: 'smooth', block: 'center' })
      if (f === 'search') searchRef.current?.focus({ preventScroll: true })
      else { viewRef.current?.classList.add('pulse'); setTimeout(() => viewRef.current?.classList.remove('pulse'), 2600) }
      set('focus', '')
    }, 250)
    return () => clearTimeout(t)
  }, [params.get('focus')]) // eslint-disable-line react-hooks/exhaustive-deps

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
            <input ref={searchRef} type="search" value={q} onChange={(e) => set('q', e.target.value)} placeholder="Filter by keyword" />
          </label>
        </div>
        <div className="filter-box">
          <h3>Sectors</h3>
          <button className={!theme ? 'active' : ''} onClick={() => set('theme', '')} style={{ ['--tc' as any]: '#0079A8' }}>
            <span className="theme-ic"><Icon name="layers" size={15} /></span>All sectors <em>{datasets.length}</em></button>
          {/* Only themes with at least one published dataset (and the one picked, if any) */}
          {[...Object.keys(THEMES), ...Object.keys(themeCounts).filter(k => !THEMES[k]).sort()]
            .filter(k => themeCounts[k] || theme === k).map(k => {
            const t = themeOf(k), n = themeCounts[k] || 0
            return (
              <button key={k} className={theme === k ? 'active' : ''} onClick={() => set('theme', k)} style={{ ['--tc' as any]: t.color }}>
                <span className="theme-ic"><Icon name={t.icon || 'layers'} size={15} /></span>{t.label}<em>{n}</em></button>
            )
          })}
        </div>
      </aside>

      <section>
        {/* title bar: a blue pill in a white card, with the count on the left and the sort on the right */}
        <div className="pill-card">
          <div className="pill-head results-bar">
            <span className="pill-count">{loading ? <Skel w={70} h={14} style={{ display: 'inline-block', verticalAlign: 'middle' }} /> : <><b>{shown.length}</b> dataset{shown.length === 1 ? '' : 's'}</>}
              {theme && <> in <b>{themeOf(theme).label}</b></>}{q && <> matching “{q}”</>}</span>
            <h2 className="pill-title"><Icon name="layers" size={19} /> {title}</h2>
            <div className="pill-right">
            <span className="view-caption" id="view-caption">View</span>
            <div className="view-toggle" ref={viewRef} role="group" aria-labelledby="view-caption">
              <button type="button" className={view === 'grid' ? 'on' : ''} aria-pressed={view === 'grid'}
                      title="Grid view" onClick={() => setView('grid')}><Icon name="grid" size={16} /></button>
              <button type="button" className={view === 'list' ? 'on' : ''} aria-pressed={view === 'list'}
                      title="List view" onClick={() => setView('list')}><Icon name="list" size={16} /></button>
            </div>
            <label className="pill-sort"><span>Sort</span>
              <select value={sort} onChange={(e) => set('sort', e.target.value)} aria-label="Sort datasets">
                {Object.entries(SORTS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
              </select>
            </label>
            </div>
          </div>
        </div>
        {error && <p className="alert error">{error}</p>}
        {loading ? <SkelCards n={pageSize || 9} /> : shown.length === 0
          ? <p className="empty">No dataset matches. Try another keyword or sector.</p>
          : (
            <>
              {view === 'list' ? (
                <div className="row-list">
                  {visible.map((d, i) => (
                    <DatasetRow key={d.fqn} d={d} onMap={setMapOf} index={pageSize && i >= limit - pageSize ? i - (limit - pageSize) : i} />
                  ))}
                </div>
              ) : (
                <div className="card-grid">
                  {visible.map((d, i) => (
                    <DatasetCard key={d.fqn} d={d} onMap={setMapOf}
                                 className={pageSize && i >= limit - pageSize ? 'card-in' : ''} />
                  ))}
                </div>
              )}
              {pageSize > 0 && remaining > 0 && (
                <div className="load-more">
                  <Button type="button" variant="outline" onClick={loadMore}
                          disabled={loadingMore} aria-busy={loadingMore}>
                    {loadingMore
                      ? <><span className="spin small" aria-hidden="true" /> Loading…</>
                      : <>Load more <span className="muted">({Math.min(pageSize, remaining)} of {remaining} more)</span></>}
                  </Button>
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
