// Skeleton loaders: grey shapes in the layout of what is coming, shown while data loads, so the
// page has its shape straight away on a slow connection and nothing jumps when the data arrives.
// Screen readers hear "Loading…" once per block.
import type { CSSProperties } from 'react'

type Size = number | string
const px = (v?: Size) => (typeof v === 'number' ? `${v}px` : v)
const W = ['92%', '78%', '85%', '64%', '88%', '70%', '95%', '58%']

export function Skel({ w = '100%', h = 12, r = 6, style, className = '' }: {
  w?: Size; h?: Size; r?: Size; style?: CSSProperties; className?: string
}) {
  return <span className={`skel ${className}`.trim()} aria-hidden="true"
               style={{ width: px(w), height: px(h), borderRadius: px(r), ...style }} />
}

export function SkelLines({ n = 3, label = 'Loading…' }: { n?: number; label?: string }) {
  return (
    <div className="skel-lines" role="status" aria-busy="true">
      <span className="sr-only">{label}</span>
      {Array.from({ length: n }, (_, i) => <Skel key={i} h={12} w={i === n - 1 && n > 1 ? '48%' : W[i % W.length]} />)}
    </div>
  )
}

// dataset cards, in the card grid
export function SkelCards({ n = 6, label = 'Loading datasets…' }: { n?: number; label?: string }) {
  return (
    <div className="card-grid" role="status" aria-busy="true">
      <span className="sr-only">{label}</span>
      {Array.from({ length: n }, (_, i) => (
        <div key={i} className="dcard skel-dcard" aria-hidden="true">
          <Skel h={160} r={0} />
          <div className="dcard-body">
            <Skel h={18} w={W[i % W.length]} />
            <Skel h={12} style={{ marginTop: 12 }} />
            <Skel h={12} w="80%" style={{ marginTop: 8 }} />
            <Skel h={12} w="55%" style={{ marginTop: 8 }} />
            <div className="skel-row"><Skel w={70} h={12} /><Skel w={60} h={12} /><Skel w={80} h={12} style={{ marginLeft: 'auto' }} /></div>
          </div>
        </div>
      ))}
    </div>
  )
}

// a table of rows (data preview)
export function SkelTable({ rows = 6, cols = 5, label = 'Loading…' }: { rows?: number; cols?: number; label?: string }) {
  return (
    <div className="skel-table" role="status" aria-busy="true">
      <span className="sr-only">{label}</span>
      {Array.from({ length: rows + 1 }, (_, r) => (
        <div key={r} className={`skel-trow${r ? '' : ' head'}`} style={{ gridTemplateColumns: `repeat(${cols}, minmax(0, 1fr))` }}>
          {Array.from({ length: cols }, (_, c) => <Skel key={c} h={r ? 12 : 10} w={r ? `${50 + ((r * 7 + c * 11) % 45)}%` : '45%'} />)}
        </div>
      ))}
    </div>
  )
}

// the dataset page: head, badges, tabs, text and a side panel
export function SkelDetail({ label = 'Loading dataset…' }: { label?: string }) {
  return (
    <div className="container page" role="status" aria-busy="true">
      <span className="sr-only">{label}</span>
      <Skel w={70} h={14} style={{ marginBottom: 18 }} />
      <div className="detail-card skel-detail" aria-hidden="true">
        <div className="skel-head">
          <Skel w={84} h={84} r={16} />
          <div style={{ flex: 1, minWidth: 0 }}>
            <Skel h={26} w="60%" />
            <div className="skel-row"><Skel w={70} h={22} r={99} /><Skel w={90} h={22} r={99} /><Skel w={80} h={22} r={99} /></div>
          </div>
        </div>
        <div className="skel-tabs">{[90, 80, 110, 70].map((w, i) => <Skel key={i} w={w} h={14} />)}</div>
        <div className="skel-split">
          <div>{Array.from({ length: 7 }, (_, i) => <Skel key={i} h={12} w={W[i % W.length]} style={{ marginBottom: 10 }} />)}</div>
          <div className="skel-side">{Array.from({ length: 5 }, (_, i) => <div key={i} className="skel-row"><Skel w="40%" h={11} /><Skel w="45%" h={11} style={{ marginLeft: 'auto' }} /></div>)}</div>
        </div>
      </div>
    </div>
  )
}

// a generic page (route loading)
export function SkelPage({ label = 'Loading…' }: { label?: string }) {
  return (
    <div className="container page" role="status" aria-busy="true">
      <span className="sr-only">{label}</span>
      <Skel h={30} w={280} /><Skel h={14} w={420} style={{ margin: '12px 0 26px' }} />
      <SkelCards n={6} label={label} />
    </div>
  )
}
