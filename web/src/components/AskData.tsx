import { useEffect, useMemo, useRef, useState } from 'react'
import {
  BubbleChatIcon, Cancel01Icon, MinusSignIcon, Maximize01Icon, Minimize01Icon, SentIcon, Attachment01Icon,
  Download04Icon, MapsIcon, Delete02Icon, Clock01Icon, ThumbsUpIcon, ThumbsDownIcon,
} from '@hugeicons/core-free-icons'
import L from 'leaflet'
import 'leaflet/dist/leaflet.css'
import './askdata.css'
import { cleanGeojson } from './cleanGeojson'

// GeoHub AI Assistant ("Ask the data") chat, shared by the GeoHub portal and the public data portal.
// The server (assistant_api.py) writes read-only SQL over the catalogued tables with GPT,
// or the MCP catalogue search, and returns an answer, rows, a chart and map
// features. This panel can be minimised, maximised, switch model and attach an image.
//
// props: ask({q, model, image, history, session, portal}) -> Promise<reply>, models() -> Promise<{models}>,
//        loadHistory(session) -> Promise<{turns}>, rate(id, value) (optional, chat history on the server),
//        portal ('geohub' | 'public'), title, subtitle, suggestions, onMap(geojson, title) (optional)

// its own key: both portals can be served from one address (CENFRI: localhost:18090), and must not
// share conversations
const STORE = 'rsa-portal.askdata'
const read = () => { try { return JSON.parse(localStorage.getItem(STORE)) || {} } catch { return {} } }
const write = (v) => { try { localStorage.setItem(STORE, JSON.stringify({ ...read(), ...v })) } catch { /* private mode */ } }
// readable column captions (folder_path -> Folder path); the raw name stays as a tooltip
const caption = (k: string) => { const t = String(k || '').replace(/_+/g, ' ').replace(/([a-z])([A-Z])/g, '$1 $2').trim()
  return t ? t.charAt(0).toUpperCase() + t.slice(1) : k }
// map pop-ups are HTML: field names and values are escaped
const escHtml = (v: string) => String(v).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c] as string))
const newSession = () => `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`

// Hugeicons (free stroke-rounded set)
const I = {
  chat: BubbleChatIcon, close: Cancel01Icon, min: MinusSignIcon, max: Maximize01Icon, restore: Minimize01Icon,
  send: SentIcon, clip: Attachment01Icon, down: Download04Icon, map: MapsIcon, trash: Delete02Icon,
  clock: Clock01Icon, up: ThumbsUpIcon, down2: ThumbsDownIcon,
}
const Svg = ({ d, size = 18 }: { d?: any; size?: any; children?: any }) => (
  <svg viewBox="0 0 24 24" width={size} height={size} fill="none" aria-hidden="true">
    {(d as readonly (readonly [string, Record<string, any>])[]).map(([Tag, a]: any, i: number) => <Tag {...a} key={i} />)}
  </svg>
)

// ---------------------------------------------------------------- answer text (light Markdown)
function Text({ text }: { text?: any; children?: any }) {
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
const datasetHref = (fqn: string) => `${import.meta.env.BASE_URL}datasets/${encodeURIComponent(fqn)}`

// ---------------------------------------------------------------- chart (bar / line / pie)
const PALETTE = ['#009DD7', '#F7941D', '#3BB273', '#7A5CC8', '#E5484D', '#1D7FB0', '#C9A227', '#2BB3A3']
const fmt = (v) => (Math.abs(v) >= 1000 ? v.toLocaleString(undefined, { maximumFractionDigits: 0 })
  : Math.round(v * 100) / 100).toString()

function Chart({ spec, big }: { spec?: any; big?: any; children?: any }) {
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
function MiniMap({ geojson, big }: { geojson?: any; big?: any; children?: any }) {
  const box = useRef(null)
  useEffect(() => {
    if (!geojson?.features?.length || !box.current) return
    const map = L.map(box.current, { zoomControl: true, attributionControl: true, preferCanvas: true })
    L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/{z}/{y}/{x}',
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
function downloadCsv(cols, rows, name) {
  const blob = new Blob(['﻿' + [cols.map(csvCell).join(','), ...rows.map(r => r.map(csvCell).join(','))].join('\r\n')],
    { type: 'text/csv;charset=utf-8' })
  const a = document.createElement('a')
  a.href = URL.createObjectURL(blob)
  a.download = `${(name || 'answer').replace(/[^\w-]+/g, '_').slice(0, 60)}.csv`
  a.click()
  setTimeout(() => URL.revokeObjectURL(a.href), 2000)
}

function Rows({ cols, rows, total, big }: { cols?: any; rows?: any; total?: any; big?: any; children?: any }) {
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

// ---------------------------------------------------------------- images
// Big photos are shrunk in the browser (longest side 1600 px, JPEG) before they are sent.
function shrink(file) {
  return new Promise((resolve, reject) => {
    if (!/^image\//.test(file.type)) { reject(new Error('Attach an image (PNG or JPEG).')); return }
    const img = new Image()
    img.onload = () => {
      const k = Math.min(1, 1600 / Math.max(img.width, img.height))
      const c = document.createElement('canvas')
      c.width = Math.round(img.width * k); c.height = Math.round(img.height * k)
      c.getContext('2d').drawImage(img, 0, 0, c.width, c.height)
      URL.revokeObjectURL(img.src)
      resolve(c.toDataURL('image/jpeg', 0.85))
    }
    img.onerror = () => reject(new Error('That image could not be read.'))
    img.src = URL.createObjectURL(file)
  })
}

// ---------------------------------------------------------------- panel
export default function AskData({ ask, models, loadHistory, rate, portal = 'geohub', title = 'GeoHub AI Assistant',
  subtitle = 'Answers from the catalogued tables', suggestions = [], onMap, canDownload }: { ask?: any; models?: any; loadHistory?: any; rate?: any; portal?: any; title?: any; subtitle?: any; suggestions?: any; onMap?: any; canDownload?: (turn: any) => Promise<boolean> | boolean; children?: any }) {
  const saved = useMemo(read, [])
  const [session, setSession] = useState(() => saved.session || newSession())
  const [restored, setRestored] = useState(false)
  const [past, setPast] = useState(() => (Array.isArray(saved.sessions) ? saved.sessions : []))   // [{id, title, at}]
  const [showPast, setShowPast] = useState(false)
  const [view, setView] = useState('closed')                 // closed | open | max | min
  const [model, setModel] = useState(saved.model && saved.model !== 'llama' ? saved.model : 'auto')
  const [options, setOptions] = useState(null)
  const [turns, setTurns] = useState([])
  const [q, setQ] = useState('')
  const [image, setImage] = useState(null)
  const [busy, setBusy] = useState(false)
  const [note, setNote] = useState(null)
  const end = useRef(null)
  const file = useRef(null)
  const input = useRef(null)
  const big = view === 'max'

  useEffect(() => { if (view !== 'closed' && !options) models?.().then(setOptions).catch(() => setOptions({ models: [] })) }, [view, options, models])
  useEffect(() => { write({ session }) }, [session])
  // Reopen the last conversation (kept in the portal database) the first time the panel opens
  useEffect(() => {
    if (view === 'closed' || restored || !loadHistory) return
    setRestored(true)
    loadHistory(session).then(h => {
      if (!h?.turns?.length) return
      setTurns(t => t.length ? t : h.turns.flatMap(x => [{ me: true, text: x.q }, { ...x }]))
    }).catch(() => {})
  }, [view, restored, loadHistory, session])
  const newChat = () => { setTurns([]); setSession(newSession()); setShowPast(false) }
  // this browser's earlier conversations (their questions and answers are on the server)
  const remember = (title) => setPast(p => {
    if (p.some(x => x.id === session)) return p
    const next = [{ id: session, title: title.slice(0, 80), at: Date.now() }, ...p].slice(0, 30)
    write({ sessions: next })
    return next
  })
  const openPast = async (id) => {
    setShowPast(false)
    if (id === session) return
    setSession(id); setTurns([])
    try {
      const h = await loadHistory?.(id)
      setTurns((h?.turns || []).flatMap(x => [{ me: true, text: x.q }, { ...x }]))
    } catch (e) { setTurns([{ error: `That conversation could not be loaded (${e.message}).` }]) }
  }
  const vote = (i, value) => {
    setTurns(t => t.map((x, j) => (j === i ? { ...x, feedback: x.feedback === value ? null : value } : x)))
    const id = turns[i]?.id
    if (id && rate) rate(id, turns[i].feedback === value ? 0 : value).catch(() => {})
  }
  useEffect(() => { end.current?.scrollIntoView({ block: 'end' }) }, [turns, busy, view])
  useEffect(() => {
    const esc = (e) => { if (e.key === 'Escape' && view === 'max') setView('open') }
    window.addEventListener('keydown', esc)
    return () => window.removeEventListener('keydown', esc)
  }, [view])
  useEffect(() => { document.body.classList.toggle('askd-lock', view === 'max'); return () => document.body.classList.remove('askd-lock') }, [view])

  const pickModel = (m) => { setModel(m); write({ model: m }) }
  const openAs = (v) => { setView(v); if (v === 'open' || v === 'max') write({ max: v === 'max' }); setTimeout(() => input.current?.focus(), 50) }

  const attach = async (f) => {
    if (!f) return
    try { setImage(await shrink(f)); setNote(null) } catch (e) { setNote(e.message) }
  }

  const send = async (text?: string) => {
    const question = (text ?? q).trim()
    if ((!question && !image) || busy) return
    const img = image
    setQ(''); setImage(null); setNote(null); setBusy(true)
    setTurns(t => [...t, { me: true, text: question || 'What does this image show?', image: img }])
    remember(question || 'Image question')
    const history = turns.filter(t => !t.me && !t.error).slice(-4).map(t => ({ q: t.q, sql: t.sql, answer: t.answer }))
    try {
      const r = await ask({ q: question, model, image: img, history, session, portal })
      setTurns(t => [...t, { ...r, q: question }])
      // a question that asks for a map opens the big map window by itself
      if (r.geojson?.features?.length && onMap && !big && /\bmaps?\b|\bwhere\b|\blocat/i.test(question || ''))
        onMap(r.geojson, r.title || question)
    } catch (e) {
      setTurns(t => [...t, { error: e.message || 'The assistant is not available right now.' }])
    } finally { setBusy(false) }
  }

  const onPaste = (e) => {
    const item = [...(e.clipboardData?.items || [])].find(i => i.type.startsWith('image/'))
    if (item) { e.preventDefault(); attach(item.getAsFile()) }
  }

  if (view === 'closed') {
    return (
      <button type="button" className="askd-fab" onClick={() => openAs(saved.max ? 'max' : 'open')} aria-label={title}>
        <Svg d={I.chat} size={26} />
      </button>
    )
  }
  if (view === 'min') {
    return (
      <button type="button" className="askd-pill" onClick={() => openAs('open')} aria-label={`Open ${title}`}>
        <Svg d={I.chat} /> <span>{title}</span>{busy && <i className="askd-dot" />}
        {turns.length > 0 && <em>{turns.filter(t => !t.me).length}</em>}
      </button>
    )
  }

  const avail = options?.models || []
  // questions built by the server from the datasets this portal may answer about (each gives a
  // result); the portal's own list until they arrive
  const chips: string[] = options?.suggestions?.length ? options.suggestions : suggestions
  return (
    <>
      {big && <div className="askd-scrim" onClick={() => setView('open')} />}
      <section className={`askd ${big ? 'askd-max' : ''}`} role="dialog" aria-label={title}>
        <header className="askd-head">
          <div className="askd-title">
            <b>{title}</b>
            <span>{subtitle}</span>
          </div>
          <label className="askd-model" title="Which language model answers">
            <span className="sr-only">Model</span>
            <select value={model} onChange={e => pickModel(e.target.value)}>
              {(avail.length ? avail : [{ id: 'auto', label: 'Auto', available: true },
                { id: 'gpt', label: 'GPT-4o' }, { id: 'mcp', label: 'MCP (catalogue search)' }]).map(m => (
                <option key={m.id} value={m.id} disabled={m.available === false}>
                  {m.label}{m.available === false ? ' (not set up)' : ''}</option>))}
            </select>
          </label>
          <div className="askd-tools">
            {loadHistory && (
              <button type="button" onClick={() => setShowPast(v => !v)} title="Earlier conversations" aria-label="Earlier conversations"
                      aria-expanded={showPast} className={showPast ? 'on' : ''}><Svg d={I.clock} /></button>
            )}
            <button type="button" onClick={() => setView('min')} title="Minimise" aria-label="Minimise"><Svg d={I.min} /></button>
            <button type="button" onClick={() => openAs(big ? 'open' : 'max')} title={big ? 'Restore size' : 'Maximise'}
                    aria-label={big ? 'Restore size' : 'Maximise'}><Svg d={big ? I.restore : I.max} /></button>
            <button type="button" onClick={() => setView('closed')} title="Close" aria-label="Close"><Svg d={I.close} /></button>
          </div>
        </header>
        <p className="askd-warn" role="note"><b>Under development.</b> This AI assistant is not yet fully validated and
          can make mistakes. Check important answers against the dataset before you use them.</p>
        {(() => { const m = avail.find(x => x.id === model); return m?.detail && <p className="askd-modelnote">{m.detail}</p> })()}

        {showPast && (
          <div className="askd-past" role="dialog" aria-label="Earlier conversations">
            <div className="askd-past-head"><b>Earlier conversations</b>
              <button type="button" className="askd-link" onClick={newChat}>+ New chat</button></div>
            {past.length === 0 && <p className="muted">No earlier conversations in this browser yet.</p>}
            <ul>{past.map(p => (
              <li key={p.id}><button type="button" className={p.id === session ? 'on' : ''} onClick={() => openPast(p.id)}>
                <span>{p.title}</span><em>{new Date(p.at).toLocaleString()}</em></button></li>))}</ul>
          </div>
        )}

        <div className="askd-body">
          {!turns.length && (
            <div className="askd-intro">
              <p>Ask in plain language: counts, totals, lengths, comparisons, “show … on a map”. Answers come with
                a table, a chart when it helps, and the SQL that produced them. You can also attach an image
                (a map, chart or table screenshot) and ask about it.</p>
              <div className="askd-chips">{chips.map(s => (
                <button type="button" key={s} onClick={() => send(s)}>{s}</button>))}</div>
            </div>
          )}

          {turns.map((t, i) => t.me ? (
            <div key={i} className="askd-me">
              {t.image && <img src={t.image} alt="Attached" />}
              <p>{t.text}</p>
            </div>
          ) : t.error ? (
            <div key={i} className="askd-bot askd-err"><p>{t.error}</p></div>
          ) : (
            <div key={i} className="askd-bot">
              {t.notice && <p className="askd-notice">{t.notice}</p>}
              <div className="askd-answer"><Text text={t.answer} /></div>
              {t.chart && <Chart spec={t.chart} big={big} />}
              {t.geojson?.features?.length > 0 && <MiniMap geojson={t.geojson} big={big} />}
              {t.rows?.length > 0 && t.columns?.length > 0 && <Rows cols={t.columns} rows={t.rows} total={t.totalRows} big={big} />}
              {t.datasets?.length > 0 && (
                <ul className="askd-datasets">{t.datasets.map(d => (
                  <li key={d.fqn}><a href={datasetHref(d.fqn)}><Svg d={I.map} size={14} /> Open dataset: {d.title}</a>{d.description && <span>{d.description}</span>}</li>))}
                </ul>)}
              {t.requestable?.length > 0 && (
                <div className="askd-request">
                  {t.requestable.map(r => (
                    <a key={r.title} className="askd-request-btn" href={`${import.meta.env.BASE_URL}${String(r.link || '').replace(/^\//, '')}`}>
                      <Svg d={I.down} size={14} /> Request this dataset: {r.title}</a>))}
                </div>)}
              <div className="askd-meta">
                {t.rows?.length > 0 && (
                  <button type="button" className="askd-link" onClick={async () => {
                    // the portal may require access to the source datasets before the file is saved
                    if (canDownload && !(await canDownload(t))) return
                    downloadCsv(t.columns, t.rows, t.title || t.q)
                  }}>
                    <Svg d={I.down} size={14} /> CSV</button>)}
                {t.geojson?.features?.length > 0 && onMap && (
                  <button type="button" className="askd-link" onClick={() => onMap(t.geojson, t.title || t.q)}>
                    <Svg d={I.map} size={14} /> Big map</button>)}
                {t.sql && <details><summary>SQL</summary><code>{t.sql}</code></details>}
                {t.id && rate && (
                  <span className="askd-vote" role="group" aria-label="Was this answer right?">
                    <button type="button" className={t.feedback === 1 ? 'on' : ''} onClick={() => vote(i, 1)}
                            title="Right answer" aria-pressed={t.feedback === 1}><Svg d={I.up} size={14} /></button>
                    <button type="button" className={t.feedback === -1 ? 'on bad' : ''} onClick={() => vote(i, -1)}
                            title="Wrong or unhelpful answer" aria-pressed={t.feedback === -1}><Svg d={I.down2} size={14} /></button>
                  </span>
                )}
                <span className="askd-badge" title={t.engine === 'files' ? 'Answered from the exported layers' : 'Answered from PostGIS'}>
                  {t.provider}{t.secs != null ? <span title={t.steps ? Object.entries(t.steps).map(([k, v]) => `${k}: ${v}s`).join(' · ') : undefined}>{` · ${t.secs}s`}</span> : ''}</span>
              </div>
            </div>
          ))}
          {busy && <div className="askd-bot askd-typing" aria-label="Thinking"><span /><span /><span /></div>}
          <div ref={end} />
        </div>

        {turns.length > 0 && !busy && (
          <div className="askd-chips askd-chips-row">
            <button type="button" onClick={newChat} title="Start a new conversation"><Svg d={I.trash} size={14} /> New chat</button>
            {chips.slice(0, 3).map(s => <button type="button" key={s} onClick={() => send(s)}>{s}</button>)}
          </div>
        )}

        <form className="askd-input" onSubmit={e => { e.preventDefault(); send() }}
              onDragOver={e => e.preventDefault()} onDrop={e => { e.preventDefault(); attach(e.dataTransfer.files?.[0]) }}>
          {image && (
            <div className="askd-thumb"><img src={image} alt="Image to send" />
              <button type="button" onClick={() => setImage(null)} aria-label="Remove image"><Svg d={I.close} size={12} /></button></div>
          )}
          {note && <p className="askd-err askd-note">{note}</p>}
          <div className="askd-row">
            <button type="button" className="askd-attach" onClick={() => file.current?.click()}
                    title="Attach an image (or paste / drop one)" aria-label="Attach an image"><Svg d={I.clip} /></button>
            <input ref={file} type="file" accept="image/*" hidden onChange={e => { attach(e.target.files?.[0]); e.target.value = '' }} />
            <textarea ref={input} rows={1} value={q} placeholder="Ask about Rwanda infrastructure…"
                      onChange={e => setQ(e.target.value)} onPaste={onPaste}
                      onKeyDown={e => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); send() } }} />
            <button type="submit" className="askd-send" disabled={busy || (!q.trim() && !image)} aria-label="Send">
              <Svg d={I.send} /></button>
          </div>
        </form>
      </section>
    </>
  )
}
