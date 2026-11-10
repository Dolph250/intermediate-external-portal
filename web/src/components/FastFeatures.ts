import L from 'leaflet'
import { humanize } from '../services/captions'

// FastFeatures: draws tens of thousands of GeoJSON features on ONE canvas, without making a
// Leaflet object per feature (that is what took seconds). Coordinates are projected once; every
// pan / zoom only repaints. A click finds the feature under the mouse and opens its popup.
//
//   const layer = new FastFeatures(features, { color }).addTo(map)
//   layer.setFilter(f => ...)     // e.g. the year slider; repaints at once
//   layer.getBounds()

type Feat = GeoJSON.Feature
export type ColMeta = { unit?: string; tags?: string[]; terms?: string[]; label?: string }
interface Part { kind: 0 | 1 | 2; xy: Float64Array; rings?: number[] }   // 0 point, 1 line, 2 polygon
interface Item { f: Feat; parts: Part[]; box: [number, number, number, number] }

const P0 = (lng: number, lat: number) => {                 // Web Mercator pixels at zoom 0
  const p = L.CRS.EPSG3857.latLngToPoint(L.latLng(lat, lng), 0)
  return [p.x, p.y]
}

function prepare(f: Feat): Item | null {
  const parts: Part[] = []
  const add = (g: any) => {
    if (!g) return
    const c = g.coordinates
    switch (g.type) {
      case 'Point': parts.push({ kind: 0, xy: new Float64Array(P0(c[0], c[1])) }); break
      case 'MultiPoint': c.forEach((p: number[]) => parts.push({ kind: 0, xy: new Float64Array(P0(p[0], p[1])) })); break
      case 'LineString': parts.push(line(c)); break
      case 'MultiLineString': c.forEach((l: number[][]) => parts.push(line(l))); break
      case 'Polygon': parts.push(poly(c)); break
      case 'MultiPolygon': c.forEach((p: number[][][]) => parts.push(poly(p))); break
      case 'GeometryCollection': (g.geometries || []).forEach(add); break
    }
  }
  const line = (c: number[][]): Part => {
    const xy = new Float64Array(c.length * 2)
    c.forEach((p, i) => { const q = P0(p[0], p[1]); xy[2 * i] = q[0]; xy[2 * i + 1] = q[1] })
    return { kind: 1, xy }
  }
  const poly = (rs: number[][][]): Part => {
    const n = rs.reduce((a, r) => a + r.length, 0)
    const xy = new Float64Array(n * 2), rings: number[] = []
    let k = 0
    rs.forEach(r => { rings.push(k); r.forEach(p => { const q = P0(p[0], p[1]); xy[2 * k] = q[0]; xy[2 * k + 1] = q[1]; k++ }) })
    return { kind: 2, xy, rings }
  }
  add(f.geometry)
  if (!parts.length) return null
  let x1 = Infinity, y1 = Infinity, x2 = -Infinity, y2 = -Infinity
  for (const p of parts) for (let i = 0; i < p.xy.length; i += 2) {
    const x = p.xy[i], y = p.xy[i + 1]
    if (x < x1) x1 = x; if (x > x2) x2 = x; if (y < y1) y1 = y; if (y > y2) y2 = y
  }
  return { f, parts, box: [x1, y1, x2, y2] }
}

export default class FastFeatures extends L.Layer {
  private items: Item[]
  private shown: Item[]
  private canvas!: HTMLCanvasElement
  private color: string
  private _map2!: L.Map
  private frame = 0

  // Column details from the catalogue (unit, tags, glossary terms), shown in the popup
  private meta: () => Record<string, ColMeta> | null

  constructor(features: Feat[], opts: { color: string; meta?: () => Record<string, ColMeta> | null }) {
    super()
    this.items = features.map(prepare).filter(Boolean) as Item[]
    this.shown = this.items
    this.color = opts.color
    this.meta = opts.meta || (() => null)
  }

  onAdd(map: L.Map) {
    this._map2 = map
    if (!map.getPane('fastFeatures')) {
      const pane = map.createPane('fastFeatures')
      pane.style.zIndex = '550'                        // above the basemap labels
      pane.style.pointerEvents = 'none'
    }
    this.canvas = L.DomUtil.create('canvas', 'leaflet-zoom-hide') as HTMLCanvasElement
    map.getPane('fastFeatures')!.appendChild(this.canvas)
    map.on('moveend zoomend resize viewreset', this.redraw, this)
    map.on('click', this.onClick, this)
    map.on('mousemove', this.onMove, this)
    this.redraw()
    return this
  }

  onRemove(map: L.Map) {
    map.off('moveend zoomend resize viewreset', this.redraw, this)
    map.off('click', this.onClick, this)
    map.off('mousemove', this.onMove, this)
    this.canvas.remove()
    cancelAnimationFrame(this.frame)
    return this
  }

  private keep: ((f: Feat) => boolean) | null = null

  setFilter(keep: ((f: Feat) => boolean) | null) {
    this.keep = keep
    this.shown = keep ? this.items.filter(i => keep(i.f)) : this.items
    this.redraw()
    return this.shown.length
  }

  // more features (the next page): prepared and painted without touching the ones already there
  addFeatures(features: Feat[]) {
    for (const f of features) { const it = prepare(f); if (it) this.items.push(it) }   // no copy of the list
    this.shown = this.keep ? this.items.filter(i => this.keep!(i.f)) : this.items
    this.redraw()
    return this.items.length
  }

  get count() { return this.items.length }

  getBounds(): L.LatLngBounds | null {
    let x1 = Infinity, y1 = Infinity, x2 = -Infinity, y2 = -Infinity
    for (const { box } of this.items) {
      if (box[0] < x1) x1 = box[0]; if (box[2] > x2) x2 = box[2]
      if (box[1] < y1) y1 = box[1]; if (box[3] > y2) y2 = box[3]
    }
    if (!isFinite(x1)) return null
    const a = L.CRS.EPSG3857.pointToLatLng(L.point(x1, y2), 0), b = L.CRS.EPSG3857.pointToLatLng(L.point(x2, y1), 0)
    return L.latLngBounds(a, b)
  }

  redraw() {
    cancelAnimationFrame(this.frame)
    this.frame = requestAnimationFrame(() => this.paint())
  }

  // screen position of zoom-0 pixels: x * scale - ox
  private view() {
    const map = this._map2
    const size = map.getSize()
    const topLeft = map.containerPointToLayerPoint([0, 0])
    const origin = map.getPixelOrigin()
    const scale = Math.pow(2, map.getZoom())
    return { size, topLeft, scale, ox: origin.x + topLeft.x, oy: origin.y + topLeft.y }
  }

  private paint() {
    const map = this._map2
    if (!map) return
    const { size, topLeft, scale, ox, oy } = this.view()
    const dpr = window.devicePixelRatio || 1
    const c = this.canvas
    c.width = size.x * dpr; c.height = size.y * dpr
    c.style.width = size.x + 'px'; c.style.height = size.y + 'px'
    L.DomUtil.setPosition(c, topLeft)
    const g = c.getContext('2d')!
    g.setTransform(dpr, 0, 0, dpr, 0, 0)
    g.clearRect(0, 0, size.x, size.y)
    const pad = 8 / scale
    const vx1 = ox / scale - pad, vy1 = oy / scale - pad
    const vx2 = (ox + size.x) / scale + pad, vy2 = (oy + size.y) / scale + pad
    const visible = this.shown.filter(({ box }) => box[2] >= vx1 && box[0] <= vx2 && box[3] >= vy1 && box[1] <= vy2)

    // polygons (fill + outline), lines, then points on top
    g.lineJoin = 'round'; g.lineCap = 'round'
    // Large layers stay responsive: vertices closer than ~0.7 px to the last drawn one are skipped
    // (at country zoom a village outline needs a handful of points, not hundreds), and a shape
    // smaller than ~2 px is drawn as a dot.
    const tiny: number[] = []
    const small = 2 / scale
    const isTiny = (it: Item) => it.parts[0].kind !== 0 && it.box[2] - it.box[0] < small && it.box[3] - it.box[1] < small
    g.beginPath()
    for (const it of visible) {
      if (isTiny(it)) {
        tiny.push(it.box[0] * scale - ox, it.box[1] * scale - oy); continue
      }
      for (const p of it.parts) if (p.kind === 2) {
        const r = p.rings!, n = p.xy.length / 2
        for (let k = 0; k < r.length; k++) {
          const end = k + 1 < r.length ? r[k + 1] : n
          let lx = 0, ly = 0
          for (let i = r[k]; i < end; i++) {
            const x = p.xy[2 * i] * scale - ox, y = p.xy[2 * i + 1] * scale - oy
            if (i === r[k]) { g.moveTo(x, y); lx = x; ly = y }
            else if (i === end - 1 || Math.abs(x - lx) + Math.abs(y - ly) > 0.7) { g.lineTo(x, y); lx = x; ly = y }
          }
          g.closePath()
        }
      }
    }
    g.fillStyle = this.color; g.globalAlpha = 0.18; g.fill('evenodd')
    g.globalAlpha = 0.95; g.strokeStyle = this.color; g.lineWidth = 1.6; g.stroke()

    g.beginPath()
    for (const it of visible) {
      if (isTiny(it)) continue
      for (const p of it.parts) if (p.kind === 1) {
        let lx = 0, ly = 0
        const last = p.xy.length - 2
        for (let i = 0; i < p.xy.length; i += 2) {
          const x = p.xy[i] * scale - ox, y = p.xy[i + 1] * scale - oy
          if (i === 0) { g.moveTo(x, y); lx = x; ly = y }
          else if (i === last || Math.abs(x - lx) + Math.abs(y - ly) > 0.7) { g.lineTo(x, y); lx = x; ly = y }
        }
      }
    }
    g.lineWidth = 2.4; g.stroke()
    if (tiny.length) {
      g.globalAlpha = 0.9; g.fillStyle = this.color
      for (let i = 0; i < tiny.length; i += 2) g.fillRect(tiny[i] - 1, tiny[i + 1] - 1, 2, 2)
    }

    const pts: number[] = []
    for (const it of visible) for (const p of it.parts) if (p.kind === 0) pts.push(p.xy[0] * scale - ox, p.xy[1] * scale - oy)
    if (pts.length) {
      const r = pts.length / 2 > 20000 ? 3 : 4.5
      g.beginPath()
      for (let i = 0; i < pts.length; i += 2) { g.moveTo(pts[i] + r, pts[i + 1]); g.arc(pts[i], pts[i + 1], r, 0, Math.PI * 2) }
      g.globalAlpha = 0.95; g.fillStyle = this.color; g.fill()
      g.globalAlpha = 1; g.strokeStyle = '#fff'; g.lineWidth = 1.2; g.stroke()
    }
    g.globalAlpha = 1
  }

  // the feature under a screen point (points and lines within a few pixels, polygons containing it)
  private hit(cp: L.Point): Feat | null {
    const { scale, ox, oy } = this.view()
    const x = (cp.x + ox) / scale, y = (cp.y + oy) / scale
    const tol = 7 / scale
    let best: Feat | null = null, bestD = Infinity
    for (let k = this.shown.length - 1; k >= 0; k--) {
      const it = this.shown[k], b = it.box
      if (x < b[0] - tol || x > b[2] + tol || y < b[1] - tol || y > b[3] + tol) continue
      for (const p of it.parts) {
        if (p.kind === 0) {
          const d = Math.hypot(p.xy[0] - x, p.xy[1] - y)
          if (d <= tol && d < bestD) { best = it.f; bestD = d }
        } else if (p.kind === 1) {
          for (let i = 0; i + 3 < p.xy.length; i += 2) {
            const d = segDist(x, y, p.xy[i], p.xy[i + 1], p.xy[i + 2], p.xy[i + 3])
            if (d <= tol && d < bestD) { best = it.f; bestD = d }
          }
        } else if (bestD === Infinity && inPoly(x, y, p)) { best = it.f; bestD = tol }
      }
    }
    return best
  }

  private onClick(e: L.LeafletMouseEvent) {
    const f = this.hit(e.containerPoint)
    if (!f) return
    const meta = this.meta() || {}
    const rows = Object.entries<any>(f.properties || {})
      .map(([k, v]) => {
        const m = meta[k] || meta[k.toLowerCase()]
        const chips = m ? [...(m.tags || []).map(t => `<span class="pop-tag" title="${esc(t)}">${esc(t.split('.').pop())}</span>`),
                           ...(m.terms || []).map(t => `<span class="pop-term" title="Glossary term ${esc(t)}">${esc(t.split('.').pop())}</span>`)].join('') : ''
        const unit = m?.unit && v !== null && v !== undefined && v !== '' ? ` <i class="pop-unit">${esc(m.unit)}</i>` : ''
        return `<tr><td title="${esc(k)}">${esc(m?.label || humanize(k))}${chips ? `<div class="pop-chips">${chips}</div>` : ''}</td><td>${esc(v ?? '')}${unit}</td></tr>`
      }).join('')
    L.popup({ maxWidth: 420 }).setLatLng(e.latlng).setContent(`<div class="pop-wrap"><table class="pop">${rows}</table></div>`).openOn(this._map2)
  }

  private onMove(e: L.LeafletMouseEvent) {
    if (this.shown.length > 60000) return                // keep very large layers smooth
    this._map2.getContainer().style.cursor = this.hit(e.containerPoint) ? 'pointer' : ''
  }
}

const esc = (v: any) => String(v).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' } as any)[c])

function segDist(px: number, py: number, ax: number, ay: number, bx: number, by: number) {
  const dx = bx - ax, dy = by - ay, l = dx * dx + dy * dy
  const t = l ? Math.max(0, Math.min(1, ((px - ax) * dx + (py - ay) * dy) / l)) : 0
  return Math.hypot(px - (ax + t * dx), py - (ay + t * dy))
}

function inPoly(x: number, y: number, p: Part) {
  let inside = false
  const r = p.rings!, n = p.xy.length / 2
  for (let k = 0; k < r.length; k++) {
    const end = k + 1 < r.length ? r[k + 1] : n
    for (let i = r[k], j = end - 1; i < end; j = i++) {
      const xi = p.xy[2 * i], yi = p.xy[2 * i + 1], xj = p.xy[2 * j], yj = p.xy[2 * j + 1]
      if ((yi > y) !== (yj > y) && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) inside = !inside
    }
  }
  return inside
}
