import { Link } from 'react-router-dom'
import HeroSlider from '../components/HeroSlider'
import DatasetBrowser from '../components/DatasetBrowser'
import { Skel } from '../components/Skeleton'
import Icon from '../components/Icon'
import { useCatalogue } from '../context/CatalogueContext'
import { fmtNumber } from '../services/format'

// Slider -> key figures -> the dataset browser (filters + cards), then a call to action.
export default function HomePage() {
  const { datasets, stats, themeCounts, loading } = useCatalogue()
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
            <div><b>{loading && !stats ? <Skel w={56} h={22} style={{ margin: '2px 0 4px' }} /> : fmtNumber(n)}</b><span>{label}</span></div></div>
        ))}
      </section>

      <section className="container" id="browse">
        <h2 className="section-title"><i /> <Icon name="layers" size={22} /> Explore datasets</h2>
        <DatasetBrowser pageSize={9} />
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
