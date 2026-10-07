import { useMemo, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import DatasetCard from './DatasetCard'
import MapModal from './MapModal'
import Loader from './Loader'
import Icon from './Icon'
import { useCatalogue } from '../context/CatalogueContext'
import { THEMES, themeOf } from '../data/themes'

const SORTS = { newest: 'Newest first', popular: 'Most viewed', downloads: 'Most downloaded', name: 'Name A–Z' }

// Filters on the left, dataset cards on the right. Used on the home page (after the
// slider) and on /datasets. Filters live in the address (?theme=…&sort=…) so links can be shared.
export default function DatasetBrowser() {
  const { datasets, loading, error, themeCounts } = useCatalogue()
  const [params, setParams] = useSearchParams()
  const [mapOf, setMapOf] = useState(null)
  const q = params.get('q') || ''
  const theme = params.get('theme') || ''
  const sort = params.get('sort') || 'newest'
  const source = params.get('source') || ''

  const set = (k, v) => { const p = new URLSearchParams(params); v ? p.set(k, v) : p.delete(k); setParams(p, { replace: true, preventScrollReset: true }) }
  const sources = useMemo(() => [...new Set(datasets.map((d) => d.source).filter(Boolean))], [datasets])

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
          {Object.entries(THEMES).filter(([k]) => themeCounts[k]).map(([k, t]) => (
            <button key={k} className={theme === k ? 'active' : ''} onClick={() => set('theme', k)}>
              <i style={{ background: t.color }} />{t.label}<em>{themeCounts[k]}</em></button>
          ))}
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
          <span><b>{shown.length}</b> dataset{shown.length === 1 ? '' : 's'}
            {theme && <> in <b>{themeOf(theme).label}</b></>}{q && <> matching “{q}”</>}</span>
          <label>Sort
            <select value={sort} onChange={(e) => set('sort', e.target.value)}>
              {Object.entries(SORTS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
            </select>
          </label>
        </div>
        {error && <p className="alert error">{error}</p>}
        {loading ? <Loader /> : shown.length === 0
          ? <p className="empty">No dataset matches. Try another keyword or theme.</p>
          : <div className="card-grid">{shown.map((d) => <DatasetCard key={d.fqn} d={d} onMap={setMapOf} />)}</div>}
      </section>
      <MapModal dataset={mapOf} onClose={() => setMapOf(null)} />
    </div>
  )
}
