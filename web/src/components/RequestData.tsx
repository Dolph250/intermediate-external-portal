import { useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import InputIcon from './InputIcon'
import { Link, useLocation, useNavigate, useSearchParams } from 'react-router-dom'
import Icon from './Icon'
import { useAuth } from '../context/AuthContext'
import { useCatalogue } from '../context/CatalogueContext'
import { submitDataRequest } from '../services/api'
import Button, { buttonClass } from './ui/Button'

// "Request data" button + form.
// Signed out: the button sends the visitor to sign in (or sign up) and brings them back
// with the form open. Signed in: the form opens; the visitor describes the data they need,
// and an RSA admin approves it on the Data access page, choosing the dataset(s) to send. An approved request emails a private
// download link valid for 30 days (Excel for tables; zip with GeoJSON + Shapefile +
// metadata.json for map layers). Revoking it disables the link and emails the requester.
// preselect: attach that dataset to the request (dataset page only). openKey: which button
// reopens after sign-in when several are on one page (the home slides); attaches nothing.
export default function RequestDataButton({ className = buttonClass({ variant: 'light' }), preselect, openKey, children }: { className?: any; preselect?: any; openKey?: any; children?: any }) {
  const { user, ready } = useAuth()
  const navigate = useNavigate()
  const location = useLocation()
  const [params, setParams] = useSearchParams()
  const [open, setOpen] = useState(false)
  const [asked, setAsked] = useState('')

  // ?request=1 (or ?request=<dataset>): open the form straight away, after sign-in when needed.
  // ?data=<dataset title> fills in what is asked for (the GeoHub AI Assistant's
  // "Request this dataset" links).
  useEffect(() => {
    const want = params.get('request')
    if (!want || want !== (openKey || preselect || '1')) return
    if (user) {
      setAsked(params.get('data') || '')
      setOpen(true)
      const next = new URLSearchParams(params); next.delete('request'); next.delete('data'); setParams(next, { replace: true })
    } else if (ready !== false && params.get('data')) {
      navigate(`/signin?reason=request&next=${encodeURIComponent(location.pathname + location.search)}`)
    }
  }, [user, ready, params.get('request')]) // eslint-disable-line react-hooks/exhaustive-deps

  const start = () => {
    if (user) return setOpen(true)
    const back = `${location.pathname}?request=${encodeURIComponent(openKey || preselect || '1')}`
    navigate(`/signin?reason=request&next=${encodeURIComponent(back)}`)
  }
  return (
    <>
      <button type="button" className={className} onClick={start}>
        {children || <>Request data <Icon name="download" size={16} /></>}
      </button>
      {open && <RequestDataModal preselect={preselect} asked={asked} onClose={() => { setOpen(false); setAsked('') }} />}
    </>
  )
}

function RequestDataModal({ preselect, asked = '', onClose }: { preselect?: any; asked?: string; onClose?: any; children?: any }) {
  const { user } = useAuth()
  const { datasets } = useCatalogue()
  const first = useRef(null)
  const [f, setF] = useState({
    firstName: user.firstName || '', lastName: user.lastName || '', email: user.email || '',
    phone: user.phone || '', institution: user.organisation || '', institutionEmail: '',
    dataRequested: asked ? `The dataset "${asked}"` : '', reason: '',
  })
  // Opened from a dataset page: that dataset is attached for the admin (they can change it).
  const fromPage = preselect && preselect !== '1' ? datasets.find((d) => d.fqn === preselect) : null
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState(null)
  const [done, setDone] = useState(null)
  const upd = (k) => (e) => setF({ ...f, [k]: e.target.value })

  // Runs once when the form opens. onClose is read through a ref: the page behind can
  // re-render (the home slider moves every few seconds) and that must not move the cursor.
  const closeRef = useRef(onClose)
  closeRef.current = onClose
  useEffect(() => {
    const prev = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    first.current?.focus()
    const esc = (e) => { if (e.key === 'Escape') closeRef.current() }
    window.addEventListener('keydown', esc)
    return () => {
      document.body.style.overflow = prev
      window.removeEventListener('keydown', esc)
    }
  }, [])

  const submit = async (e) => {
    e.preventDefault(); e.stopPropagation(); setErr(null)
    if (f.dataRequested.trim().length < 5) return setErr('Tell us what data you are asking for.')
    if (!/^\+?\d{9,15}$/.test(f.phone.replace(/[\s-]/g, ''))) return setErr('Enter a valid phone number, e.g. +250 788 123 456.')
    if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(f.institutionEmail)) return setErr('Enter a valid institution email.')
    if (f.reason.trim().length < 20) return setErr('Describe in a few sentences why you need the data (at least 20 characters).')
    setBusy(true)
    try {
      const portalUrl = `${window.location.origin}${import.meta.env.BASE_URL.replace(/\/$/, '')}`
      setDone(await submitDataRequest({ ...f, datasets: fromPage ? [fromPage.fqn] : [], portalUrl }))
    } catch (e2) { setErr(e2.message) } finally { setBusy(false) }
  }

  return createPortal(
    <div className="modal-backdrop" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose() }}>
      <div className="modal" role="dialog" aria-modal="true" aria-labelledby="rq-title">
        <header className="modal-head">
          <span className="modal-icon"><Icon name="send" size={17} /></span>
          <h2 id="rq-title">Request data</h2>
          <button type="button" className="modal-close" onClick={onClose} aria-label="Close"><Icon name="close" size={18} /></button>
        </header>
        <p className="modal-sub muted">The Rwanda Space Agency reviews every request. You get an email when it is approved; then sign in to download the data or get your API token (valid 30 days).</p>

        {done ? (
          <div className="modal-body rq-done">
            <span className="rq-done-icon"><Icon name="check" size={28} /></span>
            <h3>Request sent</h3>
            <p>Reference <b>{done.reference}</b>. {done.emailed?.sent || done.emailed?.queued
              ? <>A receipt is on its way to <b>{f.email}</b>.</>
              : <>Your request is saved. (The receipt email could not be sent right now; nothing else is needed from you.)</>}</p>
            <p className="rq-asked">“{done.dataRequested}”</p>
            <p className="muted">Follow its status in <Link to="/profile?tab=access" onClick={onClose}>My data access</Link>.</p>
            <Button type="button" variant="primary" onClick={onClose}>Close</Button>
          </div>
        ) : (
          <form className="form modal-body" onSubmit={submit} noValidate>
            <h3 className="rq-section">Your details</h3>
            <div className="form-row">
              <label>First name *<InputIcon icon="user" ref={first} required value={f.firstName} onChange={upd('firstName')} autoComplete="given-name" /></label>
              <label>Last name *<InputIcon icon="user" required value={f.lastName} onChange={upd('lastName')} autoComplete="family-name" /></label>
            </div>
            <div className="form-row">
              <label>Email *<InputIcon icon="mail" type="email" value={f.email} readOnly className="readonly" title="Emails about this request go to your account email" /></label>
              <label>Phone number *<InputIcon icon="phone" type="tel" required value={f.phone} onChange={upd('phone')} autoComplete="tel" placeholder="+250 788 123 456" /></label>
            </div>
            <p className="hint">Emails about this request go to your account email.</p>

            <h3 className="rq-section">Institution</h3>
            <div className="form-row">
              <label>Institution name *<InputIcon icon="institution" required value={f.institution} onChange={upd('institution')} autoComplete="organization" placeholder="University, ministry, company…" /></label>
              <label>Institution email *<InputIcon icon="mail" type="email" required value={f.institutionEmail} onChange={upd('institutionEmail')} placeholder="info@institution.rw" /></label>
            </div>

            <h3 className="rq-section">Your request</h3>
            <label>What data are you asking for? *
              <textarea rows={3} required value={f.dataRequested} onChange={upd('dataRequested')} maxLength={1000}
                        placeholder="e.g. Medium-voltage power lines and transformers for Musanze district, latest version." /></label>
            {fromPage && <p className="hint">From the page you were on: <b>{fromPage.title}</b>. The RSA team will confirm which datasets match.</p>}

            <label>Description (reason for the request) *
              <textarea rows={4} required value={f.reason} onChange={upd('reason')} maxLength={2000}
                        placeholder="What the data is for: project, study or service, and the expected outputs." /></label>
            <p className="hint">{f.reason.trim().length < 20 ? `At least 20 characters (${f.reason.trim().length}/20)` : `${f.reason.length}/2000`}</p>

            <div className="rq-note"><Icon name="layers" size={16} />
              <span>Tables arrive as an Excel file (a <b>Data</b> sheet and a <b>Metadata</b> sheet). Map layers arrive
                with <b>GeoJSON</b> and <b>Shapefile</b>; images (rasters) as <b>GeoTIFF</b>. Every download also has
                <b>metadata.json</b> and a <b>README</b>.</span></div>

            {err && <p className="alert error">{err}</p>}
            <div className="modal-actions">
              <Button type="button" variant="outline" onClick={onClose}>Cancel</Button>
              <Button variant="primary" disabled={busy}>{busy ? 'Sending…' : 'Submit request'}</Button>
            </div>
          </form>
        )}
      </div>
    </div>,
    document.body,
  )
}
