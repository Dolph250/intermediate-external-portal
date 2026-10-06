import BrandMark from '../components/BrandMark'

// Two-column sign-in / sign-up layout (blue RSA panel + form card).
export default function AuthLayout({ title, subtitle, children }) {
  return (
    <div className="auth-page">
      <aside className="auth-side">
        <BrandMark light />
        <p className="auth-kicker">Explore. Connect. Understand.</p>
        <h2>Trusted geospatial data for Rwanda</h2>
        <p>Infrastructure, boundaries, transport, water and services, documented by the Rwanda Space Agency and ready for your research, planning or product.</p>
        <ul>
          <li>Search and preview every published dataset</li>
          <li>Request access in a minute; get an email when approved</li>
          <li>Use your token from Python, R, Jupyter or Excel</li>
        </ul>
      </aside>
      <section className="auth-main">
        <div className="auth-card">
          <h1>{title}</h1>
          {subtitle && <p className="muted">{subtitle}</p>}
          {children}
        </div>
      </section>
    </div>
  )
}
