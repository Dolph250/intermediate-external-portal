import { Link } from 'react-router-dom'
import BrandMark from '../components/BrandMark'
import Icon from '../components/Icon'

// Sign-in / sign-up: a blue RSA panel on the left (logo without a tile, what the account gives you),
// the form on a plain page on the right. Below 900 px the panel is hidden and the logo sits above
// the form, so the form gets the whole width on phones.
export default function AuthLayout({ title, subtitle, children }: { title?: any; subtitle?: any; children?: any }) {
  return (
    <div className="auth-page">
      <aside className="auth-side">
        <div className="auth-side-inner">
          <BrandMark light />
          <div className="auth-pitch">
            <h2>Trusted geospatial data <span>for Rwanda.</span></h2>
            <ul className="auth-points">
              <li><span><Icon name="search" size={18} /></span>Search, preview and download every published dataset</li>
              <li><span><Icon name="filelock" size={18} /></span>Request datasets that are not yet published on the portal</li>
              <li><span><Icon name="api" size={18} /></span>Use your token from Python, R, Jupyter or Excel</li>
            </ul>
            <div className="auth-cards" aria-hidden="true">
              <div className="auth-mini"><i><Icon name="check" size={18} /></i><div><b>Access approved</b><span>Data request · by email</span></div></div>
              <div className="auth-mini auth-mini-2"><i><Icon name="download" size={18} /></i><div><b>Dataset downloaded</b><span>GeoJSON · CSV · Shapefile</span></div></div>
            </div>
          </div>
          <p className="auth-foot"><Icon name="satellite" size={15} /> Rwanda Space Agency · Geospatial Data Portal</p>
        </div>
      </aside>
      <section className="auth-main">
        <Link to="/" className="btn btn-outline auth-back"><Icon name="back" size={16} /> Back to website</Link>
        <div className="auth-card">
          <div className="auth-card-brand"><BrandMark /></div>
          <h1>{title}</h1>
          {subtitle && <p className="muted">{subtitle}</p>}
          {children}
        </div>
        <p className="auth-legal">© {new Date().getFullYear()} Rwanda Space Agency · <Link to="/about#terms">Terms and conditions</Link></p>
      </section>
    </div>
  )
}
