import { useEffect, useState } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import Icon from '../components/Icon'
import Loader from '../components/Loader'
import ShareButtons from '../components/ShareButtons'
import CodeSnippets from '../components/CodeSnippets'
import MapModal from '../components/MapModal'
import { useAuth } from '../context/AuthContext'
import { useCatalogue } from '../context/CatalogueContext'
import { themeOf } from '../data/themes'
import { countView, getDataset, getMyAccess, getSample, requestAccess } from '../services/api'
import { fmtDateTime, fmtNumber, visitorId } from '../services/format'

const PURPOSES = [
  ['ACADEMIA', 'Academic research or teaching'], ['GOVERNMENT_USE', 'Government planning'],
  ['RESEARCH_AND_DEVELOPMENT', 'Research and development'], ['BUSINESS', 'Business or product'],
  ['JOURNALISM', 'Journalism'], ['OTHER', 'Other (NGO, personal…)'],
]

// One view per page visit (development mode mounts pages twice; ignore a repeat within 3 s).
const lastView = new Map()

export default function DatasetDetailPage() {
  const { fqn: raw } = useParams()
  const fqn = decodeURIComponent(raw)
  const navigate = useNavigate()
  const { update } = useCatalogue()
  const [d, setD] = useState(null)
  const [error, setError] = useState(null)
  const [params] = useSearchParams()
  const TABS = ['overview', 'metadata', 'preview', 'access']
  const [tab, setTab] = useState(TABS.includes(params.get('tab')) ? params.get('tab') : 'overview')
  const [showMap, setShowMap] = useState(false)

  useEffect(() => {
    setD(null); setError(null); setTab(TABS.includes(params.get('tab')) ? params.get('tab') : 'overview'); window.scrollTo(0, 0)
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
          <button className="btn btn-primary" onClick={() => { setTab('access'); document.querySelector('.detail-tabs')?.scrollIntoView({ behavior: 'smooth' }) }}>
            <Icon name="download" size={16} /> API access</button>
        </div>
        <ShareButtons fqn={d.fqn} title={d.title} onShared={(shares) => { setD((cur) => ({ ...cur, shares })); update(fqn, { shares }) }} />
      </article>

      <div className="detail-tabs">
        <div className="tabs">
          {[['overview', 'Overview'], ['metadata', 'Metadata'], ['preview', 'Preview'], ['access', 'Get the data']].map(([k, label]) => (
            <button key={k} className={tab === k ? 'active' : ''} onClick={() => setTab(k)}>{label}</button>
          ))}
        </div>
        <div className="tab-panel">
          {tab === 'overview' && <Overview d={d} />}
          {tab === 'metadata' && <Metadata d={d} />}
          {tab === 'preview' && <Preview d={d} />}
          {tab === 'access' && <Access d={d} />}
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

function Preview({ d }) {
  const [s, setS] = useState(null)
  const [err, setErr] = useState(null)
  useEffect(() => { getSample(d.fqn).then(setS).catch((e) => setErr(e.message)) }, [d.fqn])
  if (err) return <p className="alert">{err}</p>
  if (!s) return <Loader text="Loading sample rows…" />
  if (!s.rows.length) return <p className="muted">No sample rows are published for this dataset yet.</p>
  return (
    <>
      <p className="muted small">The first {s.rows.length} rows, so you can judge the dataset before requesting it.</p>
      <div className="table-wrap"><table className="table compact">
        <thead><tr>{s.columns.map((c) => <th key={c}>{c}</th>)}</tr></thead>
        <tbody>{s.rows.map((r, i) => <tr key={i}>{r.map((v, j) => <td key={j}>{typeof v === 'string' && v.length > 60 ? `${v.slice(0, 60)}…` : String(v ?? '')}</td>)}</tr>)}</tbody>
      </table></div>
    </>
  )
}

function Access({ d }) {
  const { user } = useAuth()
  const [mine, setMine] = useState(null)
  const [form, setForm] = useState({ usageType: 'NON_COMMERCIAL', purposes: [], note: '' })
  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState(null)
  const [err, setErr] = useState(null)

  const load = () => getMyAccess().then((r) => setMine(r.requests.find((x) => x.dataset === d.fqn) || false)).catch(() => setMine(false))
  useEffect(() => { if (user) load() }, [user, d.fqn])

  if (!user) {
    return (
      <div className="access-cta">
        <Icon name="lock" size={28} />
        <h3>Sign in to request this dataset</h3>
        <p className="muted">A free account lets you request access; you'll get an email and a personal token once it is approved.</p>
        <div className="row-gap">
          <Link className="btn btn-primary" to={`/signin?next=${encodeURIComponent(window.location.pathname.replace(import.meta.env.BASE_URL.replace(/\/$/, ''), ''))}`}>Sign in</Link>
          <Link className="btn btn-outline" to="/signup">Create an account</Link>
        </div>
      </div>
    )
  }
  if (mine === null) return <Loader />
  if (mine && mine.token) {
    return (
      <>
        <p className="alert success">Your access is approved. Your token is valid until {mine.expires ? new Date(mine.expires * 1000).toLocaleDateString() : 'further notice'}.</p>
        <CodeSnippets fqn={d.fqn} token={mine.token} />
        <p className="muted small">All your tokens are in <Link to="/profile?tab=access">My data access</Link>.</p>
      </>
    )
  }
  if (mine && mine.status === 'pending') {
    return <p className="alert">Your request is waiting for review by an RSA data steward. You'll receive an email as soon as it is approved.</p>
  }

  const toggle = (p) => setForm((f) => ({ ...f, purposes: f.purposes.includes(p) ? f.purposes.filter((x) => x !== p) : [...f.purposes, p] }))
  const submit = async (e) => {
    e.preventDefault(); setErr(null)
    if (!form.purposes.length) return setErr('Choose at least one purpose.')
    setBusy(true)
    try {
      const r = await requestAccess({ fqn: d.fqn, ...form })
      setMsg(r.status === 'approved' ? 'Access granted. Your token is below and was emailed to you.'
                                     : 'Request sent. This dataset is restricted, so an RSA data steward reviews it; you will get an email.')
      load()
    }
    catch (e2) { setErr(e2.message) } finally { setBusy(false) }
  }

  return (
    <form className="form request-form" onSubmit={submit}>
      {mine && mine.status && <p className="alert">Your previous request is {mine.status}. You can ask again below.</p>}
      <p className="muted">Requesting as <b>{user.name}</b> ({user.email} · {user.phone}).</p>
      <fieldset>
        <legend>How will you use it?</legend>
        <label className="radio"><input type="radio" checked={form.usageType === 'NON_COMMERCIAL'} onChange={() => setForm({ ...form, usageType: 'NON_COMMERCIAL' })} /> Non-commercial</label>
        <label className="radio"><input type="radio" checked={form.usageType === 'COMMERCIAL'} onChange={() => setForm({ ...form, usageType: 'COMMERCIAL' })} /> Commercial</label>
      </fieldset>
      <fieldset>
        <legend>Purpose</legend>
        <div className="checks">{PURPOSES.map(([k, label]) => (
          <label key={k} className={`check ${form.purposes.includes(k) ? 'on' : ''}`}>
            <input type="checkbox" checked={form.purposes.includes(k)} onChange={() => toggle(k)} /> {label}</label>
        ))}</div>
      </fieldset>
      <label>Tell us more (optional)
        <textarea rows={3} value={form.note} onChange={(e) => setForm({ ...form, note: e.target.value })}
                  placeholder="Project, organisation, expected outputs…" /></label>
      {err && <p className="alert error">{err}</p>}
      {msg && <p className="alert success">{msg}</p>}
      <p className="muted small">{d.restricted ? 'Restricted dataset: an RSA data steward reviews the request.'
        : 'Public dataset: access is granted at once and your token appears here.'}</p>
      <button className="btn btn-primary" disabled={busy}>{busy ? 'Sending…' : d.restricted ? 'Request access' : 'Get access now'}</button>
    </form>
  )
}
