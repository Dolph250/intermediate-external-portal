import { useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import InputIcon from '../components/InputIcon'
import AuthLayout from './AuthLayout'
import PasswordInput from '../components/PasswordInput'
import Icon from '../components/Icon'
import { useAuth } from '../context/AuthContext'

export default function SignInPage() {
  const { signIn } = useAuth()
  const [params] = useSearchParams()
  const navigate = useNavigate()
  const next = params.get('next')
  const [f, setF] = useState({ email: '', password: '' })
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState(null)

  const submit = async (e) => {
    e.preventDefault(); setErr(null); setBusy(true)
    try { await signIn(f.email, f.password); navigate(next || '/', { replace: true }) }
    catch (e2) { setErr(e2.message) } finally { setBusy(false) }
  }
  return (
    <AuthLayout title="Sign in to your account" subtitle="Request datasets, follow your requests and see your access tokens.">
      {params.get('reason') === 'share' && <p className="alert info">Sign in to share this dataset. No account yet? Create one below, it's free.</p>}
      {params.get('reason') === 'request' && <p className="alert info">Sign in to request data. No account yet? Create one below, it's free; the request form opens right after.</p>}
      {params.get('reset') === '1' && <p className="alert success">Your password was changed. Sign in with your new password.</p>}
      <form className="form" onSubmit={submit}>
        <label>Email<InputIcon icon="mail" type="email" autoComplete="email" required value={f.email} onChange={(e) => setF({ ...f, email: e.target.value })} placeholder="you@example.com" /></label>
        <label>Password<PasswordInput autoComplete="current-password" value={f.password} onChange={(e) => setF({ ...f, password: e.target.value })} /></label>
        <p className="auth-forgot"><Link to={`/forgot-password${f.email ? `?email=${encodeURIComponent(f.email)}` : ''}`}>Forgot password?</Link></p>
        {err && <p className="alert error">{err}</p>}
        <button className="btn btn-primary btn-block" disabled={busy}>{busy ? 'Signing in…' : <><Icon name="login" size={17} /> Sign in</>}</button>
      </form>
      <p className="auth-switch">No account yet? <Link to={next ? `/signup?next=${encodeURIComponent(next)}` : '/signup'}>Create one</Link></p>
    </AuthLayout>
  )
}
