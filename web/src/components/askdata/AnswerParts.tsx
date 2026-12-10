// How the assistant shows an answer: its text (light Markdown), a chart, a small map and a
// table with CSV download. Used by AskData.tsx (the chat panel).
import { useEffect, useRef, useState } from 'react'
import L from 'leaflet'
import 'leaflet/dist/leaflet.css'
import { esriTiles } from '../../constants/links'
import { cleanGeojson } from '../cleanGeojson'

const caption = (k: string) => { const t = String(k || '').replace(/_+/g, ' ').replace(/([a-z])([A-Z])/g, '$1 $2').trim()
  return t ? t.charAt(0).toUpperCase() + t.slice(1) : k }
// map pop-ups are HTML: field names and values are escaped
const escHtml = (v: string) => String(v).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c] as string))

// ---------------------------------------------------------------- answer text (light Markdown)
export function Text({ text }: { text?: any; children?: any }) {
  const blocks = String(text || '').split(/\n\s*\n/)
  const inline = (s) => s.split(/(\*\*[^*]+\*\*)/g).map((p, i) =>
    p.startsWith('**') && p.endsWith('**') ? <b key={i}>{p.slice(2, -2)}</b> : p)
  return blocks.map((b, i) => {
    const lines = b.split('\n').filter(Boolean)
    if (lines.length && lines.every(l => /^\s*([-*•]|\d+\.)\s+/.test(l))) {
      return <ul key={i}>{lines.map((l, j) => <li key={j}>{inline(l.replace(/^\s*([-*•]|\d+\.)\s+/, ''))}</li>)}</ul>
    }
    return <p key={i}>{inline(b)}</p>
  })
}

// MCP answers list the datasets they found: each one opens in this portal
export const datasetHref = (fqn: string) => `${import.meta.env.BASE_URL}datasets/${encodeURIComponent(fqn)}`

// ---------------------------------------------------------------- chart (bar / line / pie)
const PALETTE = ['#009DD7', '#F7941D', '#3BB273', '#7A5CC8', '#E5484D', '#1D7FB0', '#C9A227', '#2BB3A3']
const fmt = (v) => (Math.abs(v) >= 1000 ? v.toLocaleString(undefined, { maximumFractionDigits: 0 })
  : Math.round(v * 100) / 100).toString()

export function Chart({ spec, big }: { spec?: any; big?: any; children?: any }) {
  const [hover, setHover] = useState(null)
  if (!spec?.series?.length || !spec.labels?.length) return null
  const W = big ? 760 : 380, H = big ? 300 : 190
  if (spec.kind === 'pie') {
    const vals = spec.series[0].values.map(v => Math.max(0, v || 0))
    const total = vals.reduce((a, b) => a + b, 0) || 1
    const r = H / 2 - 12, cx = r + 14, cy = H / 2
    let a0 = -Math.PI / 2
    return (
      <figure className="askd-chart">
        {spec.title && <figcaption>{spec.title}</figcaption>}
        <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`Pie chart: ${spec.title || spec.series[0].name}`}>
          {vals.slice(0, 8).map((v, i) => {
            const a1 = a0 + (v / total) * Math.PI * 2
            const large = a1 - a0 > Math.PI ? 1 : 0
            const d = `M${cx},${cy} L${cx + r * Math.cos(a0)},${cy + r * Math.sin(a0)} A${r},${r} 0 ${large} 1 ${cx + r * Math.cos(a1)},${cy + r * Math.sin(a1)} Z`
            a0 = a1
            return <path key={i} d={d} fill={PALETTE[i % PALETTE.length]} stroke="var(--askd-bg)" strokeWidth="2">
              <title>{spec.labels[i]}: {fmt(v)} ({Math.round(v / total * 100)}%)</title></path>
          })}
          {spec.labels.slice(0, 8).map((l, i) => (
            <g key={i} transform={`translate(${2 * r + 40}, ${24 + i * (big ? 30 : 20)})`}>
              <rect width="11" height="11" rx="2" fill={PALETTE[i % PALETTE.length]} />
              <text x="18" y="10" className="askd-ax">{String(l).slice(0, 26)} · {fmt(vals[i])} ({Math.round(vals[i] / total * 100)}%)</text>
            </g>
          ))}
        </svg>
      </figure>
    )
  }
  const P = { l: 48, r: 12, t: 14, b: 34 }
  const all = spec.series.flatMap(s => s.values.filter(v => v != null))
  const max = Math.max(...all, 0), min = Math.min(...all, 0), span = max - min || 1
  const n = spec.labels.length
  const iw = W - P.l - P.r, ih = H - P.t - P.b
  const step = iw / n
  const x = (i) => P.l + step * i + step / 2
  const y = (v) => P.t + (1 - (v - min) / span) * ih
  const ticks = [0, 0.25, 0.5, 0.75, 1].map(f => min + span * f)
  const sw = Math.max(3, step / spec.series.length - 4)
  return (
    <figure className="askd-chart">
      {spec.title && <figcaption>{spec.title}</figcaption>}
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`${spec.kind} chart: ${spec.title || spec.ylabel || ''}`}
           onMouseLeave={() => setHover(null)}>
        {ticks.map((t, i) => (
          <g key={i}>
            <line x1={P.l} x2={W - P.r} y1={y(t)} y2={y(t)} className="askd-grid" />
            <text x={P.l - 6} y={y(t) + 3} textAnchor="end" className="askd-ax">{fmt(t)}</text>
          </g>
        ))}
        {spec.kind === 'line'
          ? spec.series.map((s, si) => (
            <polyline key={si} fill="none" stroke={PALETTE[si % PALETTE.length]} strokeWidth="2.2"
                      points={s.values.map((v, i) => v == null ? null : `${x(i)},${y(v)}`).filter(Boolean).join(' ')} />))
          : spec.series.map((s, si) => s.values.map((v, i) => v == null ? null : (
            <rect key={`${si}-${i}`} x={x(i) - (sw * spec.series.length) / 2 + si * sw} width={sw - 1}
                  y={Math.min(y(v), y(0))} height={Math.abs(y(0) - y(v)) || 1} rx="2"
                  fill={PALETTE[si % PALETTE.length]} opacity={hover == null || hover === i ? 1 : .55} />)))}
        {spec.labels.map((l, i) => (n <= 12 || i % Math.ceil(n / 12) === 0) && (
          <text key={i} x={x(i)} y={H - P.b + 14} textAnchor="middle" className="askd-ax">{String(l).slice(0, big ? 14 : 9)}</text>
        ))}
        {spec.labels.map((_, i) => (
          <rect key={`h${i}`} x={P.l + step * i} y={P.t} width={step} height={ih} fill="transparent"
                onMouseEnter={() => setHover(i)} />
        ))}
        {hover != null && (
          <g transform={`translate(${Math.min(x(hover) + 8, W - 150)}, ${P.t + 4})`} pointerEvents="none">
            <rect width="142" height={18 + 15 * spec.series.length} rx="6" className="askd-tip" />
            <text x="8" y="14" className="askd-tipt">{String(spec.labels[hover]).slice(0, 20)}</text>
            {spec.series.map((s, si) => (
              <text key={si} x="8" y={29 + si * 15} className="askd-tipt" fill={PALETTE[si % PALETTE.length]}>
                {s.name.slice(0, 12)}: {s.values[hover] == null ? '–' : fmt(s.values[hover])}</text>))}
          </g>
        )}
        {spec.ylabel && <text x={4} y={10} className="askd-ax">{spec.ylabel}</text>}
      </svg>
      {spec.series.length > 1 && (
        <div className="askd-legend">{spec.series.map((s, i) => (
          <span key={s.name}><i style={{ background: PALETTE[i % PALETTE.length] }} />{s.name}</span>))}</div>
      )}
    </figure>
  )
}

// ---------------------------------------------------------------- map
export function MiniMap({ geojson, big }: { geojson?: any; big?: any; children?: any }) {
  const box = useRef(null)
  useEffect(() => {
    if (!geojson?.features?.length || !box.current) return
    const map = L.map(box.current, { zoomControl: true, attributionControl: true, preferCanvas: true })
    L.tileLayer(esriTiles('World_Street_Map'),
      { maxZoom: 19, attribution: '&copy; Esri' }).addTo(map)
    const layer = L.geoJSON(cleanGeojson(geojson) as any, {
      style: { color: '#009DD7', weight: 2.5, fillOpacity: .25 },
      pointToLayer: (_, ll) => L.circleMarker(ll, { radius: 5, color: '#fff', weight: 1.5, fillColor: '#009DD7', fillOpacity: .9 }),
      onEachFeature: (f, l) => {
        const p = f.properties || {}
        const rows = Object.keys(p).slice(0, 8).map(k => `<tr><th title="${escHtml(k)}">${escHtml(caption(k))}</th><td>${escHtml(String(p[k] ?? ''))}</td></tr>`).join('')
        if (rows) l.bindPopup(`<table class="askd-pop">${rows}</table>`)
      },
    }).addTo(map)
    const fit = () => {
      try { map.fitBounds(layer.getBounds(), { padding: [16, 16], maxZoom: 15 }) } catch { map.setView([-1.95, 29.9], 8) }
    }
    fit()
    // the chat panel can be widened, maximised or opened after the map was made: without this the map
    // keeps its first size and the rest of the box stays grey
    const node = box.current
    let w = node.clientWidth
    const ro = new ResizeObserver(() => {
      map.invalidateSize()
      if (Math.abs(node.clientWidth - w) > 40) { w = node.clientWidth; fit() }
    })
    ro.observe(node)
    const t = setTimeout(() => { map.invalidateSize(); fit() }, 250)
    return () => { clearTimeout(t); ro.disconnect(); map.remove() }
  }, [geojson])
  return <div ref={box} className="askd-map" style={{ height: big ? 380 : 230 }} />
}

// ---------------------------------------------------------------- table + CSV
const csvCell = (v) => { const s = String(v ?? ''); return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s }
export function downloadCsv(cols, rows, name) {
  const blob = new Blob(['﻿' + [cols.map(csvCell).join(','), ...rows.map(r => r.map(csvCell).join(','))].join('\r\n')],
    { type: 'text/csv;charset=utf-8' })
  const a = document.createElement('a')
  a.href = URL.createObjectURL(blob)
  a.download = `${(name || 'answer').replace(/[^\w-]+/g, '_').slice(0, 60)}.csv`
  a.click()
  setTimeout(() => URL.revokeObjectURL(a.href), 2000)
}

export function Rows({ cols, rows, total, big }: { cols?: any; rows?: any; total?: any; big?: any; children?: any }) {
  const [all, setAll] = useState(false)
  const limit = all ? rows.length : big ? 25 : 8
  return (
    <div className="askd-table">
      <table>
        <thead><tr>{cols.map(c => <th key={c} title={c}>{caption(c)}</th>)}</tr></thead>
        <tbody>{rows.slice(0, limit).map((r, i) => (
          <tr key={i}>{r.map((v, j) => <td key={j}>{typeof v === 'number' ? fmt(v) : String(v ?? '')}</td>)}</tr>))}
        </tbody>
      </table>
      {rows.length > limit && (
        <button type="button" className="askd-link" onClick={() => setAll(true)}>Show all {rows.length} rows</button>
      )}
      {total > rows.length && <p className="askd-more">First {rows.length} of {fmt(total)} rows - ask a narrower question for the rest.</p>}
    </div>
  )
}
