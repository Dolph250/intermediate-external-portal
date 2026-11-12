import { useMemo, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import Icon from '../components/Icon'
import CountUp from '../components/CountUp'
import RequestDataButton from '../components/RequestData'
import { Skel } from '../components/Skeleton'
import { useCatalogue } from '../context/CatalogueContext'
import { useAuth } from '../context/AuthContext'
import { THEMES, themeKey, HERO_IMAGE } from '../data/themes'
import useReveal from '../hooks/useReveal'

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
  const [q, setQ] = useState('')
  useReveal([loading])

  const sectors = useMemo(() => {
    const n: Record<string, number> = {}
    Object.entries(themeCounts || {}).forEach(([k, v]) => { const key = themeKey(k); n[key] = (n[key] || 0) + Number(v) })
    return Object.entries(THEMES).filter(([k]) => k !== 'Other')
      .map(([k, t]) => ({ key: k, ...t, n: n[k] || 0 }))
      .sort((a, b) => b.n - a.n || a.label.localeCompare(b.label))
  }, [themeCounts])
  const institutions = useMemo(() => new Set(datasets.map((d) => d.provider || d.source).filter(Boolean)).size, [datasets])
  const total = stats?.datasets ?? datasets.length
  const busy = loading && !datasets.length

  const search = (e) => {
    e.preventDefault()
    navigate(`/datasets${q.trim() ? `?q=${encodeURIComponent(q.trim())}` : ''}`)
  }

  return (
    <div className="lux">
      {/* ---------- hero ---------- */}
      <section className="lux-hero">
        <div className="lux-hero-bg" data-parallax="0.35" style={{ backgroundImage: `url("${HERO_IMAGE}")` }} aria-hidden="true" />
        <div className="lux-hero-word" data-parallax="0.12" aria-hidden="true">RWANDA</div>
        <div className="container lux-hero-inner">
          <p className="lux-kicker lux-rise" style={{ animationDelay: '.05s' }}>Rwanda Space Agency</p>
          <h1 className="lux-rise" style={{ animationDelay: '.15s' }}>Geospatial<br /><span>Data Portal</span></h1>
          <p className="lux-lead lux-rise" style={{ animationDelay: '.3s' }}>
            Rwanda's national platform for sharing geospatial data: datasets from many sectors and institutions
            in one searchable place, to support informed decision-making.</p>
          <p className="lux-note lux-rise" style={{ animationDelay: '.4s' }}>
            <Icon name="filelock" size={18} />
            <span>The portal publishes the datasets that are open to everyone. Datasets that are not yet published
              can be <b>requested</b> from the Rwanda Space Agency, right here on the portal.</span></p>
          <form className="lux-search lux-rise" style={{ animationDelay: '.5s' }} onSubmit={search} role="search">
            <Icon name="search" size={20} />
            <input type="search" value={q} onChange={(e) => setQ(e.target.value)}
                   placeholder="Search datasets: roads, schools, rainfall, land cover…" aria-label="Search datasets" />
            <button type="submit" className="btn btn-primary"><Icon name="search" size={16} /> Search</button>
          </form>
          <div className="lux-actions lux-rise" style={{ animationDelay: '.6s' }}>
            <Link to="/datasets" className="btn btn-primary btn-lg"><Icon name="compass" size={18} /> Explore datasets</Link>
            <a href="#about-portal" className="btn btn-ghost btn-lg"><Icon name="info" size={18} /> About the portal</a>
          </div>
        </div>
        <a href="#about-portal" className="lux-scroll" aria-label="Scroll down"><span /></a>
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
        <div className="lux-intro-text" data-reveal>
          <p className="lux-eyebrow">About the portal</p>
          <h2 className="lux-display">One place for Rwanda's<br />geospatial data</h2>
        </div>
        <div className="lux-intro-body" data-reveal style={{ transitionDelay: '120ms' }}>
          <p>The Geospatial Data Portal brings together maps and spatial datasets produced by the Rwanda Space
            Agency and partner institutions: infrastructure, land, water, environment, agriculture, population,
            disasters and more. Every dataset comes with a description, its source, coverage and attributes,
            so you know what it holds before you use it.</p>
          <p>Published datasets can be previewed on a map and downloaded, or read straight from Python, R,
            Jupyter or Excel with a free account. Datasets that are not published yet stay with the institutions
            that hold them, and you can ask for them through the portal.</p>
          <Link to="/about" className="btn btn-outline"><Icon name="info" size={16} /> More about the portal</Link>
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
            <article key={n} className="lux-step" data-reveal style={{ transitionDelay: `${i * 120}ms` }}>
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
          {sectors.map((s, i) => (
            <Link key={s.key} to={`/datasets?theme=${encodeURIComponent(s.key)}`} className="lux-sector"
                  data-reveal="zoom" style={{ transitionDelay: `${(i % 4) * 80}ms` }}>
              <span className="lux-sector-img" style={{ backgroundImage: `url("${s.image}")` }} />
              <span className="lux-sector-body">
                <span className="lux-sector-ic"><Icon name={s.icon} size={20} /></span>
                <span>
                  <b>{s.label}</b>
                  <small>{busy ? 'Loading…' : s.n ? many(s.n) : 'Available on request'}</small>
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
            <h2 className="lux-display light">Request unpublished and restricted datasets</h2>
            <p>Many datasets held by the Rwanda Space Agency and partner institutions are not on the public
              portal: they are internal, restricted or still being prepared. Tell us what you need and why;
              the data owner reviews your request and you are informed by email.</p>
            <RequestDataButton className="btn btn-light btn-lg" openKey="home"><Icon name="send" size={18} /> Request a dataset</RequestDataButton>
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
            <Link to="/datasets" className="btn btn-light btn-lg"><Icon name="compass" size={18} /> Explore datasets</Link>
            {!user && <Link to="/signup" className="btn btn-ghost btn-lg"><Icon name="useradd" size={18} /> Create a free account</Link>}
          </div>
        </div>
        <ul className="lux-cta-points">
          <li><Icon name="search" size={22} /><span>Search datasets</span></li>
          <li><Icon name="grid" size={22} /><span>Grid or list view</span></li>
          <li><Icon name="pin" size={22} /><span>Map preview</span></li>
          <li><Icon name="download" size={22} /><span>Download &amp; API</span></li>
        </ul>
      </section>
    </div>
  )
}
