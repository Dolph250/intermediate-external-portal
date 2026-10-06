import { Link } from 'react-router-dom'
import Icon from '../components/Icon'
import { useCatalogue } from '../context/CatalogueContext'
import { fmtNumber } from '../services/format'

export default function AboutPage() {
  const { stats, datasets } = useCatalogue()
  return (
    <>
      <section className="about-hero">
        <div className="container about-hero-grid">
          <div>
            <h1>About our Geospatial Data Portal</h1>
            <p className="lead">Your gateway to Rwanda's geospatial data</p>
            <p>The portal gives researchers, developers, planners and businesses access to high-quality
               geospatial datasets for Rwanda, catalogued, described and quality-checked by the Rwanda Space Agency.</p>
          </div>
          <div className="about-stat">
            <span className="about-stat-icon"><Icon name="layers" size={40} /></span>
            <b>{fmtNumber(stats?.datasets ?? datasets.length)}+</b>
            <span>Datasets available for download and analysis</span>
          </div>
        </div>
      </section>
      <section className="container mv-grid">
        <article className="mv mission"><h2><Icon name="satellite" size={28} /> Our mission</h2>
          <p>To make trusted space and geospatial information easy to find, understand and use for Rwanda's sustainable development.</p></article>
        <article className="mv vision"><h2><Icon name="eye" size={28} /> Our vision</h2>
          <p>Every decision about land, infrastructure and services in Rwanda informed by accurate, open geospatial data.</p></article>
      </section>
      <section className="container how">
        <h2 className="section-title"><i /> How it works</h2>
        <ol className="steps">
          <li><b>Find</b><span>Search the catalogue, read descriptions and column details, and preview sample rows.</span></li>
          <li><b>Request</b><span>Create a free account and tell us how you'll use the data.</span></li>
          <li><b>Get approved</b><span>An RSA data steward reviews the request; you receive an email.</span></li>
          <li><b>Use</b><span>Your personal token works from Python, R, Jupyter, Excel or any HTTP client.</span></li>
        </ol>
      </section>
      <section className="container terms" id="terms">
        <h2 className="section-title"><i /> Terms of use</h2>
        <ul>
          <li>Data is provided for the purpose stated in your request. Cite “Rwanda Space Agency” as the source.</li>
          <li>Do not redistribute restricted data or share your personal token.</li>
          <li>Access may be revoked if a token is misused. Every call is logged.</li>
          <li>Your name, email, phone and organisation are stored only to process and audit data requests.</li>
        </ul>
        <Link to="/datasets" className="btn btn-primary">Start exploring <Icon name="arrow" size={16} /></Link>
      </section>
    </>
  )
}
