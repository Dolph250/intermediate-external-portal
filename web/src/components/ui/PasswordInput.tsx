import { useState } from 'react'
import Icon from '../Icon'

export default function PasswordInput(props) {
  const [show, setShow] = useState(false)
  return (
    <span className="pw-wrap in-ic">
      <Icon name="key" size={18} />
      <input type={show ? 'text' : 'password'} required {...props} />
      <button type="button" onClick={() => setShow((s) => !s)} aria-label={show ? 'Hide password' : 'Show password'}>
        <Icon name="eye" size={18} /></button>
    </span>
  )
}
