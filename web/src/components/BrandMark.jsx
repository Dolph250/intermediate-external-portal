import { Link } from 'react-router-dom'

// RSA logo + portal name. The logo file is public/rsa-logo.png (copy it from the GeoHub portal).
export default function BrandMark({ light = false }) {
  return (
    <Link to="/" className={`brand ${light ? 'brand-light' : ''}`}>
      <img src={`${import.meta.env.BASE_URL}rsa-logo.png`} alt="Rwanda Space Agency"
           onError={(e) => { e.currentTarget.style.display = 'none' }} />
      <span>
        <b>Geospatial Data Portal</b>
        <small>Rwanda Space Agency</small>
      </span>
    </Link>
  )
}
