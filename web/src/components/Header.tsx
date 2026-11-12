import { useEffect, useState } from 'react'
import { NavLink, useLocation } from 'react-router-dom'
import BrandMark from './BrandMark'
import AccountMenu from './AccountMenu'
import Icon from './Icon'
import RequestDataButton from './RequestData'

export default function Header({ themeCounts }: { themeCounts?: any; children?: any }) {
  const [menu, setMenu] = useState(false)
  const location = useLocation()

  useEffect(() => setMenu(false), [location.pathname])

  return (
    <header className="site-header">
      <div className="container header-row">
        <BrandMark />

        {/* no search here: datasets are searched on the catalogue page, next to the sector filter */}

        <button type="button" className="header-burger" onClick={() => setMenu((m) => !m)}
                aria-label="Menu" aria-expanded={menu}><Icon name="menu" size={22} /></button>

        <nav className={`header-nav ${menu ? 'open' : ''}`}>
          <NavLink to="/" end className="nav-link"><Icon name="home" size={17} /> Home</NavLink>
          <NavLink to="/datasets" className="nav-link"><Icon name="layers" size={17} /> Datasets</NavLink>
          {/* Same form as the home page button; signed out: sign in first, then it opens */}
          <RequestDataButton className="nav-link nav-btn" openKey="nav"><Icon name="send" size={17} /> Request data</RequestDataButton>
          <NavLink to="/about" className="nav-link"><Icon name="info" size={17} /> About</NavLink>
          <AccountMenu />
        </nav>
      </div>
    </header>
  )
}
