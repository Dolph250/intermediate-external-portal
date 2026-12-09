import { useEffect, useRef, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { useAuth } from '../context/AuthContext'
import Icon from './Icon'
import { buttonClass } from './ui/Button'

export default function AccountMenu() {
  const { user, signOut } = useAuth()
  const [open, setOpen] = useState(false)
  const box = useRef(null)
  const navigate = useNavigate()

  useEffect(() => {
    if (!open) return
    const away = (e) => { if (!box.current?.contains(e.target)) setOpen(false) }
    document.addEventListener('mousedown', away)
    return () => document.removeEventListener('mousedown', away)
  }, [open])

  if (!user) {
    return (
      // One button: the sign-in page links to "Create an account" for new visitors.
      <div className="auth-buttons">
        <Link to="/signin" className={buttonClass({ variant: 'primary' })}><Icon name="login" size={16} /> Sign in</Link>
      </div>
    )
  }
  const initial = (user.firstName || user.email || '?').charAt(0).toUpperCase()
  return (
    <div className="account" ref={box}>
      <button type="button" className="account-trigger" onClick={() => setOpen((o) => !o)} aria-expanded={open}>
        <span className="avatar">{initial}</span>
        <span className="account-name">{user.firstName}</span>
        <Icon name="chevron" size={16} />
      </button>
      {open && (
        <div className="account-panel" role="menu">
          <div className="account-head"><b>{user.name}</b><span>{user.email}</span></div>
          <button role="menuitem" onClick={() => { setOpen(false); navigate('/profile') }}>My profile</button>
          <button role="menuitem" onClick={() => { setOpen(false); navigate('/profile?tab=access') }}>My data access</button>
          <button role="menuitem" onClick={() => { setOpen(false); navigate('/profile?tab=password') }}>Change password</button>
          <button role="menuitem" className="danger" onClick={() => { setOpen(false); signOut(); navigate('/') }}>Sign out</button>
        </div>
      )}
    </div>
  )
}
