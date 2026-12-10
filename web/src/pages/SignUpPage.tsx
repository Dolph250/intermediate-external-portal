import { useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import AuthLayout from './AuthLayout'
import PasswordInput from '../components/ui/PasswordInput'
import Icon from '../components/Icon'
import InputIcon from '../components/ui/InputIcon'
import { useAuth } from '../context/AuthContext'
import { resendSignupCode } from '../services/api'
import { TermsModal } from '../components/TermsOfUse'
import Button from '../components/ui/Button'

export const passwordIsValid = (p) =>
  p.length >= 8 && p.length <= 64 && /[A-Z]/.test(p) && /[a-z]/.test(p) && /\d/.test(p) && /[^A-Za-z0-9]/.test(p)
const phoneIsValid = (p) => /^\+?\d{9,15}$/.test(p.replace(/[\s-]/g, ''))

// The code from the email: one round box per digit; typing moves on, Backspace goes back, paste fills all.
function CodeBoxes({ digits, value, onChange, disabled }) {
  const refs = useRef([])
  const chars = Array.from({ length: digits }, (_, i) => value[i] || '')
  const put = (i, v) => {
    const clean = v.replace(/\D/g, '')
    if (clean.length > 1) {                       // pasted or autofilled: spread it over the boxes
      const all = (value.slice(0, i) + clean).slice(0, digits)
      onChange(all); refs.current[Math.min(all.length, digits - 1)]?.focus(); return
    }
    const next = (value.slice(0, i) + clean + value.slice(i + 1)).slice(0, digits)
    onChange(next)
    if (clean && i < digits - 1) refs.current[i + 1]?.focus()
  }
  const key = (i, e) => {
    if (e.key === 'Backspace' && !chars[i] && i > 0) { refs.current[i - 1]?.focus(); onChange(value.slice(0, i - 1)) }
    if (e.key === 'ArrowLeft' && i > 0) refs.current[i - 1]?.focus()
    if (e.key === 'ArrowRight' && i < digits - 1) refs.current[i + 1]?.focus()
  }
  return (
    <div className="otp-boxes" role="group" aria-label={`${digits}-digit verification code`}>
      {chars.map((c, i) => (
        <input key={i} ref={(el) => { refs.current[i] = el }} className="otp-box" inputMode="numeric"
               autoComplete={i === 0 ? 'one-time-code' : 'off'} aria-label={`Digit ${i + 1}`} maxLength={digits}
               value={c} disabled={disabled} autoFocus={i === 0}
               onChange={(e) => put(i, e.target.value)} onKeyDown={(e) => key(i, e)}
               onFocus={(e) => e.target.select()} />
      ))}
    </div>
  )
}

export default function SignUpPage() {
  const { signUp, verifySignUp } = useAuth()
  const navigate = useNavigate()
  // ?next= brings people back to where they were (e.g. a dataset's Download sub-tab)
  const [params] = useSearchParams()
  const next = params.get('next')
  const [f, setF] = useState({ firstName: '', lastName: '', email: '', phone: '+250 ', organisation: '', password: '', confirm: '', terms: false })
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState(null)
  const upd = (k) => (e) => setF({ ...f, [k]: e.target.type === 'checkbox' ? e.target.checked : e.target.value })
  // step 2: the emailed code
  const [pending, setPending] = useState(null)     // {email, digits, minutes, resendIn}
  const [code, setCode] = useState('')
  const [wait, setWait] = useState(0)
  const [note, setNote] = useState(null)
  const [showTerms, setShowTerms] = useState(false)
  useEffect(() => {
    if (wait <= 0) return
    const t = setTimeout(() => setWait((w) => w - 1), 1000)
    return () => clearTimeout(t)
  }, [wait])

  const submit = async (e) => {
    e.preventDefault(); setErr(null)
    if (!phoneIsValid(f.phone)) return setErr('Enter a valid phone number, e.g. +250 788 123 456.')
    if (!passwordIsValid(f.password)) return setErr('Use 8–64 characters with an uppercase letter, a lowercase letter, a number and a special character.')
    if (f.password !== f.confirm) return setErr('The two passwords don’t match.')
    if (!f.terms) return setErr('Please accept the terms of use.')
    setBusy(true)
    try {
      const { confirm, terms, ...form } = f
      const r = await signUp(form)
      setPending(r); setCode(''); setWait(r.resendIn || 60); setNote(null)
    } catch (e2) { setErr(e2.message) } finally { setBusy(false) }
  }

  const verify = async (e?: any) => {
    e?.preventDefault(); setErr(null)
    if (code.length !== pending.digits) return setErr(`Enter the ${pending.digits} digits from the email.`)
    setBusy(true)
    try {
      await verifySignUp(pending.email, code)
      navigate(next || '/profile', { replace: true })
    } catch (e2) { setErr(e2.message); setCode('') } finally { setBusy(false) }
  }
  // the last digit typed sends the code
  useEffect(() => { if (pending && code.length === pending.digits && !busy) verify() }, [code])  // eslint-disable-line

  const resend = async () => {
    setErr(null); setNote(null)
    try {
      const r = await resendSignupCode(pending.email)
      setWait(r.resendIn || 60); setCode(''); setNote(`A new code was sent to ${pending.email}.`)
    } catch (e2) { setErr(e2.message) }
  }

  if (pending) {
    const mm = String(Math.floor(wait / 60)).padStart(2, '0'), ss = String(wait % 60).padStart(2, '0')
    return (
      <AuthLayout title="Verify your email" subtitle={`Step 2 of 2. Your account is created as soon as the code is confirmed.`}>
        <form className="form otp-form" onSubmit={verify} noValidate>
          <div className="otp-icon" aria-hidden="true"><Icon name="mail" size={28} /></div>
          <p className="otp-lead">Enter the {pending.digits}-digit code we sent to <b>{pending.email}</b>.
            It works for {pending.minutes} minutes.</p>
          <CodeBoxes digits={pending.digits} value={code} onChange={setCode} disabled={busy} />
          <p className="otp-resend">
            <span>Didn’t receive the code? Check your spam folder, or </span>
            {wait > 0
              ? <span className="muted">send a new one in <b className="otp-timer">{mm}:{ss}</b></span>
              : <button type="button" className="linkish" onClick={resend}>send a new code</button>}
          </p>
          {note && <p className="alert success">{note}</p>}
          {err && <p className="alert error">{err}</p>}
          <Button variant="primary" block disabled={busy || code.length !== pending.digits}>
            {busy ? 'Checking…' : <><Icon name="useradd" size={17} /> Verify and create account</>}</Button>
        </form>
        <p className="auth-switch">Wrong email? <button type="button" className="linkish"
          onClick={() => { setPending(null); setErr(null); setNote(null) }}>Go back and change it</button></p>
      </AuthLayout>
    )
  }

  return (
    <AuthLayout title="Create your account" subtitle="Free. Step 1 of 2: your details. We then email you a code to confirm your address.">
      <form className="form" onSubmit={submit} noValidate>
        <div className="form-row">
          <label>First name *<InputIcon icon="user" required value={f.firstName} onChange={upd('firstName')} autoComplete="given-name" /></label>
          <label>Last name *<InputIcon icon="user" required value={f.lastName} onChange={upd('lastName')} autoComplete="family-name" /></label>
        </div>
        <label>Email *<InputIcon icon="mail" type="email" required value={f.email} onChange={upd('email')} autoComplete="email" placeholder="you@example.com" /></label>
        <div className="form-row">
          <label>Phone number *<InputIcon icon="phone" type="tel" required value={f.phone} onChange={upd('phone')} autoComplete="tel" placeholder="+250 788 123 456" /></label>
          <label>Organisation<InputIcon icon="institution" value={f.organisation} onChange={upd('organisation')} autoComplete="organization" placeholder="University, company…" /></label>
        </div>
        <label>Password *<PasswordInput autoComplete="new-password" value={f.password} onChange={upd('password')} /></label>
        <p className="hint">8–64 characters with uppercase, lowercase, a number and a special character.</p>
        <label>Confirm password *<PasswordInput autoComplete="new-password" value={f.confirm} onChange={upd('confirm')} /></label>
        <label className="check-line"><input type="checkbox" checked={f.terms} onChange={upd('terms')} />
          <span>I agree to the <a href="#terms" onClick={(e) => { e.preventDefault(); setShowTerms(true) }}>terms of use</a> and to RSA storing my contact details to process data requests.</span></label>
        {err && <p className="alert error">{err}</p>}
        <Button variant="primary" block disabled={busy}>{busy ? 'Sending the code…' : <><Icon name="mail" size={17} /> Continue: email me a code</>}</Button>
      </form>
      <p className="auth-switch">Already have an account? <Link to={next ? `/signin?next=${encodeURIComponent(next)}` : '/signin'}>Sign in</Link></p>
      {showTerms && createPortal(<TermsModal onClose={() => setShowTerms(false)}
                                             onAccept={() => setF((x) => ({ ...x, terms: true }))} />, document.body)}
    </AuthLayout>
  )
}
