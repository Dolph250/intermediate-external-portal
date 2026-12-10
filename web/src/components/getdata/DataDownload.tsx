import { useEffect, useState } from 'react'
import { Link, useLocation, useSearchParams } from 'react-router-dom'
import Icon from '../Icon'
import CodeSnippets from '../CodeSnippets'
import { useAuth } from '../../context/AuthContext'
import { getMyAccess, requestAccess } from '../../services/api'
import { accessFor } from '../../services/myAccess'
import { datasetKind, downloadDatasetAs, formatsFor } from './zipDownload'
import { SkelLines } from '../Skeleton'
import Swal from 'sweetalert2'
import { TermsModal, TERMS_VERSION } from '../TermsOfUse'
import type { DownloadProgress } from '../../types/gis'
import Button, { buttonClass } from '../ui/Button'
import { inRwanda } from '../../utils/time'

const mb = (n: number) => (n / 1048576).toFixed(n < 10485760 ? 1 : 0)
const clock = (s: number) => `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`

// The download's progress: a moving bar while the server prepares the file, then % and MB.
function DownloadBar({ p, started }: { p: DownloadProgress | null; started: number }) {
  const [, tick] = useState(0)
  useEffect(() => { const t = setInterval(() => tick((n) => n + 1), 1000); return () => clearInterval(t) }, [])
  if (!p) return null
  const secs = Math.round((Date.now() - started) / 1000)
  const pct = p.phase === 'downloading' && p.total ? Math.min(100, Math.round((p.loaded || 0) / p.total * 100)) : null
  return (
    <div className="dl-progress" role="status" aria-live="polite">
      <div className={`dl-track${pct == null ? ' indeterminate' : ''}`}
           role="progressbar" aria-valuemin={0} aria-valuemax={100} aria-valuenow={pct ?? undefined}>
        <div className="dl-fill" style={pct == null ? undefined : { width: `${pct}%` }} />
      </div>
      <p className="muted small">
        {p.phase === 'preparing'
          ? <>Preparing the file on the server… {clock(secs)}. Images can take a few minutes; keep this page open.</>
          : pct != null
            ? <>Downloading… <b>{pct}%</b> ({mb(p.loaded || 0)} of {mb(p.total)} MB)</>
            : <>Downloading… {mb(p.loaded || 0)} MB received</>}
      </p>
    </div>
  )
}

const PURPOSES = [
  ['ACADEMIA', 'Academic research or teaching'], ['GOVERNMENT_USE', 'Government planning'],
  ['RESEARCH_AND_DEVELOPMENT', 'Research and development'], ['BUSINESS', 'Business or product'],
  ['JOURNALISM', 'Journalism'], ['OTHER', 'Other (NGO, personal…)'],
]

const KIND_TEXT = {
  vector: 'vector data (a map layer of points, lines or polygons)',
  table: 'a table without geometry',
  raster: 'raster data (an image)',
}
// the data file(s) each format puts in the ZIP
const DATA_FILES = {
  geojson: ['.geojson'], shapefile: ['.shp', '.shx', '.dbf', '.prj', '.cpg'], csv: ['.csv'], kml: ['.kml', '.kmz'],
  gpkg: ['.gpkg'], geotiff: ['.tif'], xlsx: ['.xlsx'], json: ['.json'],
}

// Download sub-tab.
//   not signed in  -> Sign in / Create an account, then straight back here
//   signed in      -> request access (unchanged team flow), then download once approved
export default function DataDownload({ d }: { d?: any; children?: any }) {
  const { user, ready } = useAuth()
  const { pathname, search } = useLocation()

  if (!ready) return <SkelLines n={3} />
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
          <Link className={buttonClass({ variant: 'primary' })} to={`/signin?next=${next}`}><Icon name="login" size={17} /> Sign in</Link>
          <Link className={buttonClass({ variant: 'outline' })} to={`/signup?next=${next}`}><Icon name="user" size={17} /> Create an account</Link>
        </div>
      </div>
    )
  }
  return <SignedInDownload d={d} user={user} />
}

function SignedInDownload({ d, user }: { d?: any; user?: any; children?: any }) {
  const [mine, setMine] = useState(null)
  const [form, setForm] = useState({ usageType: 'NON_COMMERCIAL', purposes: [], note: '' })
  const [busy, setBusy] = useState(false)
  const [accepted, setAccepted] = useState(false)       // "I accept the terms of use" (required)
  const [showTerms, setShowTerms] = useState(false)
  const [msg, setMsg] = useState(null)
  const [err, setErr] = useState(null)
  const [zipping, setZipping] = useState(false)
  const [zipErr, setZipErr] = useState(null)
  const [picked, setPicked] = useState('')         // format chosen in the drop-down ('' = the dataset's own)
  const [progress, setProgress] = useState<DownloadProgress | null>(null)
  const [started, setStarted] = useState(0)

  const [params] = useSearchParams()
  const focus = params.get('focus')             // 'code': came from "API access" (page button or email)
  const load = () => getMyAccess().then((r) => setMine(accessFor(r.requests, d.fqn) || false)).catch(() => setMine(false))
  useEffect(() => { load() }, [d.fqn])

  // eslint-disable-next-line react-hooks/rules-of-hooks
  useEffect(() => {
    if (focus === 'code' && mine && mine.token) {
      setTimeout(() => document.getElementById('api-code')?.scrollIntoView({ behavior: 'smooth', block: 'start' }), 250)
    }
  }, [focus, mine])

  if (mine === null) return <SkelLines n={3} />

  // formats offered for this dataset (the server sends them; vector / table / raster)
  const name = d.name || d.fqn.split('.').pop()
  const kind = datasetKind(d)
  const formats = formatsFor(d)
  const native = formats.find((f) => f.native) || formats[0]
  const sel = formats.find((f) => f.id === picked) || native
  const get = async () => {
    setZipping(true); setZipErr(null); setStarted(Date.now()); setProgress({ phase: 'preparing' })
    try { await downloadDatasetAs(d, { ...mine, email: mine.email || user.email }, sel.id, setProgress) }
    catch (e) { setZipErr(e.message || 'The download failed.') }
    finally { setZipping(false); setProgress(null) }
  }

  if (mine && mine.token) {
    return (
      <>
        <p className="alert success">
          Your access is approved. Your token is valid until {mine.expires ? new Date(mine.expires * 1000).toLocaleDateString(undefined, inRwanda()) : 'further notice'}.
        </p>
        <section className="format-picker" aria-labelledby="fmt-title">
          <h3 id="fmt-title">Download the data</h3>
          <p className="muted small">
            This dataset is {KIND_TEXT[kind]}, published as <b>{native.label}</b>.
            {kind === 'raster' ? ' Raster data is delivered as GeoTIFF.' : ' Choose the format you want; it is converted for you.'}
          </p>
          <div className="format-row">
            <label className="format-select">
              <span>Format</span>
              <select value={sel.id} onChange={(e) => { setPicked(e.target.value); setZipErr(null) }} disabled={zipping}>
                {formats.map((f) => (
                  <option key={f.id} value={f.id}>{f.label} (.{f.ext}){f.native ? ' · original format' : ''}</option>
                ))}
              </select>
            </label>
            <Button type="button" variant="primary" disabled={zipping} aria-busy={zipping} onClick={get}>
              <Icon name="download" size={17} /> {zipping ? (progress?.phase === 'downloading' ? 'Downloading…' : 'Preparing the ZIP…') : `Download ${sel.label}`}
            </Button>
          </div>
          {zipping && <DownloadBar p={progress} started={started} />}
          <p className="muted small format-about">{sel.about}</p>
          <div className="format-contents">
            <b><code>{name}_{sel.id}.zip</code> contains</b>
            <ul>
              <li>{(DATA_FILES[sel.id] || [`.${sel.ext}`]).map((x) => <code key={x}>{name}{x}</code>)} <span className="muted">the data</span></li>
              <li><code>{name}_metadata.json</code> <span className="muted">the metadata (JSON): description, summary, attributes, properties</span></li>
              <li><code>{name}_attributes.csv</code> <span className="muted">the attributes and what they mean (opens in Excel)</span></li>
              <li><code>README.md</code> <span className="muted">the dataset, its columns, and how to open the file</span></li>
            </ul>
          </div>
          {zipErr && <p className="alert error" role="alert">{zipErr}</p>}
        </section>
        <div className="notebook-cta">
          <div>
            <h3>Analyse this dataset in Jupyter</h3>
            <p className="muted small">Write and run Python here, with tables, charts and maps. Nothing to install.</p>
          </div>
          <Link className={buttonClass({ variant: 'primary' })} to={`/datasets/${encodeURIComponent(d.fqn)}/notebook`}>
            <Icon name="columns" size={17} /> Open in Jupyter
          </Link>
        </div>
        <h3 className="snippets-title" id="api-code">API access: load it in code</h3>
        <p className="muted small">Python, curl, R and JavaScript, with your token already filled in.</p>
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
    if (!accepted) {
      const r = await Swal.fire({
        icon: 'warning', title: 'Please accept the terms and conditions',
        text: 'Tick “I have read and accept the Terms of use and data disclaimer” to continue.',
        confirmButtonText: 'Read the terms', showCancelButton: true, cancelButtonText: 'OK',
        confirmButtonColor: '#0079A8',
      })
      if (r.isConfirmed) setShowTerms(true)
      return
    }
    setBusy(true)
    try {
      // portalUrl: the approval email's buttons open this dataset on the portal
      const portalUrl = `${window.location.origin}${import.meta.env.BASE_URL.replace(/\/$/, '')}`
      const r = await requestAccess({ fqn: d.fqn, ...form, portalUrl, acceptedTerms: true, termsVersion: TERMS_VERSION })
      // public datasets are approved at once by the server; restricted ones wait for a data steward
      setMsg(r.status === 'approved' ? 'Access granted. Your download and token are below, and were emailed to you.'
                                     : 'Request sent. This dataset is restricted, so an RSA data steward reviews it; you will get an email.')
      load()
    }
    catch (e2) { setErr(e2.message) } finally { setBusy(false) }
  }

  return (
    <>
    <form className="form request-form" onSubmit={submit}>
      {mine && mine.status && <p className="alert">Your previous request is {mine.status}. You can ask again below.</p>}
      <p className="muted">Requesting as <b>{user.name}</b> ({user.email} · {user.phone}).{' '}
        {d.restricted
          ? 'An RSA data steward reviews the request; once approved, you can download the dataset here.'
          : 'Access is approved automatically: answer two quick questions, click Get access now, and download straight away.'}</p>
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
      <label className={`terms-accept ${accepted ? 'on' : ''}`}>
        <input type="checkbox" checked={accepted} onChange={(e) => setAccepted(e.target.checked)} />
        <span>I have read and accept the{' '}
          <a href="#terms" onClick={(e) => { e.preventDefault(); setShowTerms(true) }}>Terms of use and data disclaimer</a>.</span>
      </label>
      <p className="muted small">{d.restricted ? 'Restricted dataset: an RSA data steward reviews the request.'
        : 'Public dataset: automatic approval, one click and the download is yours.'}</p>
      <Button variant="primary" disabled={busy}>{busy ? 'Sending…' : d.restricted ? 'Request access' : 'Get access now'}</Button>
    </form>
    {showTerms && <TermsModal onClose={() => setShowTerms(false)} onAccept={() => setAccepted(true)} />}
    </>
  )
}
