import { useNavigate } from 'react-router-dom'
import Icon from './Icon'
import CardMenu from './CardMenu'
import { themeOf } from '../utils/themes'
import { datasetPath, fmtDate, fmtNumber, copyText } from '../services/format'

// A short teaser for the picture: whole words, at most `max` of them, so the text never fills the photo.
export const teaser = (text: any, max = 18) => {
  const words = String(text || '').replace(/<[^>]+>|[#*_`>]/g, ' ').replace(/\s+/g, ' ').trim().split(' ').filter(Boolean)
  if (!words.length) return ''
  if (words.length <= max) return words.join(' ')
  return words.slice(0, max).join(' ').replace(/[,;:.\-–]+$/, '') + '…'
}

// A title of at most ~70 characters, cut at a word (the full title is in the tooltip)
const shortTitle = (t: any) => {
  const s = String(t || '').replace(/_/g, ' ').replace(/\s+/g, ' ').trim()
  if (s.length <= 70) return s
  return s.slice(0, 70).replace(/\s+\S*$/, '').replace(/[,;:.\-–(]+$/, '') + '…'
}

// Same layout as the internal GeoHub Catalogue cards: a photo with the title and a two-line teaser
// on a dark fade at its foot, the theme chip on top, and the figures in a bar below.
export default function DatasetCard({ d, onMap, className = '' }: { d?: any; onMap?: any; className?: any; children?: any }) {
  const th = themeOf(d.theme)
  const navigate = useNavigate()
  const open = (tab?: string) => navigate(datasetPath(d.fqn) + (tab ? `?tab=${tab}` : ''))
  return (
    <article className={`dcard ${className}`.trim()} role="link" tabIndex={0} onClick={() => open()}
             onKeyDown={(e) => e.key === 'Enter' && open()}>
      <div className="dcard-img">
        <div className="dcard-clip" aria-hidden="true"><div className="dcard-photo"
             style={{ backgroundImage: `url("${th.image}"), linear-gradient(135deg, ${th.color}, #0B3C5D)` }} /></div>
        <span className="theme-chip" style={{ background: th.color }}>{th.label}</span>
        {d.restricted && <span className="lock-chip"><Icon name="lock" size={13} /> Restricted</span>}
        <CardMenu label={`Actions for ${d.title}`} items={[
          { label: 'View map', icon: 'pin', run: () => onMap?.(d), disabled: !d.hasMap,
            hint: d.hasMap ? undefined : 'No map preview for this dataset yet' },
          { label: 'API access', icon: 'download', run: () => open('access') },
          { label: 'View details', icon: 'layers', run: () => open() },
          { label: 'Copy link', icon: 'copy', run: () => copyText(window.location.origin + import.meta.env.BASE_URL.replace(/\/$/, '') + datasetPath(d.fqn)) },
        ]} />
        <div className="dcard-shade">
          <h3 title={d.title}>{shortTitle(d.title)}</h3>
          <p>{teaser(d.summary || d.description) || 'No description yet.'}</p>
        </div>
      </div>
      <div className="dcard-meta">
        <span title="Views"><Icon name="eye" size={14} /> {fmtNumber(d.views)}</span>
        <span title="Downloads"><Icon name="download" size={14} /> {fmtNumber(d.downloads)}</span>
        <span title="Columns"><Icon name="columns" size={14} /> {d.columns}</span>
        <span className="dcard-date">{fmtDate(d.updatedAt)}</span>
      </div>
    </article>
  )
}
