import { useEffect, useState } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import Icon from '../components/Icon'
import Loader from '../components/Loader'
import ShareButtons from '../components/ShareButtons'
import GetTheData from '../components/getdata/GetTheData'
import MapModal from '../components/MapModal'
import { useCatalogue } from '../context/CatalogueContext'
import { themeOf } from '../data/themes'
import { countView, getDataset } from '../services/api'
import { fmtDateTime, fmtNumber, visitorId } from '../services/format'

const TABS = [['overview', 'Overview'], ['metadata', 'Metadata'], ['data', 'Get the data']]
// older links (?tab=preview / ?tab=access, e.g. the card menu's "API access") land in Get the data
const OLD_TABS = { preview: 'preview', access: 'download' }

// One view per page visit (development mode mounts pages twice; ignore a repeat within 3 s).
const lastView = new Map()

export default function DatasetDetailPage() {
  const { fqn: raw } = useParams()
  const fqn = decodeURIComponent(raw)
  const navigate = useNavigate()
  const { update } = useCatalogue()
  const [d, setD] = useState(null)
  const [error, setError] = useState(null)
  // ?tab=overview|metadata|data (and ?view= for the Get the data sub-tabs) so links and
  // the return from Sign in land on the right place
  const [params, setParams] = useSearchParams()
  const tab = TABS.some(([k]) => k === params.get('tab')) ? params.get('tab')
    : OLD_TABS[params.get('tab')] ? 'data' : 'overview'
  const setTab = (k, view) => setParams(k === 'overview' ? {} : { tab: k, ...(view ? { view } : {}) }, { replace: true })
  const [showMap, setShowMap] = useState(false)

  useEffect(() => {                       // translate an old ?tab= link once
    const old = OLD_TABS[params.get('tab')]
    if (old) setTab('data', old)
  }, [params])

  useEffect(() => {
    setD(null); setError(null); window.scrollTo(0, 0)
    getDataset(fqn).then((x) => {
      setD(x)
      if (Date.now() - (lastView.get(fqn) || 0) < 3000) return
      lastView.set(fqn, Date.now())
      countView(fqn, visitorId()).then((r) => { setD((cur) => cur && { ...cur, views: r.views }); update(fqn, { views: r.views }) }).catch(() => {})
    }).catch((e) => setError(e.message))
  }, [fqn])

  if (error) return <div className="container page"><p className="alert error">{error}</p><Link to="/datasets">Back to datasets</Link></div>
  if (!d) return <div className="container page"><Loader text="Loading dataset…" /></div>
  const th = themeOf(d.theme)

  return (
    <div className="container page">
      <button className="back" onClick={() => navigate(-1)}><Icon name="back" size={18} /> Back</button>

      <article className="detail-card">
        <div className="detail-head">
          <span className="detail-icon" style={{ background: `${th.color}22`, color: th.color }}><Icon name={th.icon} size={32} /></span>
          <div>
            <h1>{d.title}</h1>
            <div className="badges">
              <span className={`badge ${d.restricted ? 'b-red' : 'b-green'}`}>{d.restricted ? 'RESTRICTED' : 'PUBLIC'}</span>
              <span className="badge" style={{ color: th.color, borderColor: th.color }}>{th.label}</span>
              {d.source && <span className="badge b-grey"><Icon name="layers" size={13} /> {d.source}</span>}
              {d.tier && <span className="badge b-grey">{d.tier}</span>}
            </div>
          </div>
        </div>

        <p className="detail-desc">{d.description || 'No description yet.'}</p>
        {d.tags.length > 0 && <div className="tag-row">{d.tags.map((t) => <span key={t} className="tag">{t.split('.').pop()}</span>)}</div>}

        <div className="detail-stats">
          <span><Icon name="columns" size={17} /> Columns: <b>{d.columns}</b></span>
          <span><Icon name="download" size={17} /> Downloads: <b>{fmtNumber(d.downloads)}</b></span>
          <span><Icon name="eye" size={17} /> Views: <b>{fmtNumber(d.views)}</b></span>
          <span><Icon name="share" size={17} /> Shares: <b>{fmtNumber(d.shares)}</b></span>
          <span><Icon name="calendar" size={17} /> Last updated: <b>{fmtDateTime(d.updatedAt)}</b></span>
        </div>
        <div className="detail-actions">
          {d.hasMap && <button className="btn btn-outline" onClick={() => setShowMap(true)}><Icon name="pin" size={16} /> View map</button>}
          <button className="btn btn-primary" onClick={() => { setTab('data', 'download'); document.querySelector('.detail-tabs')?.scrollIntoView({ behavior: 'smooth' }) }}>
            <Icon name="download" size={16} /> API access</button>
        </div>
        <ShareButtons fqn={d.fqn} title={d.title} onShared={(shares) => { setD((cur) => ({ ...cur, shares })); update(fqn, { shares }) }} />
      </article>

      <div className="detail-tabs">
        <div className="tabs">
          {TABS.map(([k, label]) => (
            <button key={k} className={tab === k ? 'active' : ''} onClick={() => setTab(k)}>{label}</button>
          ))}
        </div>
        <div className="tab-panel">
          {tab === 'overview' && <Overview d={d} />}
          {tab === 'metadata' && <Metadata d={d} />}
          {tab === 'data' && <GetTheData d={d} />}
        </div>
      </div>
      {showMap && <MapModal dataset={d} onClose={() => setShowMap(false)} />}
    </div>
  )
}

function Overview({ d }) {
  return (
    <div className="guidelines">
      <h3><Icon name="check" size={20} /> Usage guidelines</h3>
      <p className="muted">Please follow these guidelines when accessing and using this dataset:</p>
      <ul>
        <li>Cite the source: “Rwanda Space Agency, {d.title}, {new Date().getFullYear()}”.</li>
        <li>Do not redistribute the data without permission.</li>
        <li>Respect the stated purpose of your access request.</li>
        <li>Report errors or gaps to <a href="mailto:info@space.gov.rw">info@space.gov.rw</a>.</li>
      </ul>
      <dl className="facts">
        <div><dt>Owner</dt><dd>{d.owners.join(', ') || '—'}</dd></div>
        <div><dt>Provider</dt><dd>{d.provider || d.owners[0] || '—'}</dd></div>
        <div><dt>Source system</dt><dd>{d.source || '—'}</dd></div>
        <div><dt>Columns</dt><dd>{d.columns}</dd></div>
        <div><dt>Access</dt><dd>{d.restricted ? 'Named approval required' : 'Free, after a short request'}</dd></div>
        <div><dt>Identifier</dt><dd><code>{d.fqn}</code></dd></div>
      </dl>
    </div>
  )
}

function Metadata({ d }) {
  return (
    <div className="table-wrap">
      <table className="table">
        <thead><tr><th>#</th><th>Column</th><th>Type</th><th>Description</th></tr></thead>
        <tbody>{d.columnList.map((c, i) => (
          <tr key={c.name}><td className="muted">{i + 1}</td><td><code>{c.name}</code></td><td>{c.type}</td><td>{c.description || <span className="muted">—</span>}</td></tr>
        ))}</tbody>
      </table>
    </div>
  )
}
