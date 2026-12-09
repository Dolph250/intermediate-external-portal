import { useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import Icon from './Icon'
import { THEMES } from '../constants/themes'

// "Browse data ▾": jump to the datasets list filtered by theme or sorted.
export default function ThemeMenu({ counts = {} }: { counts?: any; children?: any }) {
  const [open, setOpen] = useState(false)
  const box = useRef(null)
  const navigate = useNavigate()

  useEffect(() => {
    if (!open) return
    const away = (e) => { if (!box.current?.contains(e.target)) setOpen(false) }
    const esc = (e) => e.key === 'Escape' && setOpen(false)
    document.addEventListener('mousedown', away); document.addEventListener('keydown', esc)
    return () => { document.removeEventListener('mousedown', away); document.removeEventListener('keydown', esc) }
  }, [open])

  const go = (params) => { setOpen(false); navigate(`/datasets?${new URLSearchParams(params)}`) }

  return (
    <div className="thememenu" ref={box}>
      <button type="button" className="nav-pill" onClick={() => setOpen((o) => !o)} aria-expanded={open}>
        <Icon name="grid" size={16} /> Browse data <Icon name="chevron" size={16} />
      </button>
      {open && (
        <div className="thememenu-panel" role="menu">
          <p className="thememenu-head">Sort</p>
          <button role="menuitem" onClick={() => go({ sort: 'newest' })}>Newest first</button>
          <button role="menuitem" onClick={() => go({ sort: 'popular' })}>Most viewed</button>
          <button role="menuitem" onClick={() => go({ sort: 'downloads' })}>Most downloaded</button>
          <button role="menuitem" onClick={() => go({ sort: 'name' })}>Name A–Z</button>
          <p className="thememenu-head">Themes</p>
          {/* themes with published datasets only (all of them while the counts are loading) */}
          {Object.entries(THEMES).filter(([key]) => !Object.keys(counts).length || counts[key]).map(([key, t]) => (
            <button key={key} role="menuitem" onClick={() => go({ theme: key })}>
              <i style={{ background: t.color }} />{t.label}
              {counts[key] != null && <em>{counts[key]}</em>}
            </button>
          ))}
        </div>
      )}
    </div>
  )
}
