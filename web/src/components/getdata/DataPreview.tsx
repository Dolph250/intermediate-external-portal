import { useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import Icon from '../Icon'
import { useAuth } from '../../context/AuthContext'
import { datasetKind } from './zipDownload'
import { getDataRows, getMapLayer, getMyAccess, getSample } from '../../services/api'
import { SkelTable } from '../Skeleton'
import { accessFor } from '../../services/myAccess'
import Button, { buttonClass } from '../ui/Button'

// Preview sub-tab: the first rows of the dataset in the formats it is delivered in (a table,
// CSV, JSON, and GeoJSON for spatial layers), so people can judge it before downloading.
//
// Rows: a big dataset (more than 30 rows) shows its first 10 rows, a smaller one its first 5
// (or all of them when it has fewer). Every column is shown; the table scrolls sideways.
//
// Where the rows come from, in order:
//   1. GET /datasets/{fqn}/sample on the public API, when it returns rows and a row count
//      (the updated public_api.py reads them from the dataset itself)
//   2. the data-access API with the visitor's approved token, GET /data/{fqn}?token=,
//      which every server version has and which gives the real row count
//   3. the catalogue's stored sample (older public_api.py), row count unknown
const SAMPLE_FEATURES = 10
const BIG_ROWS = 30
const ROWS_BIG = 10
const ROWS_SMALL = 5
const GEOM_TYPES = /geometry|geography|point|linestring|polygon/i
const GEOM_NAMES = ['geom', 'geometry', 'the_geom', 'shape', 'wkb_geometry', 'geog']
const isGeomName = (c) => GEOM_NAMES.includes(String(c).toLowerCase())

const toCsv = (columns, rows) => {
  const cell = (v) => {
    if (v === null || v === undefined) return ''
    const s = typeof v === 'object' ? JSON.stringify(v) : String(v)
    return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s
  }
  return [columns.map(cell).join(','), ...rows.map((r) => r.map(cell).join(','))].join('\n')
}

const show = (v) => {
  if (v === null || v === undefined) return ''
  const s = typeof v === 'object' ? JSON.stringify(v) : String(v)
  return s.length > 60 ? `${s.slice(0, 60)}…` : s
}

// rows from the data-access API ([{col: value}]) -> { columns, rows }
function fromRecords(records, catalogue) {
  const seen = []
  for (const r of records.slice(0, 50)) for (const k of Object.keys(r)) if (!seen.includes(k) && !isGeomName(k)) seen.push(k)
  const columns = [...catalogue.filter((c) => seen.includes(c)), ...seen.filter((c) => !catalogue.includes(c))]
  return { columns, rows: records.map((r) => columns.map((c) => r[c])) }
}

async function loadPreview(d, user, catalogue) {
  const sample = await getSample(d.fqn).catch(() => null)
  if (sample?.rows?.length && sample.totalRows != null) return { ...sample, source: sample.source || 'dataset' }
  if (datasetKind(d) === 'raster') return { ...(sample || {}), columns: sample?.columns || [], rows: sample?.rows || [],
                                            totalRows: null, source: sample?.rows?.length ? 'catalogue sample' : null }

  // the visitor's approved token for this dataset, if any
  let token = null
  if (user) {
    try {
      const mine = await getMyAccess()
      token = accessFor(mine.requests, d.fqn)?.token || null
    } catch { /* not fatal */ }
  }
  if (token) {
    try {
      const res = await getDataRows(d.fqn, token, ROWS_BIG)
      const { columns, rows } = fromRecords(res.data || [], catalogue)
      if (rows.length || res.pagination?.total === 0) {
        return { columns, rows, totalRows: res.pagination?.total ?? rows.length, source: 'dataset' }
      }
    } catch { /* fall back to the stored sample */ }
  }
  if (sample?.rows?.length) return { ...sample, totalRows: sample.totalRows ?? null, source: 'catalogue sample' }
  return { columns: sample?.columns?.length ? sample.columns : catalogue, rows: [], totalRows: null, source: null, hasToken: !!token }
}

export default function DataPreview({ d }: { d?: any; children?: any }) {
  const { user, ready } = useAuth()
  const [s, setS] = useState(null)
  const [geo, setGeo] = useState(null) // null = loading, false = not spatial / not available
  const [fmt, setFmt] = useState('table')
  const [copied, setCopied] = useState(false)

  // the catalogue's attribute columns (no geometry), in catalogue order
  const catalogue = useMemo(() => (d.columnList || [])
    .filter((c) => !GEOM_TYPES.test(c.type || '') && !isGeomName(c.name)).map((c) => c.name), [d.columnList])

  useEffect(() => {
    if (!ready) return undefined
    let live = true
    setS(null); setGeo(null)
    loadPreview(d, user, catalogue).then((r) => live && setS(r))
    if (datasetKind(d) === 'raster') { setGeo(false); return () => { live = false } }  // an image: no features
    getMapLayer(d.fqn, SAMPLE_FEATURES).then((g) => live && setGeo(g.features?.length ? g : false)).catch(() => live && setGeo(false))
    return () => { live = false }
  }, [d.fqn, ready, user?.email])

  const formats = useMemo(() => {
    const f = [['table', 'Table'], ['csv', 'CSV'], ['json', 'JSON']]
    if (geo) f.push(['geojson', 'GeoJSON'])
    return f
  }, [geo])

  if (!s) return <SkelTable rows={6} cols={5} label="Loading the first rows…" />

  const cols = (s.columns || []).filter((c) => !isGeomName(c))
  const keep = cols.map((c) => (s.columns || []).indexOf(c))
  const totalRows = s.totalRows ?? null
  const want = s.rowsWanted ?? ((totalRows ?? (s.rows || []).length) > BIG_ROWS ? ROWS_BIG : ROWS_SMALL)
  const view = { columns: cols, rows: (s.rows || []).slice(0, want).map((r) => keep.map((i) => r[i])) }
  const notInPreview = s.hiddenColumns || catalogue.filter((c) => !cols.includes(c))
  const title = d.title || d.name
  const toDownload = { search: '?tab=data&view=download' }

  if (!view.rows.length) {
    return (
      <div className="preview-panel">
        <div className="preview-head">
          <div>
            <h3>Data preview</h3>
            <p className="muted small">No rows can be shown for {title} yet.</p>
          </div>
        </div>
        {(cols.length || catalogue.length) > 0 && (
          <div className="table-wrap"><table className="table compact preview-table">
            <thead><tr><th className="row-no">#</th>{(cols.length ? cols : catalogue).map((c) => <th key={c}>{c}</th>)}</tr></thead>
          </table></div>
        )}
        <div className="preview-empty">
          <Icon name="lock" size={20} />
          <p>
            {!user
              ? <>The catalogue has no sample rows for this dataset yet. <Link to={`/signin?next=${encodeURIComponent(`/datasets/${d.fqn}?tab=data&view=preview`)}`}>Sign in</Link> and get access to preview its first rows here.</>
              : s.hasToken
                ? 'The data server could not return rows for this dataset right now. Try again later.'
                : <>The catalogue has no sample rows for this dataset yet. <Link to={toDownload}>Request access</Link> to preview its first rows here.</>}
          </p>
        </div>
      </div>
    )
  }

  const asText = () => {
    if (fmt === 'csv') return toCsv(view.columns, view.rows)
    if (fmt === 'json') {
      const data = view.rows.map((r) => Object.fromEntries(view.columns.map((c, i) => [c, r[i] ?? null])))
      return JSON.stringify({ data, pagination: { page: 1, limit: view.rows.length, total: totalRows } }, null, 2)
    }
    if (fmt === 'geojson') return JSON.stringify({ type: 'FeatureCollection', features: geo.features }, null, 2)
    return ''
  }
  const copy = () => { navigator.clipboard?.writeText(asText()); setCopied(true); setTimeout(() => setCopied(false), 1500) }
  const all = totalRows != null && totalRows <= view.rows.length

  return (
    <div className="preview-panel">
      <div className="preview-head">
        <div>
          <h3>Data preview</h3>
          <p className="muted small">
            {fmt === 'geojson'
              ? `Showing the first ${geo.features.length} features of ${title}, with geometry`
              : all
                ? `Showing all ${view.rows.length} rows of ${title}`
                : `Showing the first ${view.rows.length}${totalRows != null ? ` of ${Number(totalRows).toLocaleString()}` : ''} rows of ${title}`}
            {fmt !== 'geojson' && ` · all ${view.columns.length} columns`}
          </p>
        </div>
        <div className="seg" role="group" aria-label="Preview format">
          {formats.map(([k, label]) => (
            <button key={k} className={fmt === k ? 'on' : ''} aria-pressed={fmt === k} onClick={() => setFmt(k)}>{label}</button>
          ))}
        </div>
      </div>

      {fmt === 'table' ? (
        <div className="table-wrap"><table className="table compact preview-table">
          <thead><tr><th className="row-no">#</th>{view.columns.map((c) => <th key={c}>{c}</th>)}</tr></thead>
          <tbody>{view.rows.map((r, i) => (
            <tr key={i}><td className="row-no">{i + 1}</td>{r.map((v, j) => <td key={j} title={v == null ? '' : String(v)}>{show(v)}</td>)}</tr>
          ))}</tbody>
        </table></div>
      ) : (
        <div className="codebox preview-code">
          <pre>{asText()}</pre>
          <Button size="sm" onClick={copy}><Icon name={copied ? 'check' : 'copy'} size={15} /> {copied ? 'Copied' : 'Copy'}</Button>
        </div>
      )}

      {fmt !== 'geojson' && notInPreview.length > 0 && (
        <p className="muted small">Also in the dataset, not in this preview: {notInPreview.join(', ')}. They are in the download.</p>
      )}
      {geo === false && <p className="muted small">This dataset has no geometry, so it is delivered as a table (CSV or JSON).</p>}

      <div className="preview-foot">
        <Link className={buttonClass({ variant: 'primary' })} to={toDownload}><Icon name="download" size={17} /> Download full dataset</Link>
      </div>
    </div>
  )
}
