import { Link } from 'react-router-dom'
import { useTheme } from '../context/ThemeContext'

// RSA logo + portal name. Light mode: public/rsa-logo.png; dark mode: public/rsa-logo-dark.png.
// `light` = on a coloured panel (sign-in page), where the logo sits on a white tile.
export default function BrandMark({ light = false }: { light?: any; children?: any }) {
  const { dark } = useTheme()
  // ?v= changes when the files change, so browsers do not keep showing an older logo
  const file = `${dark && !light ? 'rsa-logo-dark.png' : 'rsa-logo.png'}?v=3`
  return (
    <Link to="/" className={`brand ${light ? 'brand-light' : ''}`}>
      <img src={`${import.meta.env.BASE_URL}${file}`} alt="Rwanda Space Agency"
           onError={(e) => { e.currentTarget.style.display = 'none' }} />
      <span>
        <b>Geospatial Data Portal</b>
        <small>Rwanda Space Agency</small>
      </span>
    </Link>
  )
}
