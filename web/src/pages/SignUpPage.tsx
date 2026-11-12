import { useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import AuthLayout from './AuthLayout'
import PasswordInput from '../components/PasswordInput'
import Icon from '../components/Icon'
import InputIcon from '../components/InputIcon'
import { useAuth } from '../context/AuthContext'

export const passwordIsValid = (p) =>
  p.length >= 8 && p.length <= 64 && /[A-Z]/.test(p) && /[a-z]/.test(p) && /\d/.test(p) && /[^A-Za-z0-9]/.test(p)
const phoneIsValid = (p) => /^\+?\d{9,15}$/.test(p.replace(/[\s-]/g, ''))

export default function SignUpPage() {
  const { signUp } = useAuth()
  const navigate = useNavigate()
  // ?next= brings people back to where they were (e.g. a dataset's Download sub-tab)
  const [params] = useSearchParams()
  const next = params.get('next')
  const [f, setF] = useState({ firstName: '', lastName: '', email: '', phone: '+250 ', organisation: '', password: '', confirm: '', terms: false })
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState(null)
  const upd = (k) => (e) => setF({ ...f, [k]: e.target.type === 'checkbox' ? e.target.checked : e.target.value })

  const submit = async (e) => {
    e.preventDefault(); setErr(null)
    if (!phoneIsValid(f.phone)) return setErr('Enter a valid phone number, e.g. +250 788 123 456.')
    if (!passwordIsValid(f.password)) return setErr('Use 8–64 characters with an uppercase letter, a lowercase letter, a number and a special character.')
    if (f.password !== f.confirm) return setErr('The two passwords don’t match.')
    if (!f.terms) return setErr('Please accept the terms of use.')
    setBusy(true)
    try {
      const { confirm, terms, ...form } = f
      await signUp(form)
      navigate(next || '/profile', { replace: true })
    } catch (e2) { setErr(e2.message) } finally { setBusy(false) }
  }

  return (
    <AuthLayout title="Create your account" subtitle="Free. You can request datasets as soon as your account is created.">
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
          <span>I agree to the <Link to="/about#terms">terms of use</Link> and to RSA storing my contact details to process data requests.</span></label>
        {err && <p className="alert error">{err}</p>}
        <button className="btn btn-primary btn-block" disabled={busy}>{busy ? 'Creating account…' : <><Icon name="useradd" size={17} /> Create account</>}</button>
      </form>
      <p className="auth-switch">Already have an account? <Link to={next ? `/signin?next=${encodeURIComponent(next)}` : '/signin'}>Sign in</Link></p>
    </AuthLayout>
  )
}
