import { useNavigate } from 'react-router-dom'
import Icon from './Icon'
import { themeOf } from '../utils/themes'
import { teaser } from './DatasetCard'
import { datasetPath, fmtDate, fmtNumber } from '../services/format'

// The list view of the dataset browser: one row per dataset. A thumbnail of fixed size (theme on
// it in the theme colour, Vector / Image at its foot), then the title, two lines of description
// and one line of small facts with the map button at its end. The whole row opens the dataset.
export default function DatasetRow({ d, onMap, className = '', index = 0 }: { d?: any; onMap?: any; className?: any; index?: number }) {
  const th = themeOf(d.theme)
  const navigate = useNavigate()
  const open = () => navigate(datasetPath(d.fqn))
  const raster = d.dataType === 'Raster'
  return (
    <article className={`drow ${className}`.trim()} role="link" tabIndex={0} onClick={open}
             onKeyDown={(e) => e.key === 'Enter' && open()} style={{ animationDelay: `${Math.min(index, 12) * 35}ms` }}>
      <div className="drow-photo" aria-hidden="true"
           style={{ backgroundImage: `url("${th.image}"), linear-gradient(135deg, ${th.color}, #0B3C5D)` }}>
        <span className="drow-theme" style={{ background: th.color }}>{th.label}</span>
        {d.restricted && <span className="drow-lock"><Icon name="lock" size={12} /></span>}
        <span className="drow-kind">{raster ? 'Image' : 'Vector'}</span>
      </div>
      <div className="drow-body">
        <h3 title={d.title}>{String(d.title || '').replace(/_/g, ' ')}</h3>
        <p>{teaser(d.summary || d.description, 34) || 'No description yet.'}</p>
        <div className="drow-foot">
          <span title="Date"><Icon name="calendar" size={14} /> {fmtDate(d.updatedAt)}</span>
          <span title="Views"><Icon name="eye" size={14} /> {fmtNumber(d.views)}</span>
          <span title="Downloads"><Icon name="download" size={14} /> {fmtNumber(d.downloads)}</span>
          <span title="Columns"><Icon name="columns" size={14} /> {d.columns}</span>
          <button type="button" className="drow-map" disabled={!d.hasMap}
                  onClick={(e) => { e.stopPropagation(); onMap?.(d) }}
                  title={d.hasMap ? 'View on a map' : 'No map preview for this dataset yet'}><Icon name="pin" size={15} /> Map</button>
        </div>
      </div>
    </article>
  )
}
