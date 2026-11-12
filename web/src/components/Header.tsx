import { useEffect, useState } from 'react'
import { NavLink, useLocation, useNavigate, useSearchParams } from 'react-router-dom'
import BrandMark from './BrandMark'
import AccountMenu from './AccountMenu'
import Icon from './Icon'
import RequestDataButton from './RequestData'
import { useTheme } from '../context/ThemeContext'

export default function Header({ themeCounts }: { themeCounts?: any; children?: any }) {
  const { dark, toggle } = useTheme()
  const [params] = useSearchParams()
  const [q, setQ] = useState(params.get('q') || '')
  const [menu, setMenu] = useState(false)
  const navigate = useNavigate()
  const location = useLocation()

  useEffect(() => setMenu(false), [location.pathname])

  const search = (e) => {
    e.preventDefault()
    navigate(`/datasets${q.trim() ? `?q=${encodeURIComponent(q.trim())}` : ''}`)
  }

  return (
    <header className="site-header">
      <div className="container header-row">
        <BrandMark />

        <form className="searchbar" onSubmit={search} role="search">
          <input type="search" value={q} onChange={(e) => setQ(e.target.value)}
                 placeholder="Search geospatial datasets…" aria-label="Search datasets" />
          <button type="submit"><Icon name="search" size={18} /><span>Search</span></button>
        </form>

        <button type="button" className="header-burger" onClick={() => setMenu((m) => !m)}
                aria-label="Menu" aria-expanded={menu}><Icon name="menu" size={22} /></button>

        <nav className={`header-nav ${menu ? 'open' : ''}`}>
          <NavLink to="/" end className="nav-link"><Icon name="home" size={17} /> Home</NavLink>
          <NavLink to="/datasets" className="nav-link"><Icon name="layers" size={17} /> Datasets</NavLink>
          {/* Same form as the home page button; signed out: sign in first, then it opens */}
          <RequestDataButton className="nav-link nav-btn" openKey="nav"><Icon name="send" size={17} /> Request data</RequestDataButton>
          <NavLink to="/about" className="nav-link"><Icon name="info" size={17} /> About</NavLink>
          <button type="button" className="icon-btn" onClick={toggle}
                  title={dark ? 'Light mode' : 'Dark mode'} aria-label={dark ? 'Light mode' : 'Dark mode'}>
            <Icon name={dark ? 'sun' : 'moon'} size={18} />
          </button>
          <AccountMenu />
        </nav>
      </div>
    </header>
  )
}
