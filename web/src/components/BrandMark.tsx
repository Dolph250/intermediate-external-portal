import { Link } from 'react-router-dom'
import { useTheme } from '../context/ThemeContext'

// RSA logo + "Geospatial / Data Portal" (the logo already says Rwanda Space Agency).
// Light mode: public/rsa-logo.png; dark mode and on a blue panel (`light`): public/rsa-logo-dark.png,
// both transparent, so the logo never sits on a white tile.
export default function BrandMark({ light = false }: { light?: any; children?: any }) {
  const { dark } = useTheme()
  // ?v= changes when the files change, so browsers do not keep showing an older logo
  const file = `${dark || light ? 'rsa-logo-dark.png' : 'rsa-logo.png'}?v=3`
  return (
    <Link to="/" className={`brand ${light ? 'brand-light' : ''}`} aria-label="Geospatial Data Portal, home">
      <img src={`${import.meta.env.BASE_URL}${file}`} alt="Rwanda Space Agency"
           onError={(e) => { e.currentTarget.style.display = 'none' }} />
      <span className="brand-words">
        <b>Geospatial</b>
        <small>Data Portal</small>
      </span>
    </Link>
  )
}
