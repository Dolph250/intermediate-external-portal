import { useState } from 'react'
import { createPortal } from 'react-dom'
import { Link, useLocation, useNavigate } from 'react-router-dom'
import BrandMark from '../components/BrandMark'
import Icon from '../components/Icon'
import { TermsModal } from '../components/TermsOfUse'
import Button from '../components/ui/Button'

// Sign-in / sign-up: a blue RSA panel on the left (logo without a tile, what the account gives you),
// the form on a plain page on the right. Below 900 px the panel is hidden and the logo sits above
// the form, so the form gets the whole width on phones.
export default function AuthLayout({ title, subtitle, children }: { title?: any; subtitle?: any; children?: any }) {
  const navigate = useNavigate()
  const { key } = useLocation()
  const [terms, setTerms] = useState(false)
  // Back: the screen the visitor came from (sign-in, a dataset, the request form...); home only when
  // this page was opened directly (no earlier page of the portal in this tab).
  const back = () => (key !== 'default' ? navigate(-1) : navigate('/'))
  return (
    <div className="auth-page">
      <aside className="auth-side">
        <div className="auth-side-inner">
          <BrandMark light />
          <div className="auth-pitch">
            <h2>Trusted geospatial data <span>for Rwanda.</span></h2>
            <ul className="auth-points">
              <li><span><Icon name="search" size={18} /></span><div>Search, preview and download every published <b>geospatial dataset</b></div></li>
              <li><span><Icon name="filelock" size={18} /></span>Request datasets that are not yet published on the portal</li>
              <li><span><Icon name="api" size={18} /></span>Use your token from Python, R, Jupyter or Excel</li>
            </ul>
          </div>
          <p className="auth-foot"><Icon name="satellite" size={15} /> Rwanda Space Agency · Geospatial Data Portal</p>
        </div>
      </aside>
      <section className="auth-main">
        <Button type="button" variant="outline" className="auth-back" onClick={back}><Icon name="back" size={16} /> Back</Button>
        <div className="auth-card">
          <div className="auth-card-brand"><BrandMark /></div>
          <h1>{title}</h1>
          {subtitle && <p className="muted">{subtitle}</p>}
          {children}
        </div>
        <p className="auth-legal">© {new Date().getFullYear()} Rwanda Space Agency · <a href="#terms" onClick={(e) => { e.preventDefault(); setTerms(true) }}>Terms and conditions</a></p>
        {terms && createPortal(<TermsModal onClose={() => setTerms(false)} />, document.body)}
      </section>
    </div>
  )
}
