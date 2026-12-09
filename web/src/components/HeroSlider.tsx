import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import Icon from './Icon'
import RequestDataButton from './RequestData'
import { HERO_IMAGE } from '../constants/themes'
import { themeOf } from '../utils/themes'
import { datasetPath, fmtNumber } from '../services/format'
import { buttonClass } from './ui/Button'

// Full-width slides that move up/down with dots on the right (like the Wheels Gaming home page).
// Slide 1 introduces the portal; the others feature the most viewed dataset of each theme.
export default function HeroSlider({ datasets = [], stats }: { datasets?: any; stats?: any; children?: any }) {
  const featured = []
  const seen = new Set()
  ;[...datasets].sort((a, b) => (b.views - a.views) || (b.downloads - a.downloads)).forEach((d) => {
    if (!seen.has(d.theme) && featured.length < 5) { seen.add(d.theme); featured.push(d) }
  })
  const slides = [{ intro: true }, ...featured]
  const [i, setI] = useState(0)
  const [paused, setPaused] = useState(false)
  // Pause while the pointer is over the slider itself. Native listeners on purpose: React's
  // own enter/leave events would treat the Request data form (opened from a slide) as part
  // of the slider and stop the slides for as long as the form is open.
  const hero = useRef(null)
  useEffect(() => {
    const el = hero.current
    if (!el) return undefined
    const on = () => setPaused(true)
    const off = () => setPaused(false)
    el.addEventListener('mouseenter', on)
    el.addEventListener('mouseleave', off)
    return () => { el.removeEventListener('mouseenter', on); el.removeEventListener('mouseleave', off) }
  }, [])

  useEffect(() => {
    if (paused || slides.length < 2) return
    // Keeps moving even while the Request data form is open; the form keeps its cursor
    // because it focuses its first field only once, when it opens.
    const t = setInterval(() => setI((x) => (x + 1) % slides.length), 6500)
    return () => clearInterval(t)
  }, [paused, slides.length])

  return (
    <section className="hero" ref={hero}>
      <div className="hero-track" style={{ transform: `translateY(-${i * 100}%)` }}>
        {slides.map((s, n) => {
          const th = s.intro ? null : themeOf(s.theme)
          const img = s.intro ? HERO_IMAGE : th.image
          return (
            <article key={s.fqn || 'intro'} className="hero-slide" aria-hidden={n !== i}
                     style={{ backgroundImage: `linear-gradient(90deg, rgba(4,32,58,.88) 0%, rgba(4,32,58,.55) 55%, rgba(4,32,58,.15) 100%), url("${img}"), linear-gradient(135deg, #0079A8, ${th?.color || '#009DD7'})` }}>
              <div className="container hero-content">
                {s.intro ? (
                  <>
                    <span className="hero-badge"><Icon name="satellite" size={15} /> Rwanda Space Agency</span>
                    <h1>Geospatial Data Portal</h1>
                    <p>Rwanda's national platform for sharing geospatial data: datasets from many sectors and
                       institutions in one searchable place, to support informed decision-making.</p>
                    <div className="hero-actions">
                      <Link to="/datasets" className={buttonClass({ variant: 'light' })}>Explore datasets <Icon name="arrow" size={16} /></Link>
                      <RequestDataButton className={buttonClass({ variant: 'light' })} openKey="home" />
                      <Link to="/about" className={buttonClass({ variant: 'ghost' })}>Learn more</Link>
                    </div>
                    {stats && <p className="hero-meta"><Icon name="layers" size={15} /> {fmtNumber(stats.datasets)} datasets ·
                      {' '}{fmtNumber(stats.themes)} themes · {fmtNumber(stats.downloads)} downloads</p>}
                  </>
                ) : (
                  <>
                    <span className="hero-badge" style={{ borderColor: th.color }}>
                      <Icon name={th.icon} size={16} /> {th.label}</span>
                    <h1>{s.title}</h1>
                    <p className="hero-desc">{(s.summary || s.description)?.slice(0, 180)}{(s.summary || s.description)?.length > 180 ? '…' : ''}</p>
                    <p className="hero-meta"><Icon name="eye" size={15} /> {fmtNumber(s.views)} views
                      <span className="dot">·</span><Icon name="download" size={15} /> {fmtNumber(s.downloads)} downloads</p>
                    <div className="hero-actions">
                      <Link to={datasetPath(s.fqn)} className={buttonClass({ variant: 'light' })}>View dataset <Icon name="arrow" size={16} /></Link>
                      <RequestDataButton className={buttonClass({ variant: 'light' })} openKey={`slide-${n}`} />
                    </div>
                  </>
                )}
              </div>
            </article>
          )
        })}
      </div>
      {slides.length > 1 && (
        <div className="hero-dots" role="tablist" aria-label="Slides">
          {slides.map((s, n) => (
            <button key={n} className={n === i ? 'on' : ''} onClick={() => setI(n)}
                    aria-label={`Slide ${n + 1}`} aria-selected={n === i} />
          ))}
        </div>
      )}
    </section>
  )
}
