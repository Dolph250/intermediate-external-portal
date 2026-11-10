import { Link, useSearchParams } from 'react-router-dom'
import HeroSlider from '../components/HeroSlider'
import DatasetBrowser from '../components/DatasetBrowser'
import { Skel } from '../components/Skeleton'
import Icon from '../components/Icon'
import { useCatalogue } from '../context/CatalogueContext'
import CountUp from '../components/CountUp'
import { themeOf } from '../data/themes'

// Slider -> key figures -> the dataset browser (filters + cards), then a call to action.
export default function HomePage() {
  const { datasets, stats, themeCounts, loading } = useCatalogue()
  const [params, setParams] = useSearchParams()
  const set = (k: string, v: string) => {
    const p = new URLSearchParams(params); v ? p.set(k, v) : p.delete(k)
    setParams(p, { replace: true, preventScrollReset: true })
  }
  const pickTheme = (k: string) => {
    set('theme', params.get('theme') === k ? '' : k)
    document.getElementById('browse-grid')?.scrollIntoView({ behavior: 'smooth', block: 'start' })
  }
  // the themes with the most datasets, as quick picks in the banner
  const top = Object.entries(themeCounts as Record<string, number>).filter(([, n]) => n > 0)
    .sort((a, b) => b[1] - a[1]).slice(0, 6)
  const total = stats?.datasets ?? datasets.length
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
            <div><b>{loading && !stats ? <Skel w={56} h={22} style={{ margin: '2px 0 4px' }} />  : <CountUp value={n} />}</b><span>{label}</span></div></div>
        ))}
      </section>

      <section className="container" id="browse">
        <div className="explore-banner">
          <div className="explore-text">
            <span className="explore-kicker"><Icon name="satellite" size={15} /> Open geospatial data for Rwanda</span>
            <h2><Icon name="layers" size={24} /> Explore datasets</h2>
            <p>Browse trusted maps and tables from Rwanda Space Agency and its partners. Search by keyword or
              pick a theme, preview the layer on the map, then download it or connect to it from your own tools.</p>
          </div>
          <div className="explore-tools">
            <label className="explore-search">
              <Icon name="search" size={18} />
              <input type="search" value={params.get('q') || ''} onChange={(e) => set('q', e.target.value)}
                     placeholder={total ? `Search ${total.toLocaleString()} datasets…` : 'Search datasets…'}
                     aria-label="Search datasets" />
            </label>
            {top.length > 0 && (
              <div className="explore-picks" aria-label="Popular themes">
                {top.map(([k, n]) => {
                  const t = themeOf(k), on = params.get('theme') === k
                  return (
                    <button key={k} type="button" className={on ? 'on' : ''} aria-pressed={on} onClick={() => pickTheme(k)}
                            style={{ ['--c' as any]: t.color }}>
                      <i />{t.label}<em>{n}</em>
                    </button>
                  )
                })}
              </div>
            )}
          </div>
        </div>
        <div id="browse-grid"><DatasetBrowser pageSize={9} /></div>
      </section>

      <section className="container cta">
        <div>
          <h2>Need data for research, planning or business?</h2>
          <p>Create a free account and get access to any public dataset at once, from Python, R, Jupyter or Excel.</p>
        </div>
        <Link to="/signup" className="btn btn-light">Create an account <Icon name="arrow" size={16} /></Link>
      </section>
    </>
  )
}
