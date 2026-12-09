import { useMemo, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import Icon from '../components/Icon'
import CountUp from '../components/CountUp'
import RequestDataButton from '../components/RequestData'
import { Skel } from '../components/Skeleton'
import { useCatalogue } from '../context/CatalogueContext'
import { useAuth } from '../context/AuthContext'
import { THEMES, HERO_IMAGE } from '../constants/themes'
import { themeKey } from '../utils/themes'
import useReveal from '../hooks/useReveal'
import MapModal from '../components/MapModalLazy'
import { datasetPath } from '../services/format'
import { buttonClass } from '../components/ui/Button'

const SLIDES = `${import.meta.env.BASE_URL}slides`

// "+100 datasets" from 104, "7 datasets" below ten
const many = (n: number) => (n >= 10 ? `${Math.floor(n / 10) * 10}+ datasets` : `${n} dataset${n === 1 ? '' : 's'}`)

// The landing page explains the portal; the datasets themselves are on the catalogue page (/datasets).
// Hero (RSA teleport photo) -> key figures -> what the portal is and how it works -> sectors (each
// opens the catalogue filtered) -> unpublished data on request -> catalogue call to action.
export default function HomePage() {
  const { datasets, stats, themeCounts, loading } = useCatalogue()
  const { user } = useAuth()
  const navigate = useNavigate()
  const [mapOf, setMapOf] = useState(null)
  useReveal([loading])
  // the most recently updated datasets: the map preview and the download/API example use them
  const newest = useMemo(() => [...datasets].sort((a, b) => (b.updatedAt || 0) - (a.updatedAt || 0)), [datasets])
  const tiles = [
    ['search', 'Search datasets', 'Opens the catalogue with the search box ready',
      () => navigate('/datasets?focus=search')],
    ['grid', 'Grid or list view', 'Opens the catalogue at the view switch',
      () => navigate('/datasets?focus=view')],
    ['pin', 'Map preview', 'Shows the most recent dataset on the map',
      () => { const m = newest.find((d) => d.hasMap); m ? setMapOf(m) : navigate('/datasets') }],
    ['download', 'Download & API', 'Opens the download and API code of a recent dataset',
      () => { const d = newest[0]; navigate(d ? `${datasetPath(d.fqn)}?tab=data&view=download&focus=code` : '/datasets') }],
  ]

  const sectors = useMemo(() => {
    const n: Record<string, number> = {}
    Object.entries(themeCounts || {}).forEach(([k, v]) => { const key = themeKey(k); n[key] = (n[key] || 0) + Number(v) })
    return Object.entries(THEMES).filter(([k]) => k !== 'Other')
      .map(([k, t]) => ({ key: k, ...t, n: n[k] || 0 }))
      .sort((a, b) => b.n - a.n || a.label.localeCompare(b.label))
  }, [themeCounts])
  // only sectors that have published datasets (all of them while the catalogue loads)
  const institutions = useMemo(() => new Set(datasets.map((d) => d.provider || d.source).filter(Boolean)).size, [datasets])
  const total = stats?.datasets ?? datasets.length
  const busy = loading && !datasets.length

  return (
    <div className="lux">
      {/* ---------- hero ---------- */}
      <section className="lux-hero">
        <div className="lux-hero-bg" data-parallax="0.35" style={{ backgroundImage: `url("${HERO_IMAGE}")` }} aria-hidden="true" />
        <div className="container lux-hero-inner">
          <h1 className="lux-rise" style={{ animationDelay: '.1s' }}>
            <span className="lux-h1-main">Geospatial</span>
            <span className="lux-h1-sub">Data Portal</span>
          </h1>
          <span className="lux-rule lux-rise" style={{ animationDelay: '.22s' }} aria-hidden="true" />
          <p className="lux-tagline lux-rise" style={{ animationDelay: '.3s' }}>Your gateway to Rwanda's geospatial data</p>
          <p className="lux-lead lux-rise" style={{ animationDelay: '.38s' }}>
            The portal provides researchers, developers, planners, policymakers and businesses with access to
            high-quality geospatial datasets for Rwanda. It brings fragmented geospatial datasets together in one
            searchable platform.</p>
          <p className="lux-lead lux-lead-2 lux-rise" style={{ animationDelay: '.46s' }}>
            Whether you are an urban planner, an environmental researcher, a policymaker or a business developer,
            the platform gives you the geospatial information that supports informed decision-making.</p>
          <div className="lux-actions lux-rise" style={{ animationDelay: '.6s' }}>
            <Link to="/datasets" className={buttonClass({ variant: 'primary', size: 'lg' })}><Icon name="compass" size={18} /> Explore datasets</Link>
            <a href="#about-portal" className={buttonClass({ variant: 'ghost', size: 'lg' })}><Icon name="info" size={18} /> About the portal</a>
          </div>
        </div>
        <a href="#about-portal" className="lux-scroll-wrap" aria-label="About the portal: scroll down">
          <span className="lux-scroll" aria-hidden="true"><span /></span>
          <span className="lux-scroll-label">About the portal</span>
        </a>
      </section>

      {/* ---------- key figures ---------- */}
      <section className="lux-strip">
        <div className="container lux-strip-grid">
          {[
            ['database', busy ? null : total, 'Published datasets', 'Open to everyone, ready to explore'],
            ['grid', busy ? null : sectors.filter((s) => s.n).length, 'Sectors', 'From agriculture to transport'],
            ['institution', busy ? null : Math.max(institutions, 1), 'Sources', 'Institutions contributing data'],
            ['filelock', 'On request', 'Unpublished data', 'Ask for datasets not yet published'],
          ].map(([icon, n, label, sub], i) => (
            <div key={String(label)} className="lux-fig" data-reveal style={{ transitionDelay: `${i * 90}ms` }}>
              <Icon name={String(icon)} size={26} />
              <div>
                <b>{n == null ? <Skel w={60} h={24} /> : typeof n === 'number' ? <CountUp value={n} /> : n}</b>
                <span>{label}</span>
                <small>{sub}</small>
              </div>
            </div>
          ))}
        </div>
      </section>

      {/* ---------- what the portal is ---------- */}
      <section className="container lux-intro" id="about-portal">
        <div className="lux-intro-photo" data-reveal="zoom" style={{ backgroundImage: `url("${SLIDES}/imagery.jpg")` }}
             role="img" aria-label="Earth observation satellite above Rwanda's hills" />
        <div className="lux-intro-body" data-reveal style={{ transitionDelay: '120ms' }}>
          <p className="lux-eyebrow">About the portal</p>
          <h2 className="lux-display">One place for Rwanda's geospatial data</h2>
          <p>The Geospatial Data Portal brings together maps and spatial datasets produced by the Rwanda Space
            Agency and partner institutions: infrastructure, land, water, environment, agriculture, population,
            disasters and more. Every dataset comes with a description, its source, coverage and attributes,
            so you know what it holds before you use it.</p>
          <p>Published datasets can be previewed on a map and downloaded, or read straight from Python, R,
            Jupyter or Excel with a free account. Datasets that are not published yet stay with the institutions
            that hold them, and you can ask for them through the portal.</p>
          <div className="lux-intro-actions">
            <Link to="/about" className={buttonClass({ variant: 'outline' })}><Icon name="info" size={16} /> More about the portal</Link>
            <RequestDataButton className={buttonClass({ variant: 'primary' })} openKey="intro"><Icon name="send" size={16} /> Request a dataset</RequestDataButton>
          </div>
        </div>
      </section>

      <section className="container lux-steps">
        <p className="lux-eyebrow" data-reveal>How it works</p>
        <h2 className="lux-display" data-reveal>One platform. Several ways to use geospatial data.</h2>
        <div className="lux-steps-grid">
          {[
            ['01', 'search', 'Discover', 'Search and filter datasets from many sectors and institutions, by keyword, sector or type.'],
            ['02', 'pin', 'Visualise and understand', 'Preview a dataset on the map and read its description, coverage, attributes and metadata.'],
            ['03', 'download', 'Access or request', 'Download published datasets or use them from your own tools; request the ones not yet published.'],
          ].map(([n, icon, h, p], i) => (
            <article key={n} className="lux-step sat-card t-sky" data-reveal
                     style={{ transitionDelay: `${i * 120}ms`, ['--sat-photo' as any]: `url("${SLIDES}/satellite-card.jpg")` }}>
              <span className="lux-step-n">{n}</span>
              <Icon name={icon} size={26} />
              <h3>{h}</h3>
              <p>{p}</p>
            </article>
          ))}
        </div>
      </section>

      {/* ---------- sectors ---------- */}
      <section className="container lux-sectors">
        <div className="lux-head" data-reveal>
          <div>
            <p className="lux-eyebrow">Explore by sector</p>
            <h2 className="lux-display">Our geospatial data at a glance</h2>
          </div>
          <Link to="/datasets" className="lux-link">View the whole catalogue <Icon name="arrow" size={16} /></Link>
        </div>
        <div className="lux-sector-grid">
          {sectors.filter((s) => busy || s.n > 0).map((s, i) => (
            <Link key={s.key} to={`/datasets?theme=${encodeURIComponent(s.key)}`} className="lux-sector"
                  data-reveal="zoom" style={{ transitionDelay: `${(i % 4) * 80}ms` }}>
              <span className="lux-sector-img" style={{ backgroundImage: `url("${s.image}")` }} />
              <span className="lux-sector-body">
                <span className="lux-sector-ic"><Icon name={s.icon} size={20} /></span>
                <span>
                  <b>{s.label}</b>
                  <small>{busy ? 'Loading…' : many(s.n)}</small>
                </span>
                <Icon name="arrow" size={16} />
              </span>
            </Link>
          ))}
        </div>
      </section>

      {/* ---------- unpublished data on request ---------- */}
      <section className="lux-request" style={{ ['--photo' as any]: `url("${SLIDES}/satellite-card.jpg")` }}>
        <div className="container lux-request-grid">
          <div data-reveal>
            <p className="lux-eyebrow light">Not published yet?</p>
            <h2 className="lux-display light">Request unpublished datasets</h2>
            <p>Not every dataset held by the Rwanda Space Agency and partner institutions is published on the
              portal yet. Tell us what you need and why; the data owner reviews your request and you are
              informed by email.</p>
            <RequestDataButton className={buttonClass({ variant: 'light', size: 'lg' })} openKey="home"><Icon name="send" size={18} /> Request a dataset</RequestDataButton>
          </div>
          <ol className="lux-request-steps" data-reveal style={{ transitionDelay: '150ms' }}>
            <li><Icon name="send" size={20} /><div><b>Describe the data</b><span>The dataset, area, period and purpose.</span></div></li>
            <li><Icon name="check" size={20} /><div><b>The owner reviews it</b><span>RSA and the institution holding the data.</span></div></li>
            <li><Icon name="mail" size={20} /><div><b>You receive an answer</b><span>By email, with access when it is approved.</span></div></li>
          </ol>
        </div>
      </section>

      {/* ---------- catalogue call to action ---------- */}
      <section className="container lux-cta" data-reveal>
        <div className="lux-cta-text">
          <h2>Explore Rwanda's geospatial catalogue</h2>
          <p>Find authoritative datasets from many sectors and institutions: search, filter, see them on a map and
            download what you need.{user ? '' : ' A free account lets you use them from Python, R, Jupyter or Excel.'}</p>
          <div className="lux-actions">
            <Link to="/datasets" className={buttonClass({ variant: 'light', size: 'lg' })}><Icon name="compass" size={18} /> Explore datasets</Link>
            {!user && <Link to="/signup" className={buttonClass({ variant: 'ghost', size: 'lg' })}><Icon name="useradd" size={18} /> Create a free account</Link>}
          </div>
        </div>
        <ul className="lux-cta-points">
          {tiles.map(([icon, label, hint, go]: any) => (
            <li key={label}><button type="button" onClick={go} title={hint}>
              <Icon name={icon} size={22} /><span>{label}</span></button></li>
          ))}
        </ul>
      </section>
      <MapModal dataset={mapOf} onClose={() => setMapOf(null)} />
    </div>
  )
}
