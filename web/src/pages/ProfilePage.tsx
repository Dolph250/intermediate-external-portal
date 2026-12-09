import { useEffect, useState } from 'react'
import { createPortal } from 'react-dom'
import { Link, useSearchParams } from 'react-router-dom'
import Icon from '../components/Icon'
import PasswordInput from '../components/PasswordInput'
import DataDownload from '../components/getdata/DataDownload'
import { useAuth } from '../context/AuthContext'
import { changePassword, getDataset, getMyAccess, setToken } from '../services/api'
import { datasetPath, copyText } from '../services/format'
import { passwordIsValid } from './SignUpPage'
import { SkelLines } from '../components/Skeleton'
import Button, { buttonClass } from '../components/ui/Button'

const TABS = [['overview', 'Overview'], ['access', 'My data access'], ['password', 'Change password']]
const STATUS = { approved: ['Approved', 'b-green'], pending: ['Waiting for review', 'b-amber'],
  revoked: ['Revoked', 'b-red'], expired: ['Expired', 'b-red'], rejected: ['Rejected', 'b-red'], declined: ['Not approved', 'b-red'] }

export default function ProfilePage() {
  const { user } = useAuth()
  const [params, setParams] = useSearchParams()
  const tab = TABS.some(([k]) => k === params.get('tab')) ? params.get('tab') : 'overview'
  return (
    <div className="container page">
      <div className="profile-card">
        <span className="avatar xl">{user.firstName.charAt(0).toUpperCase()}</span>
        <div><h1>{user.name}</h1><p className="muted">{user.email}</p><span className="badge b-blue">Data portal member</span></div>
      </div>
      <div className="tabs">
        {TABS.map(([k, label]) => <button key={k} className={tab === k ? 'active' : ''} onClick={() => setParams(k === 'overview' ? {} : { tab: k })}>{label}</button>)}
      </div>
      <div className="tab-panel">
        {tab === 'overview' && <Overview u={user} />}
        {tab === 'access' && <MyAccess />}
        {tab === 'password' && <Password />}
      </div>
    </div>
  )
}

function Overview({ u }: { u?: any; children?: any }) {
  return (
    <dl className="facts wide">
      <div><dt>Name</dt><dd>{u.name}</dd></div>
      <div><dt>Email</dt><dd>{u.email}</dd></div>
      <div><dt>Phone</dt><dd>{u.phone}</dd></div>
      <div><dt>Organisation</dt><dd>{u.organisation || '—'}</dd></div>
      <div><dt>Member since</dt><dd>{u.createdAt ? new Date(u.createdAt).toLocaleDateString() : '—'}</dd></div>
    </dl>
  )
}

function MyAccess() {
  const [params] = useSearchParams()
  const want = params.get('request')            // from the approval email: this request
  const [data, setData] = useState(null)
  const [err, setErr] = useState(null)
  const [open, setOpen] = useState(null)        // request whose "Get data" window is open
  useEffect(() => {
    getMyAccess().then((d) => {
      setData(d)
      const r = want && d.requests.find((x) => x.id === want || x.reference === want)
      if (r) setTimeout(() => document.getElementById(`req-${r.id}`)?.scrollIntoView({ behavior: 'smooth', block: 'center' }), 150)
    }).catch((e) => setErr(e.message))
  }, [want])
  if (err) return <p className="alert error">{err}</p>
  if (!data) return <div className="container page"><SkelLines n={6} label="Loading your profile…" /></div>
  const rows = data.requests
  if (!rows.length) {
    return <p className="empty">No requests yet. Use <b>Request data</b> on the home page or on any dataset.
      <br /><Link to="/datasets" className={buttonClass({ variant: 'primary' })} style={{ marginTop: 14 }}>Browse datasets</Link></p>
  }
  return (
    <>
      <div className="table-wrap"><table className="table">
        <thead><tr><th>Dataset</th><th>Status</th><th>Access</th><th>Valid until</th></tr></thead>
        <tbody>{rows.map((r) => {
          const [label, cls] = STATUS[r.status] || [r.status, 'b-grey']
          return (
            <tr key={r.id} id={`req-${r.id}`} className={open?.id === r.id || want === r.id ? 'picked' : ''}>
              <td>{r.dataset && r.kind !== 'package' ? <Link to={datasetPath(r.dataset)}><b>{r.datasetTitle || r.dataset}</b></Link>
                : <b>{r.status === 'approved' || r.status === 'expired' ? r.datasetTitle : (r.dataRequested || r.datasetTitle)}</b>}
                <div className="muted small">{r.requested}{r.kind === 'package' ? ` · Data request${r.reference ? ` ${r.reference}` : ''}` : ' · API token'}</div></td>
              <td><span className={`badge ${cls}`}>{label}</span>
                {r.decisionReason && <div className="muted small" style={{ marginTop: 4, maxWidth: 260 }}>“{r.decisionReason}”</div>}</td>
              <td>{r.token
                ? <Button variant="primary" size="sm" onClick={() => setOpen(r)}><Icon name="download" size={14} /> Get data</Button>
                : <span className="muted small">{r.status === 'pending' ? 'After approval' : '—'}</span>}</td>
              <td className="small">{r.token && r.expires ? new Date(r.expires * 1000).toLocaleDateString() : '—'}</td>
            </tr>)
        })}</tbody>
      </table></div>
      {open && <GetDataModal r={open} onClose={() => setOpen(null)} />}
      <p className="muted small">An email is sent when a request is approved. You can always come back here for your data.</p>
    </>
  )
}

// "Get data": the same Download panel as a dataset page (format, metadata, README, Jupyter and
// code in Python, curl, R and JavaScript), for one dataset of the request at a time. Works for
// datasets that are not published on the portal too (e.g. from GeoHub Enterprise).
function GetDataModal({ r, onClose }: { r?: any; onClose?: any; children?: any }) {
  const list = r.datasets?.length ? r.datasets : [{ fqn: r.dataset, title: r.datasetTitle }]
  const [i, setI] = useState(0)
  const [d, setD] = useState(null)
  const [err, setErr] = useState(null)
  const [shown, setShown] = useState(false)
  const [copied, setCopied] = useState(false)
  const target = list[Math.min(i, list.length - 1)]
  useEffect(() => {
    setD(null); setErr(null)
    getDataset(target.fqn).then(setD).catch((e) => setErr(e.message))
  }, [target.fqn])
  useEffect(() => {
    const esc = (e) => e.key === 'Escape' && onClose()
    addEventListener('keydown', esc); return () => removeEventListener('keydown', esc)
  }, [onClose])
  const copy = () => { copyText(r.token); setCopied(true); setTimeout(() => setCopied(false), 1600) }
  const at = (view) => `${datasetPath(target.fqn)}?tab=data&view=${view}`
  return createPortal(
    <div className="modal-backdrop" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose() }}>
      <div className="modal getdata-modal" role="dialog" aria-modal="true" aria-labelledby="gd-title">
        <header className="modal-head">
          <span className="modal-icon"><Icon name="download" size={20} /></span>
          <div>
            <h2 id="gd-title">Get data</h2>
            <p className="muted">{r.kind === 'package' ? `Data request${r.reference ? ` ${r.reference}` : ''}` : 'API token'}
              {r.expires ? ` · valid until ${new Date(r.expires * 1000).toLocaleDateString()}` : ''}</p>
          </div>
          <button type="button" className="modal-close" onClick={onClose} aria-label="Close"><Icon name="close" size={18} /></button>
        </header>
        <div className="modal-body">
          {list.length > 1 && (
            <label className="token-pick">Dataset
              <select value={i} onChange={(e) => setI(Number(e.target.value))}>
                {list.map((x, k) => <option key={x.fqn} value={k}>{x.title}</option>)}</select></label>)}
          <div className="gd-bar">
            <div className="token-box">
              <span className="muted small">Token</span>
              <code>{shown ? r.token : `${'•'.repeat(18)}${r.token.slice(-4)}`}</code>
              <Button size="sm" onClick={() => setShown(!shown)}><Icon name="eye" size={14} /> {shown ? 'Hide' : 'Show'}</Button>
              <Button variant="outline" size="sm" onClick={copy}><Icon name={copied ? 'check' : 'copy'} size={14} /> {copied ? 'Copied' : 'Copy'}</Button>
            </div>
            <span className="gd-links">
              {d?.kind === 'raster'
                ? <Button variant="outline" size="sm" disabled title="An image has no rows to preview: use Visualize to see it"><Icon name="eye" size={14} /> Preview</Button>
                : <Link className={buttonClass({ variant: 'outline', size: 'sm' })} to={at('preview')}><Icon name="eye" size={14} /> Preview</Link>}
              <Link className={buttonClass({ variant: 'outline', size: 'sm' })} to={at('visualize')}><Icon name="pin" size={14} /> Visualize</Link>
            </span>
          </div>
          {err && <p className="alert error">{err}</p>}
          {!d && !err && <SkelLines n={4} />}
          {d && <DataDownload d={d} />}
        </div>
      </div>
    </div>, document.body)
}

function Password() {
  const [f, setF] = useState({ current: '', next: '', confirm: '' })
  const [msg, setMsg] = useState(null)
  const [err, setErr] = useState(null)
  const [busy, setBusy] = useState(false)
  const submit = async (e) => {
    e.preventDefault(); setErr(null); setMsg(null)
    if (!passwordIsValid(f.next)) return setErr('Use 8–64 characters with an uppercase letter, a lowercase letter, a number and a special character.')
    if (f.next !== f.confirm) return setErr('The two new passwords don’t match.')
    setBusy(true)
    try { const r = await changePassword(f.current, f.next); setToken(r.token); setMsg('Password changed. Other devices were signed out.'); setF({ current: '', next: '', confirm: '' }) }
    catch (e2) { setErr(e2.message) } finally { setBusy(false) }
  }
  return (
    <form className="form narrow" onSubmit={submit}>
      <label>Current password<PasswordInput autoComplete="current-password" value={f.current} onChange={(e) => setF({ ...f, current: e.target.value })} /></label>
      <label>New password<PasswordInput autoComplete="new-password" value={f.next} onChange={(e) => setF({ ...f, next: e.target.value })} /></label>
      <label>Confirm new password<PasswordInput autoComplete="new-password" value={f.confirm} onChange={(e) => setF({ ...f, confirm: e.target.value })} /></label>
      {err && <p className="alert error">{err}</p>}
      {msg && <p className="alert success">{msg}</p>}
      <Button variant="primary" disabled={busy}>{busy ? 'Saving…' : 'Change password'}</Button>
    </form>
  )
}
