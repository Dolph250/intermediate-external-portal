import { useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import AuthLayout from './AuthLayout'
import PasswordInput from '../components/PasswordInput'
import { useAuth } from '../context/AuthContext'

export default function SignInPage() {
  const { signIn } = useAuth()
  const [params] = useSearchParams()
  const navigate = useNavigate()
  const [f, setF] = useState({ email: '', password: '' })
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState(null)

  const submit = async (e) => {
    e.preventDefault(); setErr(null); setBusy(true)
    try { await signIn(f.email, f.password); navigate(params.get('next') || '/profile', { replace: true }) }
    catch (e2) { setErr(e2.message) } finally { setBusy(false) }
  }
  return (
    <AuthLayout title="Welcome back" subtitle="Sign in to request datasets and see your access tokens.">
      <form className="form" onSubmit={submit}>
        <label>Email<input type="email" autoComplete="email" required value={f.email} onChange={(e) => setF({ ...f, email: e.target.value })} placeholder="you@example.com" /></label>
        <label>Password<PasswordInput autoComplete="current-password" value={f.password} onChange={(e) => setF({ ...f, password: e.target.value })} /></label>
        {err && <p className="alert error">{err}</p>}
        <button className="btn btn-primary btn-block" disabled={busy}>{busy ? 'Signing in…' : 'Sign in'}</button>
      </form>
      <p className="auth-switch">No account yet? <Link to={params.get('next') ? `/signup?next=${encodeURIComponent(params.get('next'))}` : '/signup'}>Create one</Link></p>
    </AuthLayout>
  )
}
