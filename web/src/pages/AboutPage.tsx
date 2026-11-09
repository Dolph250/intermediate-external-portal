import { Link } from 'react-router-dom'
import Icon from '../components/Icon'
import { useCatalogue } from '../context/CatalogueContext'
import { fmtNumber } from '../services/format'

const SLIDES = `${import.meta.env.BASE_URL}slides`
// Cards like the internal dashboard's: a brand gradient over a faint satellite photo (styles: .sat-card)
const satBg = { ['--sat-photo' as any]: `url(${SLIDES}/satellite-card.jpg)` }

export default function AboutPage() {
  const { stats, datasets, themeCounts } = useCatalogue()
  const themes = Object.keys(themeCounts || {}).length
  return (
    <>
      <section className="about-hero" style={{ ['--hero-photo' as any]: `url(${SLIDES}/hero.jpg)` }}>
        <div className="container about-hero-grid">
          <div>
            <h1>About our Geospatial Data Portal</h1>
            <p className="lead">Your gateway to Rwanda's geospatial data</p>
            <p>The portal provides researchers, developers, planners, policymakers and businesses with access to
               high-quality geospatial datasets for Rwanda.</p>
            <p>It brings fragmented geospatial datasets together in one searchable platform. Whether you are an urban
               planner, an environmental researcher, a policymaker or a business developer, the platform provides access
               to geospatial information to support informed decision-making.</p>
          </div>
          <div className="about-stats">
            <div className="about-stat">
              <span className="about-stat-icon"><Icon name="layers" size={34} /></span>
              <b>{fmtNumber(stats?.datasets ?? datasets.length)}</b>
              <span>Datasets available for download and analysis</span>
            </div>
            {themes > 0 && <div className="about-stat small">
              <b>{themes}</b><span>Themes, from electricity and telecom to water and imagery</span>
            </div>}
          </div>
        </div>
      </section>
      <section className="container mv-grid">
        <article className="mv mission sat-card t-sky" style={satBg}><h2><Icon name="satellite" size={28} /> Our mission</h2>
          <p>To develop Rwanda's space sector to drive socio-economic development.</p></article>
        <article className="mv vision sat-card t-green" style={satBg}><h2><Icon name="eye" size={28} /> Our vision</h2>
          <p>Decisions across every sector in Rwanda informed by accurate, accessible geospatial data.</p></article>
      </section>
      <section className="container how">
        <h2 className="section-title"><i /> How it works</h2>
        <ol className="steps">
          <li className="sat-card t-sky" style={satBg}><b>Find</b><span>Search the catalogue, read descriptions and column details, and preview sample rows.</span></li>
          <li className="sat-card t-orange" style={satBg}><b>Request</b><span>Create a free account and tell us how you'll use the data.</span></li>
          <li className="sat-card t-green" style={satBg}><b>Get approved</b><span>An RSA data steward reviews the request; you receive an email.</span></li>
          <li className="sat-card t-yellow" style={satBg}><b>Use</b><span>Your personal token works from Python, R, Jupyter, Excel or any HTTP client.</span></li>
        </ol>
      </section>
      <section className="container terms" id="terms">
        <h2 className="section-title"><i /> Terms of use and data disclaimer</h2>
        <h3>Data ownership</h3>
        <ul>
          <li>Each dataset remains the property of the institution that produced it (the data owner named on the
              dataset page). The Rwanda Space Agency catalogues and shares it on the owner's behalf.</li>
          <li>Cite the data owner and “Rwanda Space Agency, Geospatial Data Portal” as the source in any product,
              publication or service that uses the data.</li>
        </ul>
        <h3>Access and use</h3>
        <ul>
          <li>Data is provided for the purpose stated in your request and under the licence or terms shown on the
              dataset page. Commercial use needs that use to be stated and approved.</li>
          <li>Restricted datasets are shared only with approved users. Do not redistribute them, and do not share
              your personal token: it works only for the datasets and the period it was issued for.</li>
          <li>Access may be suspended or revoked if the terms are not respected. Every download and API call is logged.</li>
          <li>Your name, email, phone and organisation are stored only to process and audit data requests.</li>
        </ul>
        <h3>Limitations of data and analyses</h3>
        <ul>
          <li>Datasets are provided “as is”. They reflect the source and date shown in their metadata and may be
              incomplete, out of date or contain errors; check the metadata before relying on them.</li>
          <li><b>Insights, statistics, maps and other analytical outputs produced from these datasets, on this portal or
              elsewhere, are not official figures</b> unless they have been validated against the latest authoritative
              data by the relevant data-owning institution.</li>
          <li>The Rwanda Space Agency and the data owners are not liable for decisions or losses resulting from the
              use of the data or of analyses derived from it.</li>
          <li>Found an error? Write to <a href="mailto:info@space.gov.rw">info@space.gov.rw</a> with the dataset name.</li>
        </ul>
        <Link to="/datasets" className="btn btn-primary">Start exploring <Icon name="arrow" size={16} /></Link>
      </section>
    </>
  )
}
