import { useEffect, useRef, useState } from 'react'
import Icon from './Icon'

// Three-dots menu on a dataset card. Clicks inside never open the card itself.
export default function CardMenu({ items, label }: { items?: any; label?: any; children?: any }) {
  const [open, setOpen] = useState(false)
  const box = useRef(null)
  useEffect(() => {
    if (!open) return
    const away = (e) => { if (!box.current?.contains(e.target)) setOpen(false) }
    const esc = (e) => e.key === 'Escape' && setOpen(false)
    document.addEventListener('mousedown', away); document.addEventListener('keydown', esc)
    return () => { document.removeEventListener('mousedown', away); document.removeEventListener('keydown', esc) }
  }, [open])
  const stop = (e) => { e.stopPropagation(); e.preventDefault() }
  return (
    <div className="card-menu" ref={box} onClick={stop}>
      <button type="button" className="card-dots" aria-label={label} aria-expanded={open}
              onClick={(e) => { stop(e); setOpen((o) => !o) }}><Icon name="dots" size={22} /></button>
      {open && (
        <div className="card-menu-panel" role="menu">
          {items.filter(Boolean).map((it) => (
            <button key={it.label} role="menuitem" disabled={it.disabled} title={it.hint}
                    onClick={(e) => { stop(e); setOpen(false); it.run() }}>
              <Icon name={it.icon} size={16} />{it.label}</button>
          ))}
        </div>
      )}
    </div>
  )
}
