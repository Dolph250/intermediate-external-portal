import { useEffect, useState } from 'react'
import { Link, useLocation } from 'react-router-dom'
import Icon from '../Icon'
import Loader from '../Loader'
import CodeSnippets from '../CodeSnippets'
import RequestDataButton from '../RequestData'
import { useAuth } from '../../context/AuthContext'
import { getMyAccess, requestAccess } from '../../services/api'
import { downloadDatasetZip } from './zipDownload'

const PURPOSES = [
  ['ACADEMIA', 'Academic research or teaching'], ['GOVERNMENT_USE', 'Government planning'],
  ['RESEARCH_AND_DEVELOPMENT', 'Research and development'], ['BUSINESS', 'Business or product'],
  ['JOURNALISM', 'Journalism'], ['OTHER', 'Other (NGO, personal…)'],
]

const GEOM_TYPES = /geometry|geography|point|linestring|polygon/i
const GEOM_NAMES = ['geom', 'geometry', 'the_geom', 'shape', 'wkb_geometry', 'geog']

// Download sub-tab.
//   not signed in  -> Sign in / Create an account, then straight back here
//   signed in      -> request access (unchanged team flow), then download once approved
export default function DataDownload({ d }) {
  const { user, ready } = useAuth()
  const { pathname, search } = useLocation()

  if (!ready) return <Loader />
  if (!user) {
    // come back to this dataset's Download sub-tab after signing in or creating an account
    const next = encodeURIComponent(`${pathname}${search || '?tab=data&view=download'}`)
    return (
      <div className="access-cta">
        <Icon name="lock" size={28} />
        <h3>Sign in to download this dataset</h3>
        <p className="muted">
          Downloads are free with an RSA GeoHub account. Sign in if you already have one, or create one in a minute.
          You will come straight back here.
        </p>
        <div className="row-gap">
          <Link className="btn btn-primary" to={`/signin?next=${next}`}><Icon name="login" size={17} /> Sign in</Link>
          <Link className="btn btn-outline" to={`/signup?next=${next}`}><Icon name="user" size={17} /> Create an account</Link>
        </div>
      </div>
    )
  }
  return <SignedInDownload d={d} user={user} />
}

function SignedInDownload({ d, user }) {
  const [mine, setMine] = useState(null)
  const [form, setForm] = useState({ usageType: 'NON_COMMERCIAL', purposes: [], note: '' })
  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState(null)
  const [err, setErr] = useState(null)
  const [zipping, setZipping] = useState(false)
  const [zipErr, setZipErr] = useState(null)

  const load = () => getMyAccess().then((r) => setMine(r.requests.find((x) => x.dataset === d.fqn) || false)).catch(() => setMine(false))
  useEffect(() => { load() }, [d.fqn])

  if (mine === null) return <Loader />

  // what the ZIP will hold (the server decides; this mirrors its rule for the label)
  const name = d.name || d.fqn.split('.').pop()
  const fmt = d.format || (d.arcgis || (d.columnList || []).some((c) => GEOM_TYPES.test(c.type || '') || GEOM_NAMES.includes(c.name.toLowerCase()))
    ? 'geojson' : 'csv')

  if (mine && mine.token) {
    return (
      <>
        <p className="alert success">
          Your access is approved. Your token is valid until {mine.expires ? new Date(mine.expires * 1000).toLocaleDateString() : 'further notice'}.
        </p>
        <button type="button" className="download-card download-main" disabled={zipping}
          onClick={async () => {
            setZipping(true); setZipErr(null)
            try { await downloadDatasetZip(d, { ...mine, email: mine.email || user.email }, fmt) }
            catch (e) { setZipErr(e.message || 'The download failed.') }
            finally { setZipping(false) }
          }}>
          <Icon name="download" size={26} />
          <span>
            <b>{zipping ? 'Preparing the ZIP…' : 'Download dataset (ZIP)'}</b>
            <span className="muted small">
              {name}.zip contains <code>{name}.{fmt}</code>, the data in its own format
              {fmt === 'geojson' ? ' (with geometry, EPSG:4326, for QGIS, ArcGIS Pro or geopandas)' : ' (for Excel, R or pandas)'},
              its metadata as <code>{name}_metadata.json</code> and <code>{name}_metadata.csv</code>,
              and a <code>README.txt</code> that describes the dataset and its columns in detail.
            </span>
          </span>
        </button>
        {zipErr && <p className="alert error">{zipErr}</p>}
        <div className="notebook-cta">
          <div>
            <h3>Analyse this dataset in Jupyter</h3>
            <p className="muted small">Write and run Python here, with tables, charts and maps. Nothing to install.</p>
          </div>
          <Link className="btn btn-primary" to={`/datasets/${encodeURIComponent(d.fqn)}/notebook`}>
            <Icon name="columns" size={17} /> Open in Jupyter
          </Link>
        </div>
        <h3 className="snippets-title">Or load it in code</h3>
        <CodeSnippets fqn={d.fqn} token={mine.token} />
        <p className="muted small">All your tokens are in <Link to="/profile?tab=access">My data access</Link>.</p>
      </>
    )
  }
  if (mine && mine.status === 'pending') {
    return <p className="alert">Your request is waiting for review by an RSA data steward. You will get an email as soon as it is approved, and the download buttons will appear here.</p>
  }

  const toggle = (p) => setForm((f) => ({ ...f, purposes: f.purposes.includes(p) ? f.purposes.filter((x) => x !== p) : [...f.purposes, p] }))
  const submit = async (e) => {
    e.preventDefault(); setErr(null)
    if (!form.purposes.length) return setErr('Choose at least one purpose.')
    setBusy(true)
    try {
      const r = await requestAccess({ fqn: d.fqn, ...form })
      // public datasets are approved at once by the server; restricted ones wait for a data steward
      setMsg(r.status === 'approved' ? 'Access granted. Your download and token are below, and were emailed to you.'
                                     : 'Request sent. This dataset is restricted, so an RSA data steward reviews it; you will get an email.')
      load()
    }
    catch (e2) { setErr(e2.message) } finally { setBusy(false) }
  }

  return (
    <>
    <div className="rq-cta">
      <div><b>Need the files?</b><p className="muted small">Request this dataset as Excel or GeoJSON + Shapefile, with its metadata. Download link valid 30 days.</p></div>
      <RequestDataButton className="btn btn-primary" preselect={d.fqn}>Request data files <Icon name="download" size={16} /></RequestDataButton>
    </div>
    <p className="muted small" style={{ margin: '18px 0 6px' }}>Or get access now and download it here or read it from code:</p>
    <form className="form request-form" onSubmit={submit}>
      {mine && mine.status && <p className="alert">Your previous request is {mine.status}. You can ask again below.</p>}
      <p className="muted">Requesting as <b>{user.name}</b> ({user.email} · {user.phone}). Once approved, you can download the dataset here.</p>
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
        : 'Public dataset: access is granted at once.'}</p>
      <button className="btn btn-primary" disabled={busy}>{busy ? 'Sending…' : d.restricted ? 'Request access' : 'Get access now'}</button>
    </form>
    </>
  )
}
