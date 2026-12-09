import { useMemo } from 'react'
import { Link } from 'react-router-dom'
import Icon from '../components/Icon'
import RequestDataButton from '../components/RequestData'
import { useCatalogue } from '../context/CatalogueContext'
import { fmtNumber } from '../services/format'
import { THEMES } from '../constants/themes'
import { themeKey } from '../utils/themes'
import { TermsContent } from '../components/TermsOfUse'
import { buttonClass } from '../components/ui/Button'

const SLIDES = `${import.meta.env.BASE_URL}slides`
// blue cards over a faint satellite photo (styles: .sat-card), one colour for all
const satBg = { ['--sat-photo' as any]: `url(${SLIDES}/satellite-card.jpg)` }

const AUDIENCES = [
  ['search', 'Researchers', 'Evidence for studies on land, water, climate, health and the economy.'],
  ['api', 'Developers', 'Clean datasets and an API for maps, apps and analyses.'],
  ['zoning', 'Planners', 'Infrastructure, land use and services for district and urban planning.'],
  ['institution', 'Policymakers', 'Facts by sector and area to target and follow up public decisions.'],
  ['factory', 'Businesses', 'Location data to plan investments, networks and services.'],
]

export default function AboutPage() {
  const { stats, datasets, themeCounts } = useCatalogue()
  const sectors = useMemo(() => {
    const n: Record<string, number> = {}
    Object.entries(themeCounts || {}).forEach(([k, v]) => { const key = themeKey(k); n[key] = (n[key] || 0) + Number(v) })
    return Object.entries(THEMES).filter(([k]) => k !== 'Other' && n[k]).map(([k, t]) => ({ key: k, ...t, n: n[k] }))
      .sort((a, b) => b.n - a.n)
  }, [themeCounts])
  const sources = useMemo(() => new Set(datasets.map((d) => d.provider || d.source).filter(Boolean)).size, [datasets])

  return (
    <div className="about">
      <section className="about-hero" style={{ ['--hero-photo' as any]: `url(${SLIDES}/hero.jpg)` }}>
        <div className="container about-hero-grid">
          <div>
            <p className="about-kicker">About the portal</p>
            <h1>Your gateway to Rwanda's geospatial data</h1>
            <p>The Geospatial Data Portal of the Rwanda Space Agency provides researchers, developers, planners,
               policymakers and businesses with access to high-quality geospatial datasets for Rwanda.</p>
            <p>It brings fragmented geospatial datasets together in one searchable platform. Whether you are an urban
               planner, an environmental researcher, a policymaker or a business developer, the platform provides access
               to geospatial information to support informed decision-making.</p>
          </div>
          <div className="about-stats">
            <div className="about-stat"><Icon name="database" size={24} />
              <b>{fmtNumber(stats?.datasets ?? datasets.length)}</b><span>Published datasets</span></div>
            <div className="about-stat"><Icon name="grid" size={24} />
              <b>{sectors.length}</b><span>Sectors</span></div>
            <div className="about-stat"><Icon name="institution" size={24} />
              <b>{Math.max(sources, 1)}</b><span>Data sources</span></div>
          </div>
        </div>
      </section>

      <section className="container mv-grid">
        <article className="mv sat-card t-sky" style={satBg}><h2><Icon name="satellite" size={24} /> Our mission</h2>
          <p>To develop Rwanda's space sector to drive socio-economic development.</p></article>
        <article className="mv sat-card t-sky" style={satBg}><h2><Icon name="eye" size={24} /> Our vision</h2>
          <p>Decisions across every sector in Rwanda informed by accurate, accessible geospatial data.</p></article>
      </section>

      <section className="container about-block">
        <h2 className="about-h">Who is the portal for?</h2>
        <div className="aud-grid">
          {AUDIENCES.map(([icon, h, p]) => (
            <div key={h} className="aud"><Icon name={icon} size={22} /><b>{h}</b><span>{p}</span></div>
          ))}
        </div>
      </section>

      <section className="container about-block">
        <h2 className="about-h">What you will find</h2>
        <p className="about-p">Datasets from the Rwanda Space Agency and partner institutions, each with a description,
          its source and owner, coverage, reference period, attributes and known limitations. Open a sector to see its datasets.</p>
        <div className="about-sectors">
          {sectors.map((s) => (
            <Link key={s.key} to={`/datasets?theme=${encodeURIComponent(s.key)}`} className="about-sector">
              <Icon name={s.icon} size={18} /> {s.label} <em>{s.n}</em></Link>
          ))}
        </div>
      </section>

      <section className="container about-block">
        <h2 className="about-h">How it works</h2>
        <ol className="steps">
          <li className="sat-card t-sky" style={satBg}><b>Find</b><span>Search the catalogue, read descriptions and column details, and preview datasets on a map.</span></li>
          <li className="sat-card t-sky" style={satBg}><b>Request</b><span>Create a free account and tell us how you will use the data.</span></li>
          <li className="sat-card t-sky" style={satBg}><b>Get access</b><span>Public datasets are approved at once; others are reviewed by the data owner and you are informed by email.</span></li>
          <li className="sat-card t-sky" style={satBg}><b>Use</b><span>Download the data, or use your personal token from Python, R, Jupyter, Excel or any HTTP client.</span></li>
        </ol>
        <div className="about-actions">
          <Link to="/datasets" className={buttonClass({ variant: 'primary' })}><Icon name="compass" size={16} /> Explore datasets</Link>
          <RequestDataButton className={buttonClass({ variant: 'outline' })} openKey="about"><Icon name="send" size={16} /> Request a dataset</RequestDataButton>
        </div>
      </section>

      <section className="container about-block terms" id="terms">
        <h2 className="about-h">Terms of use and data disclaimer</h2>
        <p className="about-p">Please read before you download. Everyone who downloads a dataset or uses an API token
          accepts these terms.</p>
        <div className="terms-box"><TermsContent /></div>
      </section>
    </div>
  )
}
