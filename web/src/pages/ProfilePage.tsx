import { useEffect, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import Icon from '../components/Icon'
import PasswordInput from '../components/PasswordInput'
import CodeSnippets from '../components/CodeSnippets'
import { useAuth } from '../context/AuthContext'
import { changePassword, getMyAccess, setToken } from '../services/api'
import { datasetPath, copyText } from '../services/format'
import { passwordIsValid } from './SignUpPage'
import { SkelLines } from '../components/Skeleton'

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
  const want = params.get('request')            // from the approval email: open this request
  const [data, setData] = useState(null)
  const [err, setErr] = useState(null)
  const [pick, setPick] = useState(null)        // request whose token panel is open
  const [shown, setShown] = useState({})
  const [copied, setCopied] = useState(null)
  const [ds, setDs] = useState(0)               // dataset shown in the code examples
  useEffect(() => {
    getMyAccess().then((d) => {
      setData(d)
      const r = want && d.requests.find((x) => x.id === want || x.reference === want)
      if (r?.token) setPick(r.id)
      if (r) setTimeout(() => document.getElementById(`req-${r.id}`)?.scrollIntoView({ behavior: 'smooth', block: 'center' }), 150)
    }).catch((e) => setErr(e.message))
  }, [want])
  if (err) return <p className="alert error">{err}</p>
  if (!data) return <div className="container page"><SkelLines n={6} label="Loading your profile…" /></div>
  const rows = data.requests
  const current = rows.find((r) => r.id === pick && r.token)
  if (!rows.length) {
    return <p className="empty">No requests yet. Use <b>Request data</b> on the home page or on any dataset.
      <br /><Link to="/datasets" className="btn btn-primary" style={{ marginTop: 14 }}>Browse datasets</Link></p>
  }
  const copy = (id, text) => { navigator.clipboard?.writeText(text); setCopied(id); setTimeout(() => setCopied(null), 1600) }
  const openToken = (r) => { setPick(pick === r.id ? null : r.id); setDs(0) }
  const list = current?.datasets?.length ? current.datasets : current ? [{ fqn: current.dataset, title: current.datasetTitle }] : []
  const target = list[Math.min(ds, list.length - 1)]
  return (
    <>
      <div className="table-wrap"><table className="table">
        <thead><tr><th>Dataset</th><th>Status</th><th>Access</th><th>Valid until</th></tr></thead>
        <tbody>{rows.map((r) => {
          const [label, cls] = STATUS[r.status] || [r.status, 'b-grey']
          return (
            <tr key={r.id} id={`req-${r.id}`} className={current?.id === r.id || want === r.id ? 'picked' : ''}>
              <td>{r.dataset && r.kind !== 'package' ? <Link to={datasetPath(r.dataset)}><b>{r.datasetTitle || r.dataset}</b></Link>
                : <b>{r.status === 'approved' || r.status === 'expired' ? r.datasetTitle : (r.dataRequested || r.datasetTitle)}</b>}
                <div className="muted small">{r.requested}{r.kind === 'package' ? ` · Data request${r.reference ? ` ${r.reference}` : ''}` : ' · API token'}</div></td>
              <td><span className={`badge ${cls}`}>{label}</span>
                {r.decisionReason && <div className="muted small" style={{ marginTop: 4, maxWidth: 260 }}>“{r.decisionReason}”</div>}</td>
              <td>{r.token ? (
                <span className="token-cell">
                  <button className={`btn btn-sm ${current?.id === r.id ? 'btn-primary' : 'btn-outline'}`} onClick={() => openToken(r)}>
                    <Icon name="lock" size={14} /> {current?.id === r.id ? 'Hide token' : 'Get token'}</button>
                  {r.downloadUrl && <a className="btn btn-sm btn-primary" href={r.downloadUrl}><Icon name="download" size={14} /> Download data</a>}
                </span>) : <span className="muted small">{r.status === 'pending' ? 'After approval' : '—'}</span>}</td>
              <td className="small">{r.token && r.expires ? new Date(r.expires * 1000).toLocaleDateString() : '—'}</td>
            </tr>)
        })}</tbody>
      </table></div>

      {current && (
        <section className="token-panel">
          <h3 className="sub-title">Your access token{current.reference ? ` · ${current.reference}` : ''}</h3>
          <p className="muted small">Use it to read the data from code (Python, R, curl). It works only for the datasets of this
            request and stops when access expires or is revoked. Keep it private: every call is logged.</p>
          <div className="token-box">
            <code>{shown[current.id] ? current.token : `${'•'.repeat(18)}${current.token.slice(-4)}`}</code>
            <button className="btn btn-sm" onClick={() => setShown({ ...shown, [current.id]: !shown[current.id] })}>
              <Icon name="eye" size={14} /> {shown[current.id] ? 'Hide' : 'Show'}</button>
            <button className="btn btn-sm btn-primary" onClick={() => copy(current.id, current.token)}>
              <Icon name={copied === current.id ? 'check' : 'copy'} size={14} /> {copied === current.id ? 'Copied' : 'Copy token'}</button>
          </div>
          {current.datasets?.length > 0 && (<>
            <h4 className="token-sub">Download one dataset</h4>
            <ul className="token-files">{current.datasets.map((d) => (
              <li key={d.fqn}><span>{d.title}</span>
                <a className="btn btn-sm btn-outline" href={d.downloadUrl}><Icon name="download" size={14} /> Data + metadata</a></li>))}</ul>
          </>)}
          {target && (<>
            <h4 className="token-sub">Use it in code</h4>
            {list.length > 1 && (
              <label className="token-pick">Dataset
                <select value={ds} onChange={(e) => setDs(Number(e.target.value))}>
                  {list.map((d, i) => <option key={d.fqn} value={i}>{d.title}</option>)}</select></label>)}
            <CodeSnippets fqn={target.fqn} token={current.token} base={data.publicUrl || undefined} />
          </>)}
        </section>)}
      <p className="muted small">An email is sent when a request is approved. You can always come back here for the token and the download.</p>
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
