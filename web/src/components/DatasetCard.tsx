import { useNavigate } from 'react-router-dom'
import Icon from './Icon'
import CardMenu from './CardMenu'
import { themeOf } from '../data/themes'
import { datasetPath, fmtDate, fmtNumber, copyText } from '../services/format'

export default function DatasetCard({ d, onMap, className = '' }: { d?: any; onMap?: any; className?: any; children?: any }) {
  const th = themeOf(d.theme)
  const navigate = useNavigate()
  const open = (tab?: string) => navigate(datasetPath(d.fqn) + (tab ? `?tab=${tab}` : ''))
  return (
    <article className={`dcard ${className}`.trim()} role="link" tabIndex={0} onClick={() => open()}
             onKeyDown={(e) => e.key === 'Enter' && open()}>
      <div className="dcard-img" style={{ backgroundImage: `linear-gradient(180deg, rgba(0,0,0,0) 35%, rgba(4,20,38,.75)), url("${th.image}"), linear-gradient(135deg, ${th.color}, #0B3C5D)` }}>
        <span className="theme-chip" style={{ background: th.color }}>{th.label}</span>
        {d.restricted && <span className="lock-chip"><Icon name="lock" size={13} /> Restricted</span>}
        <CardMenu label={`Actions for ${d.title}`} items={[
          { label: 'View map', icon: 'pin', run: () => onMap?.(d), disabled: !d.hasMap,
            hint: d.hasMap ? undefined : 'No map preview for this dataset yet' },
          { label: 'API access', icon: 'download', run: () => open('access') },
          { label: 'View details', icon: 'layers', run: () => open() },
          { label: 'Copy link', icon: 'copy', run: () => copyText(window.location.origin + import.meta.env.BASE_URL.replace(/\/$/, '') + datasetPath(d.fqn)) },
        ]} />
      </div>
      <div className="dcard-body">
        <h3>{d.title}</h3>
        <p>{d.summary || d.description || 'No description yet.'}</p>
        <div className="dcard-meta">
          <span title="Views"><Icon name="eye" size={14} /> {fmtNumber(d.views)}</span>
          <span title="Downloads"><Icon name="download" size={14} /> {fmtNumber(d.downloads)}</span>
          <span title="Columns"><Icon name="columns" size={14} /> {d.columns}</span>
          <span className="dcard-date">{fmtDate(d.updatedAt)}</span>
        </div>
      </div>
    </article>
  )
}
