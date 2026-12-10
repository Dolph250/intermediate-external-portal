import { useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import InputIcon from '../components/ui/InputIcon'
import AuthLayout from './AuthLayout'
import { forgotPassword } from '../services/api'
import Button, { buttonClass } from '../components/ui/Button'

// Step 1 of a password reset: the visitor gives the email they signed up with and gets
// a link by email. The answer is the same whether or not the account exists.
export default function ForgotPasswordPage() {
  const [params] = useSearchParams()
  const [email, setEmail] = useState(params.get('email') || '')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState(null)
  const [done, setDone] = useState(null)

  const submit = async (e) => {
    e.preventDefault(); setErr(null)
    if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(email.trim())) return setErr('Enter the email you used to sign up.')
    setBusy(true)
    try { setDone(await forgotPassword(email.trim().toLowerCase())) }
    catch (e2) { setErr(e2.message) } finally { setBusy(false) }
  }

  return (
    <AuthLayout title="Forgot your password?" subtitle="Enter the email you used to sign up. We’ll send you a link to set a new password.">
      {done ? (
        <div className="form">
          <p className="alert success">{done.message} Open it within {done.minutes || 60} minutes.
            If it doesn’t arrive, check your spam folder.</p>
          <Link to="/signin" className={buttonClass({ variant: 'primary', block: true })}>Back to sign in</Link>
          <Button type="button" variant="outline" block onClick={() => setDone(null)}>Send it again</Button>
        </div>
      ) : (
        <form className="form" onSubmit={submit} noValidate>
          <label>Email<InputIcon icon="mail" type="email" autoComplete="email" required autoFocus value={email}
                             onChange={(e) => setEmail(e.target.value)} placeholder="you@example.com" /></label>
          {err && <p className="alert error">{err}</p>}
          <Button variant="primary" block disabled={busy}>{busy ? 'Sending…' : 'Send reset link'}</Button>
        </form>
      )}
      <p className="auth-switch">Remembered it? <Link to="/signin">Back to sign in</Link></p>
    </AuthLayout>
  )
}
