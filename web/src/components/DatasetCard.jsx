import { Link } from 'react-router-dom'
import Icon from './Icon'
import { themeOf } from '../data/themes'
import { datasetPath, fmtDate, fmtNumber } from '../services/format'

export default function DatasetCard({ d }) {
  const th = themeOf(d.theme)
  return (
    <Link to={datasetPath(d.fqn)} className="dcard">
      <div className="dcard-img" style={{ backgroundImage: `linear-gradient(180deg, rgba(0,0,0,0) 35%, rgba(4,20,38,.75)), url("${th.image}"), linear-gradient(135deg, ${th.color}, #0B3C5D)` }}>
        <span className="theme-chip" style={{ background: th.color }}>{th.label}</span>
        {d.restricted && <span className="lock-chip"><Icon name="lock" size={13} /> Restricted</span>}
      </div>
      <div className="dcard-body">
        <h3>{d.title}</h3>
        <p>{d.description || 'No description yet.'}</p>
        <div className="dcard-meta">
          <span title="Views"><Icon name="eye" size={14} /> {fmtNumber(d.views)}</span>
          <span title="Downloads"><Icon name="download" size={14} /> {fmtNumber(d.downloads)}</span>
          <span title="Columns"><Icon name="columns" size={14} /> {d.columns}</span>
          <span className="dcard-date">{fmtDate(d.updatedAt)}</span>
        </div>
      </div>
    </Link>
  )
}
