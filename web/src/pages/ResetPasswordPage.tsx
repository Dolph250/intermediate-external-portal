import { useEffect, useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import AuthLayout from './AuthLayout'
import PasswordInput from '../components/ui/PasswordInput'
import { passwordIsValid } from './SignUpPage'
import { checkResetLink, resetPassword } from '../services/api'
import { useAuth } from '../context/AuthContext'
import Button, { buttonClass } from '../components/ui/Button'

// Step 2: opened from the email link (?token=...). The link is checked first. After
// saving, any sign-in kept in this browser is cleared and the visitor lands on an empty
// Sign in form: they type their email and new password themselves.
export default function ResetPasswordPage() {
  const { signOut } = useAuth()
  const [params] = useSearchParams()
  const navigate = useNavigate()
  const token = params.get('token') || ''
  const [link, setLink] = useState(null)
  const [f, setF] = useState({ password: '', confirm: '' })
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState(null)

  useEffect(() => {
    if (!token) { setLink({ valid: false }); return }
    checkResetLink(token).then(setLink).catch(() => setLink({ valid: false }))
  }, [token])

  const submit = async (e) => {
    e.preventDefault(); setErr(null)
    if (!passwordIsValid(f.password)) return setErr('Use 8–64 characters with an uppercase letter, a lowercase letter, a number and a special character.')
    if (f.password !== f.confirm) return setErr('The two passwords don’t match.')
    setBusy(true)
    try {
      await resetPassword(token, f.password)
      signOut()
      navigate('/signin?reset=1', { replace: true })
    } catch (e2) { setErr(e2.message); setBusy(false) }
  }

  if (!link) return <AuthLayout title="Set a new password" subtitle="Checking your link…" />
  if (!link.valid) {
    return (
      <AuthLayout title="This link no longer works" subtitle="Reset links work once, for 60 minutes.">
        <p className="alert error">The link has expired or was already used.</p>
        <Link to="/forgot-password" className={buttonClass({ variant: 'primary', block: true })}>Send me a new link</Link>
        <p className="auth-switch"><Link to="/signin">Back to sign in</Link></p>
      </AuthLayout>
    )
  }
  return (
    <AuthLayout title="Set a new password" subtitle={`For ${link.email}. You will be signed out on other devices.`}>
      <form className="form" onSubmit={submit} noValidate>
        <label>New password<PasswordInput autoComplete="new-password" autoFocus value={f.password}
               onChange={(e) => setF({ ...f, password: e.target.value })} /></label>
        <p className="hint">8–64 characters with an uppercase letter, a lowercase letter, a number and a special character.</p>
        <label>Confirm new password<PasswordInput autoComplete="new-password" value={f.confirm}
               onChange={(e) => setF({ ...f, confirm: e.target.value })} /></label>
        {err && <p className="alert error">{err}</p>}
        <Button variant="primary" block disabled={busy}>{busy ? 'Saving…' : 'Save new password'}</Button>
      </form>
      <p className="auth-switch"><Link to="/signin">Back to sign in</Link></p>
    </AuthLayout>
  )
}
