import { Link } from 'react-router-dom'
import Icon from './Icon'

export default function Footer() {
  const year = new Date().getFullYear()
  return (
    <footer className="site-footer">
      <svg className="footer-wave" viewBox="0 0 1440 120" preserveAspectRatio="none" aria-hidden="true">
        <path d="M0 60 C 360 10 720 110 1080 60 C 1260 35 1360 45 1440 55 L1440 0 L0 0 Z" />
      </svg>
      <div className="container footer-grid">
        <div className="footer-about">
          <div className="footer-brand">
            <span className="footer-logo"><img src={`${import.meta.env.BASE_URL}rsa-logo.png`} alt="RSA"
              onError={(e) => { e.currentTarget.style.display = 'none' }} /></span>
            <div><b>Rwanda Space Agency</b><span>Geospatial Data Portal</span></div>
          </div>
          <p>Empowering Rwanda through innovative space technology, geospatial data and satellite
             solutions for sustainable development and national progress.</p>
          <div className="socials">
            <a href="https://x.com/RwandaSpace" target="_blank" rel="noreferrer" aria-label="X"><Icon name="x" size={20} /></a>
            <a href="https://www.instagram.com/rwandaspaceagency" target="_blank" rel="noreferrer" aria-label="Instagram"><Icon name="instagram" size={22} /></a>
            <a href="https://www.youtube.com/@rwandaspaceagency" target="_blank" rel="noreferrer" aria-label="YouTube"><Icon name="youtube" size={22} /></a>
            <a href="https://www.linkedin.com/company/rwanda-space-agency" target="_blank" rel="noreferrer" aria-label="LinkedIn"><Icon name="linkedin" size={22} /></a>
          </div>
        </div>
        <div><h4 className="u-yellow">Quick links</h4>
          <ul><li><Link to="/">Home</Link></li><li><Link to="/datasets">Datasets</Link></li><li><Link to="/about">About us</Link></li></ul></div>
        <div><h4 className="u-green">Services</h4>
          <ul><li><Link to="/datasets">Data search</Link></li><li><Link to="/datasets?sort=downloads">Popular data</Link></li>
              <li><Link to="/profile?tab=access">Request a dataset</Link></li>
              <li><a href={`${import.meta.env.BASE_URL}docs/user-guide.pdf`} target="_blank" rel="noreferrer">How to use the portal</a>{' '}
                <a href={`${import.meta.env.BASE_URL}docs/user-guide.docx`} download title="Download the guide (Word)">(Word)</a></li></ul></div>
        <div><h4 className="u-orange">Account</h4>
          <ul><li><Link to="/signin">Sign in</Link></li><li><Link to="/signup">Sign up</Link></li>
              <li><Link to="/about#terms">Terms of use</Link></li></ul></div>
        <div><h4 className="u-blue">Contact</h4>
          <ul className="contact">
            <li><Icon name="pin" size={16} /> KG 17 Ave, Remera, Hallmark Center, 4th Floor, Kigali, Rwanda</li>
            <li><Icon name="mail" size={16} /> <a href="mailto:info@space.gov.rw">info@space.gov.rw</a></li>
            <li><Icon name="phone" size={16} /> <a href="tel:+250788319893">+250 788 319 893</a></li>
          </ul></div>
      </div>
      <div className="container footer-bottom">© {year} Rwanda Space Agency · Geospatial Data Portal. All rights reserved.</div>
    </footer>
  )
}
