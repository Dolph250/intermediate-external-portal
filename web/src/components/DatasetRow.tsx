import { useNavigate } from 'react-router-dom'
import Icon from './Icon'
import { themeOf } from '../data/themes'
import { teaser } from './DatasetCard'
import { datasetPath, fmtDate, fmtNumber } from '../services/format'

// The list view of the dataset browser: one wide row per dataset. A theme-coloured edge and photo
// on the left, the title with a longer teaser and facts in the middle, the figures and the two most
// used actions on the right. Same data and the same click target as the card.
export default function DatasetRow({ d, onMap, className = '', index = 0 }: { d?: any; onMap?: any; className?: any; index?: number }) {
  const th = themeOf(d.theme)
  const navigate = useNavigate()
  const open = (tab?: string) => navigate(datasetPath(d.fqn) + (tab ? `?tab=${tab}` : ''))
  const stop = (fn: () => void) => (e: React.MouseEvent) => { e.stopPropagation(); fn() }
  const kind = d.dataType === 'Raster' ? 'Image' : d.dataType || 'Features'
  return (
    <article className={`drow ${className}`.trim()} role="link" tabIndex={0} onClick={() => open()}
             onKeyDown={(e) => e.key === 'Enter' && open()}
             style={{ ['--th' as any]: th.color, animationDelay: `${Math.min(index, 12) * 35}ms` }}>
      <div className="drow-photo" aria-hidden="true"
           style={{ backgroundImage: `url("${th.image}"), linear-gradient(135deg, ${th.color}, #0B3C5D)` }}>
        <span className="drow-kind"><Icon name={d.dataType === 'Raster' ? 'image' : 'vector'} size={13} /> {kind}</span>
      </div>
      <div className="drow-body">
        <div className="drow-top">
          <span className="drow-theme"><i />{th.label}</span>
          {d.restricted && <span className="drow-lock"><Icon name="lock" size={12} /> Restricted</span>}
          <span className="drow-date"><Icon name="calendar" size={13} /> {fmtDate(d.updatedAt)}</span>
        </div>
        <h3 title={d.title}>{String(d.title || '').replace(/_/g, ' ')}</h3>
        <p>{teaser(d.summary || d.description, 34) || 'No description yet.'}</p>
        <div className="drow-facts">
          <span><Icon name="columns" size={13} /> {d.columns} column{d.columns === 1 ? '' : 's'}</span>
          {d.source && <span><Icon name="layers" size={13} /> {d.source}</span>}
          {(d.tags || []).slice(0, 2).map((t: string) => <span key={t} className="drow-tag">{t.split('.').pop()}</span>)}
        </div>
      </div>
      <div className="drow-side">
        <div className="drow-stats">
          <span title="Views"><b>{fmtNumber(d.views)}</b><small><Icon name="eye" size={12} /> views</small></span>
          <span title="Downloads"><b>{fmtNumber(d.downloads)}</b><small><Icon name="download" size={12} /> downloads</small></span>
        </div>
        <div className="drow-actions">
          <button type="button" className="drow-btn" disabled={!d.hasMap} onClick={stop(() => onMap?.(d))}
                  title={d.hasMap ? 'View on a map' : 'No map preview for this dataset yet'}><Icon name="pin" size={15} /> Map</button>
          <button type="button" className="drow-btn primary" onClick={stop(() => open())}>Details <Icon name="arrow" size={15} /></button>
        </div>
      </div>
    </article>
  )
}
