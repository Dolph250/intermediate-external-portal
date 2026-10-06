import { Link } from 'react-router-dom'
import HeroSlider from '../components/HeroSlider'
import DatasetCard from '../components/DatasetCard'
import Icon from '../components/Icon'
import Loader from '../components/Loader'
import { useCatalogue } from '../context/CatalogueContext'
import { THEMES, themeOf } from '../data/themes'
import { datasetPath, fmtDate, fmtNumber } from '../services/format'

export default function HomePage() {
  const { datasets, stats, loading, error, themeCounts } = useCatalogue()
  const latest = [...datasets].sort((a, b) => (b.updatedAt || 0) - (a.updatedAt || 0)).slice(0, 6)
  const popular = [...datasets].sort((a, b) => (b.downloads - a.downloads) || (b.views - a.views)).slice(0, 6)

  return (
    <>
      <HeroSlider datasets={datasets} stats={stats} />

      <section className="container stats-strip">
        {[
          ['layers', stats?.datasets ?? datasets.length, 'Datasets available'],
          ['grid', stats?.themes ?? Object.keys(themeCounts).length, 'Themes'],
          ['download', stats?.downloads, 'Downloads & API calls'],
          ['eye', stats?.views, 'Dataset views'],
        ].map(([icon, n, label]) => (
          <div key={label} className="stat"><span className="stat-icon"><Icon name={icon} size={22} /></span>
            <div><b>{fmtNumber(n)}</b><span>{label}</span></div></div>
        ))}
      </section>

      {error && <div className="container"><p className="alert error">{error}</p></div>}
      {loading && <div className="container"><Loader text="Loading the catalogue…" /></div>}

      {!loading && datasets.length > 0 && (
        <section className="container home-cols">
          <div>
            <h2 className="section-title"><i /> <Icon name="calendar" size={22} /> Latest datasets</h2>
            <ul className="latest">
              {latest.map((d) => {
                const th = themeOf(d.theme)
                return (
                  <li key={d.fqn}>
                    <Link to={datasetPath(d.fqn)} className="latest-item">
                      <span className="latest-thumb" style={{ backgroundImage: `url("${th.image}"), linear-gradient(135deg, ${th.color}, #0B3C5D)` }} />
                      <span className="latest-text">
                        <b>{d.title}</b>
                        <small><Icon name="calendar" size={13} /> {fmtDate(d.updatedAt)} · <Icon name="eye" size={13} /> {fmtNumber(d.views)}
                          · <Icon name="download" size={13} /> {fmtNumber(d.downloads)}</small>
                        <em style={{ color: th.color, borderColor: th.color }}>{th.label}</em>
                      </span>
                    </Link>
                  </li>
                )
              })}
            </ul>
          </div>
          <div>
            <h2 className="section-title"><i /> <Icon name="grid" size={22} /> Browse by theme</h2>
            <div className="theme-grid">
              {Object.entries(THEMES).filter(([k]) => themeCounts[k]).map(([k, t]) => (
                <Link key={k} to={`/datasets?theme=${k}`} className="theme-tile"
                      style={{ backgroundImage: `linear-gradient(180deg, rgba(4,20,38,.15), rgba(4,20,38,.8)), url("${t.image}"), linear-gradient(135deg, ${t.color}, #0B3C5D)` }}>
                  <span className="theme-tile-icon">{t.icon}</span>
                  <b>{t.label}</b><small>{themeCounts[k]} dataset{themeCounts[k] === 1 ? '' : 's'}</small>
                </Link>
              ))}
            </div>
          </div>
        </section>
      )}

      {!loading && popular.length > 0 && (
        <section className="container">
          <div className="section-head">
            <h2 className="section-title"><i /> <Icon name="download" size={22} /> Most used datasets</h2>
            <Link to="/datasets?sort=downloads" className="link-arrow">All datasets <Icon name="arrow" size={16} /></Link>
          </div>
          <div className="card-grid">{popular.map((d) => <DatasetCard key={d.fqn} d={d} />)}</div>
        </section>
      )}

      <section className="container cta">
        <div>
          <h2>Need data for research, planning or business?</h2>
          <p>Create a free account, request access to any dataset, and use it from Python, R, Jupyter or Excel once an RSA data steward approves it.</p>
        </div>
        <Link to="/signup" className="btn btn-light">Create an account <Icon name="arrow" size={16} /></Link>
      </section>
    </>
  )
}
