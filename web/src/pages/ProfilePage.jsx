import { useEffect, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import Icon from '../components/Icon'
import Loader from '../components/Loader'
import PasswordInput from '../components/PasswordInput'
import CodeSnippets from '../components/CodeSnippets'
import { useAuth } from '../context/AuthContext'
import { changePassword, getMyAccess, setToken } from '../services/api'
import { datasetPath } from '../services/format'
import { passwordIsValid } from './SignUpPage'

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

function Overview({ u }) {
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
  const [data, setData] = useState(null)
  const [err, setErr] = useState(null)
  const [pick, setPick] = useState(null)
  const [shown, setShown] = useState({})
  useEffect(() => { getMyAccess().then((d) => { setData(d); setPick(d.requests.find((r) => r.token)?.id || null) }).catch((e) => setErr(e.message)) }, [])
  if (err) return <p className="alert error">{err}</p>
  if (!data) return <Loader />
  const rows = data.requests
  const current = rows.find((r) => r.id === pick && r.token)
  if (!rows.length) {
    return <p className="empty">No requests yet. Open any dataset and choose <b>Get the data</b> to request access.
      <br /><Link to="/datasets" className="btn btn-primary" style={{ marginTop: 14 }}>Browse datasets</Link></p>
  }
  return (
    <>
      <div className="table-wrap"><table className="table">
        <thead><tr><th>Dataset</th><th>Status</th><th>Token / download</th><th>Valid until</th></tr></thead>
        <tbody>{rows.map((r) => {
          const [label, cls] = STATUS[r.status] || [r.status, 'b-grey']
          return (
            <tr key={r.id} className={current?.id === r.id ? 'picked' : ''}>
              <td>{r.dataset && r.kind !== 'package' ? <Link to={datasetPath(r.dataset)}><b>{r.datasetTitle || r.dataset}</b></Link>
                : <b>{r.status === 'approved' || r.status === 'expired' ? r.datasetTitle : (r.dataRequested || r.datasetTitle)}</b>}
                <div className="muted small">{r.requested}{r.kind === 'package' ? ` · Data request${r.reference ? ` ${r.reference}` : ''}` : ' · API token'}</div></td>
              <td><span className={`badge ${cls}`}>{label}</span></td>
              <td>{r.downloadUrl ? (
                <a className="btn btn-sm btn-primary" href={r.downloadUrl}><Icon name="download" size={14} /> Download data</a>
              ) : r.token ? (
                <span className="token-cell">
                  <code>{shown[r.id] ? r.token : `${'•'.repeat(10)}${r.token.slice(-4)}`}</code>
                  <button className="btn btn-sm" onClick={() => setShown({ ...shown, [r.id]: !shown[r.id] })}>{shown[r.id] ? 'Hide' : 'Show'}</button>
                  <button className="btn btn-sm" onClick={() => navigator.clipboard?.writeText(r.token)}><Icon name="copy" size={14} /></button>
                  <button className="btn btn-sm btn-primary" onClick={() => setPick(r.id)}>Use in code</button>
                </span>) : <span className="muted small">{r.status === 'pending' ? 'After approval' : '—'}</span>}</td>
              <td className="small">{(r.token || r.downloadUrl) && r.expires ? new Date(r.expires * 1000).toLocaleDateString() : '—'}</td>
            </tr>)
        })}</tbody>
      </table></div>
      {current && (<><h3 className="sub-title">Use “{current.datasetTitle}” from your code</h3>
        <CodeSnippets fqn={current.dataset} token={current.token} base={data.publicUrl || undefined} /></>)}
      <p className="muted small">Keep tokens private: every download is logged against them. An email is sent when a request is approved.</p>
    </>
  )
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
      <button className="btn btn-primary" disabled={busy}>{busy ? 'Saving…' : 'Change password'}</button>
    </form>
  )
}
