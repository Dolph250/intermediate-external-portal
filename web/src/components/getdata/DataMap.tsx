import { useEffect, useRef, useState } from 'react'
import { captionsFor } from '../../services/captions'
import L from 'leaflet'
import 'leaflet/dist/leaflet.css'
import Icon from '../Icon'
import { geoImageUrl, geoInfoUrl, geoTileTemplate, getMapLayer, getSample, rasterUrl } from '../../services/api'
import { secureFetch } from '../../store/baseQuery'
import { datasetKind } from './zipDownload'
import type { RasterSource, RasterStyle, Rendered } from './gis'
import { cleanGeojson } from '../cleanGeojson'
import { loadMapPages, MAX_FEATURES } from '../../services/mapPages'

// The "Visualize" sub-tab: a small GIS viewer, organised like ArcGIS Pro's map + Contents pane.
//   - vector datasets: their features (or points from latitude/longitude columns of the sample)
//   - raster datasets: the GeoTIFF drawn in the browser with its bands, colour stretch and pixel
//     values on click
//   - the Layers panel: show/hide, transparency, colour or symbology, legend, zoom to
// Only the portal's own datasets are shown: visitors cannot add their own data.
// The GeoTIFF reader (gis.ts) loads only for raster datasets.
const loadGis = () => import('./gis')

// Basemaps the visitor can choose from. They always load, even when the dataset layer cannot,
// so the visitor can still explore Rwanda on satellite imagery or OpenStreetMap.
// Esri tiles: confirm the terms of use with RSA's ArcGIS Online organisation before launch.
// OpenStreetMap tiles: fine for light use, see https://operations.osmfoundation.org/policies/tiles/
const BASEMAPS = {
  imagery: {
    label: 'Esri World Imagery',
    url: 'https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}',
    options: { maxZoom: 19, attribution: 'Imagery © Esri, Maxar, Earthstar Geographics, and the GIS User Community' },
  },
  osm: {
    label: 'OpenStreetMap',
    url: 'https://tile.openstreetmap.org/{z}/{x}/{y}.png',
    options: { maxZoom: 19, attribution: '© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors' },
  },
}
const LABELS = 'https://server.arcgisonline.com/ArcGIS/rest/services/Reference/World_Boundaries_and_Places/MapServer/tile/{z}/{y}/{x}'
const RWANDA: L.LatLngBoundsExpression = [[-2.84, 28.86], [-1.05, 30.9]]
const STORE = 'rsa-portal-basemap'

const LAT = ['lat', 'latitude', 'y', 'y_coord', 'ycoord', 'lat_dd', 'gps_lat', 'gps_latitude']
const LON = ['lon', 'lng', 'long', 'longitude', 'x', 'x_coord', 'xcoord', 'lon_dd', 'gps_lon', 'gps_long', 'gps_longitude']

const saved = () => { try { return localStorage.getItem(STORE) } catch { return null } }
const esc = (v) => String(v ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c])
const num = (v: number) => (Number.isInteger(v) ? v.toLocaleString() : Math.abs(v) >= 1000 ? v.toFixed(1) : v.toPrecision(4))

// Fallback when the map endpoint has nothing: turn sample rows with latitude/longitude columns
// (or WKT POINT text) into GeoJSON points, so the visitor still sees where the data is.
function pointsFromSample(sample) {
  const cols = (sample?.columns || []).map((c) => String(c))
  const low = cols.map((c) => c.toLowerCase())
  const iLat = low.findIndex((c) => LAT.includes(c))
  const iLon = low.findIndex((c) => LON.includes(c))
  const iWkt = low.findIndex((c, i) => (sample.rows || []).some((r) => /^\s*(SRID=\d+;)?\s*POINT\s*\(/i.test(String(r[i] ?? ''))))
  const fields = cols.filter((_, i) => i !== iLat && i !== iLon && i !== iWkt).slice(0, 6)
  const features = []
  for (const r of sample?.rows || []) {
    let lon, lat
    if (iLat >= 0 && iLon >= 0) { lat = Number(r[iLat]); lon = Number(r[iLon]) }
    else if (iWkt >= 0) {
      const m = String(r[iWkt]).match(/POINT\s*\(\s*(-?[\d.]+)\s+(-?[\d.]+)/i)
      if (m) { lon = Number(m[1]); lat = Number(m[2]) }
    }
    if (!Number.isFinite(lat) || !Number.isFinite(lon) || Math.abs(lat) > 90 || Math.abs(lon) > 180) continue
    const properties = Object.fromEntries(fields.map((f) => [f, r[cols.indexOf(f)]]))
    features.push({ type: 'Feature', geometry: { type: 'Point', coordinates: [lon, lat] }, properties })
  }
  return { type: 'FeatureCollection', features, fields, total: features.length, truncated: false, fromSample: true }
}

// What /geo/map/info says about an image (map_routes.py, as on the internal portal)
interface GeoInfo {
  fqn: string; kind: string; service?: 'image' | 'map' | 'postgis'; extent?: number[] | null
  bands: { index: number; name: string }[]; defaultBands: number[]; presets: { label: string; bands: number[] }[]
  canChooseBands: boolean; note?: string; sourceLabel?: string
}

// One entry in the Contents pane
interface Layer {
  id: string
  name: string
  kind: 'vector' | 'raster'
  origin: 'dataset'
  visible: boolean
  opacity: number
  color?: string
  count?: number
  geomTypes?: string
  src?: RasterSource
  geo?: GeoInfo                  // drawn by the server (internal portal's method): bands, stretch
  bands?: number[]
  stretch?: string
  style?: RasterStyle
  legend?: Rendered['legend']
}

export default function DataMap({ d }: { d?: any; children?: any }) {
  // pop-ups show the catalogue's names for the fields (display name, glossary term), not raw column names
  const caption = captionsFor(d?.columnList)
  const el = useRef(null)
  const map = useRef<L.Map>(null)
  const base = useRef(null)
  const labels = useRef(null)
  const objs = useRef(new Map<string, any>())     // layer id -> Leaflet layer
  const layersRef = useRef<Layer[]>([])
  const zTop = useRef(10)
  const [layers, setLayersState] = useState<Layer[]>([])
  const [open, setOpen] = useState<string | null>(null)        // layer whose settings are shown
  const [info, setInfo] = useState(null)        // what the dataset layer is (FeatureCollection meta or raster)
  const [status, setStatus] = useState('loading') // loading | ready | empty | error
  const [err, setErr] = useState(null)
  const [basemap, setBasemap] = useState(() => (BASEMAPS[saved()] ? saved() : 'imagery'))
  const [showLabels, setShowLabels] = useState(true)
  const kind = datasetKind(d)
  const bounds = useRef(new Map<string, L.LatLngBounds>())   // layers without getBounds (tiles)

  const setLayers = (fn: (l: Layer[]) => Layer[]) => {
    setLayersState((prev) => { const next = fn(prev); layersRef.current = next; return next })
  }
  const patch = (id: string, p: Partial<Layer>) => setLayers((ls) => ls.map((l) => (l.id === id ? { ...l, ...p } : l)))

  // 1. The map and its basemap are created straight away, centred on Rwanda.
  useEffect(() => {
    const m = L.map(el.current, { preferCanvas: true, scrollWheelZoom: false, worldCopyJump: true })
    m.fitBounds(RWANDA)
    m.createPane('rasters').style.zIndex = '350'           // images under features and labels
    m.on('focus click', () => m.scrollWheelZoom.enable())
    m.on('blur mouseout', () => m.scrollWheelZoom.disable())
    m.on('click', (e: L.LeafletMouseEvent) => identify(e.latlng))
    L.control.scale({ imperial: false }).addTo(m)
    map.current = m
    // the tab may have been hidden while the map was created
    const t = setTimeout(() => m.invalidateSize(), 0)
    const ro = typeof ResizeObserver !== 'undefined' ? new ResizeObserver(() => m.invalidateSize()) : null
    ro?.observe(el.current)
    return () => {
      clearTimeout(t); ro?.disconnect(); m.remove(); map.current = null; base.current = null; labels.current = null
      objs.current.clear(); layersRef.current = []
    }
  }, [])

  // 2. Basemap switch (Esri World Imagery with optional labels, or OpenStreetMap).
  useEffect(() => {
    const m = map.current
    if (!m) return
    if (base.current) m.removeLayer(base.current)
    base.current = L.tileLayer(BASEMAPS[basemap].url, BASEMAPS[basemap].options).addTo(m)
    base.current.bringToBack()
    if (labels.current) { m.removeLayer(labels.current); labels.current = null }
    if (basemap === 'imagery' && showLabels) {
      labels.current = L.tileLayer(LABELS, { maxZoom: 19, pane: 'overlayPane', opacity: 0.9 }).addTo(m)
    }
    try { localStorage.setItem(STORE, basemap) } catch {}
  }, [basemap, showLabels])

  // 3. Load the dataset: an image (GeoTIFF read here), or features (from the map endpoint,
  //    else points from the sample rows).
  useEffect(() => {
    let live = true
    setErr(null); setStatus('loading'); setInfo(null)
    removeLayer('dataset')
    if (kind === 'raster') {
      (async () => {
        try {
          // 1. the internal portal's method: the server draws the image (tiles / one picture)
          const gi = await secureFetch(geoInfoUrl(d.fqn))
          if (gi.ok) {
            const g: GeoInfo = await gi.json()
            if (!live) return
            if (g.kind === 'raster') {
              await addGeoRaster('dataset', d.title, g, g.defaultBands?.length ? g.defaultBands : [1], 'percent')
              setInfo({ geo: g }); setStatus('ready')
              fitTo(['dataset'])
              return
            }
          } else if (gi.status !== 404) {
            let msg = `The image could not be loaded (${gi.status}).`
            try { const j = await gi.json(); if (typeof j.detail === 'string') msg = j.detail } catch {}
            throw new Error(msg)
          }
          // 2. older server: a light GeoTIFF read in the browser
          const r = await secureFetch(rasterUrl(d.fqn))
          if (!r.ok) {
            let msg = `The image could not be loaded (${r.status}).`, detail = null
            try { const j = await r.json(); detail = j.detail; if (typeof detail === 'string' && detail !== 'Not Found') msg = detail } catch {}
            if (r.status === 404 && (detail === 'Not Found' || detail === null))
              msg = 'the portal server has not been updated for raster maps yet (public_api.py and data_package.py).'
            throw new Error(msg)
          }
          const buf = await r.arrayBuffer()
          const gis = await loadGis()
          const src = await gis.readGeoTiff(buf, d.name || d.title)
          if (!live) return
          await addRaster('dataset', d.title, src, 'dataset')
          setInfo({ raster: src }); setStatus('ready')
          fitTo(['dataset'])
        } catch (e) {
          if (live) { setErr(e.message || 'The image could not be drawn.'); setStatus('error') }
        }
      })()
      return () => { live = false }
    }
    const show = (fc) => {
      addVector('dataset', d.title, fc, 'dataset', '#009DD7', fc.fields)
      setInfo(fc); setStatus('ready'); fitTo(['dataset'])
    }
    // Nothing to draw as features: ask the map (internal portal's method) whether it is an image
    const asImage = async () => {
      try {
        const gi = await secureFetch(geoInfoUrl(d.fqn))
        if (!gi.ok) return false
        const g: GeoInfo = await gi.json()
        if (!live || g.kind !== 'raster') return false
        await addGeoRaster('dataset', d.title, g, g.defaultBands?.length ? g.defaultBands : [1], 'percent')
        setInfo({ geo: g }); setStatus('ready'); fitTo(['dataset'])
        return true
      } catch { return false }
    }
    const fallback = (why) => getSample(d.fqn)
      .then((s) => pointsFromSample(s))
      .catch(() => null)
      .then(async (fc) => {
        if (!live) return
        if (fc && fc.features.length) show(fc)
        else if (await asImage()) return
        else if (why) { setErr(why); setStatus('error') }
        else setStatus('empty')
      })
    // All features, page by page (services/mapPages.ts): the first page is drawn at once and the
    // next ones are added to the same layer while they arrive.
    let drawn = 0
    const onePage = (fc) => {
      if (!live) return
      if (!drawn) {
        if (!fc.features?.length) return
        show({ ...fc, total: fc.numberMatched ?? undefined, loading: !!fc.next })
      } else {
        const lyr: any = objs.current.get('dataset')
        lyr?.addData?.(cleanGeojson({ type: 'FeatureCollection', features: fc.features || [] }))
      }
      drawn += (fc.features || []).length
      patch('dataset', { count: drawn })
      setInfo((i) => ({ ...(i || {}), total: fc.numberMatched ?? i?.total, loading: !!fc.next && drawn < MAX_FEATURES,
                        truncated: drawn >= MAX_FEATURES && !!fc.next }))
    }
    loadMapPages(d.fqn, (page) => onePage(page), () => live)
      .then((n) => { if (live && !n) fallback(null) })
      .catch((e) => {
        if (!live || drawn) return
        getMapLayer(d.fqn)                       // older portal server without pages
          .then((fc) => { if (!live) return; if (fc?.features?.length) show(fc); else fallback(null) })
          .catch(() => live && fallback(e.message || 'The map layer could not be loaded.'))
      })
    return () => { live = false }
  }, [d.fqn])

  // ---------------------------------------------------------------- layers
  function addVector(id: string, name: string, fc, origin: Layer['origin'], color: string, fields?: string[]) {
    const m = map.current
    if (!m) return
    removeLayer(id)
    const point = { radius: 5, color: '#ffffff', weight: 1.2, fillColor: color, fillOpacity: 0.95, bubblingMouseEvents: false }
    const lyr = L.geoJSON(cleanGeojson(fc) as any, {
      bubblingMouseEvents: false,
      style: () => ({ color: '#FFC20E', weight: 2, fillColor: color, fillOpacity: 0.35 }),
      pointToLayer: (_, latlng) => L.circleMarker(latlng, point),
      onEachFeature: (f, l) => {
        const rows = (fields?.length ? fields : Object.keys(f.properties || {}).slice(0, 12))
          .map((k) => `<tr><th title="${esc(k)}">${esc(caption(k))}</th><td>${esc(f.properties?.[k])}</td></tr>`).join('')
        if (rows) l.bindPopup(`<b class="map-popup-title">${esc(name)}</b><table class="map-popup">${rows}</table>`, { maxWidth: 320 })
      },
    } as any).addTo(m)
    objs.current.set(id, lyr)
    const types = [...new Set((fc.features || []).map((f) => f.geometry?.type).filter(Boolean))].join(', ')
    const entry: Layer = { id, name, kind: 'vector', origin, visible: true, opacity: 1, color, count: (fc.features || []).length, geomTypes: types }
    setLayers((ls) => [entry, ...ls.filter((l) => l.id !== id)])
  }

  async function addRaster(id: string, name: string, src: RasterSource, origin: Layer['origin']) {
    const m = map.current
    if (!m) return
    const gis = await loadGis()
    const style = gis.defaultStyle(src)
    const out = gis.renderRaster(src, style)
    removeLayer(id)
    const ov = L.imageOverlay(out.url, out.bounds, { pane: 'rasters', opacity: 1, interactive: false, className: 'raster-pixels' }).addTo(m)
    ov.setZIndex(zTop.current++)
    objs.current.set(id, ov)
    const entry: Layer = { id, name, kind: 'raster', origin, visible: true, opacity: 1, src, style, legend: out.legend }
    setLayers((ls) => [entry, ...ls.filter((l) => l.id !== id)])
  }

  // An image drawn by the server, as on the internal portal: ArcGIS images as 256 px tiles (only
  // the visible ones are asked for, the browser keeps them), PostGIS images as one picture.
  async function addGeoRaster(id: string, name: string, g: GeoInfo, bands: number[], stretch: string, opacity = 1) {
    const m = map.current
    if (!m) return
    const e = g.extent
    const box = e && e.length === 4 ? L.latLngBounds([e[1], e[0]], [e[3], e[2]]) : null
    let lyr: any
    if (g.service === 'postgis') {
      const r = await secureFetch(geoImageUrl(g.fqn, bands, stretch))
      if (!r.ok) {
        let msg = `The image could not be drawn (${r.status}).`
        try { const j = await r.json(); if (typeof j.detail === 'string') msg = j.detail } catch {}
        throw new Error(msg)
      }
      const h = (r.headers.get('X-Image-Bounds') || '').split(',').map(Number)
      const b = h.length === 4 && h.every(Number.isFinite) ? L.latLngBounds([h[1], h[0]], [h[3], h[2]]) : box
      if (!b) throw new Error('the image came without its location')
      lyr = L.imageOverlay(URL.createObjectURL(await r.blob()), b, { pane: 'rasters', opacity, interactive: false })
      bounds.current.set(id, b)
    } else {
      lyr = L.tileLayer(geoTileTemplate(g.fqn, bands, stretch), {
        pane: 'rasters', opacity, maxZoom: 20, maxNativeZoom: 20, keepBuffer: 4, updateWhenZooming: false,
        ...(box ? { bounds: box.pad(0.05) } : {}),
      } as any)
      if (box) bounds.current.set(id, box)
    }
    removeLayer(id)
    lyr.addTo(m)
    objs.current.set(id, lyr)
    const entry: Layer = { id, name, kind: 'raster', origin: 'dataset', visible: true, opacity, geo: g, bands, stretch }
    setLayers((ls) => [entry, ...ls.filter((l) => l.id !== id)])
  }

  async function setGeoBands(l: Layer, bands: number[], stretch: string) {
    try { await addGeoRaster(l.id, l.name, l.geo, bands, stretch, l.opacity) }
    catch (e) { setErr(e.message); setStatus('error') }
  }

  function removeLayer(id: string) {
    const o = objs.current.get(id)
    if (o && map.current) map.current.removeLayer(o)
    objs.current.delete(id)
    setLayers((ls) => ls.filter((l) => l.id !== id))
  }

  function setVisible(l: Layer, v: boolean) {
    const o = objs.current.get(l.id), m = map.current
    if (o && m) { if (v) o.addTo(m); else m.removeLayer(o) }
    patch(l.id, { visible: v })
  }

  function setOpacity(l: Layer, v: number) {
    const o = objs.current.get(l.id)
    if (l.kind === 'raster') o?.setOpacity(v)
    else o?.setStyle?.({ opacity: v, fillOpacity: 0.35 * v })
    if (l.kind === 'vector') o?.eachLayer?.((x) => x instanceof L.CircleMarker && x.setStyle({ fillOpacity: 0.95 * v, opacity: v }))
    patch(l.id, { opacity: v })
  }

  function setColor(l: Layer, c: string) {
    const o = objs.current.get(l.id)
    o?.eachLayer?.((x) => x.setStyle?.(x instanceof L.CircleMarker ? { fillColor: c } : { fillColor: c }))
    patch(l.id, { color: c })
  }

  async function setStyle(l: Layer, p: Partial<RasterStyle>) {
    const gis = await loadGis()
    const style = { ...l.style, ...p }
    const out = gis.renderRaster(l.src, style)
    objs.current.get(l.id)?.setUrl(out.url)
    patch(l.id, { style, legend: out.legend })
  }

  function fitTo(ids?: string[]) {
    const m = map.current
    if (!m) return
    let b: L.LatLngBounds = null
    for (const l of layersRefOr(ids)) {
      const o = objs.current.get(l)
      const lb = bounds.current.get(l) || o?.getBounds?.()
      if (lb?.isValid()) b = b ? b.extend(lb) : L.latLngBounds(lb.getSouthWest(), lb.getNorthEast())
    }
    // fly (an animation) so the button visibly does something, even from a nearby view
    const target = b?.isValid() ? b : L.latLngBounds(RWANDA as any)
    m.stop()
    m.flyToBounds(target, { padding: [24, 24], maxZoom: 15, duration: 0.6 })
  }
  const layersRefOr = (ids?: string[]) => ids || layersRef.current.filter((l) => l.visible).map((l) => l.id)

  // Identify: pixel values of the visible images under the click (features have their own pop-ups)
  async function identify(latlng: L.LatLng) {
    const rasters = layersRef.current.filter((l) => l.kind === 'raster' && l.visible && l.src)
    if (!rasters.length || !map.current) return
    const gis = await loadGis()
    const parts = []
    for (const l of rasters) {
      const v = gis.pixelAt(l.src, latlng.lat, latlng.lng)
      if (!v) continue
      const rows = v.map((x, i) => `<tr><th>${esc(l.src.bandNames[i])}</th><td>${esc(Number.isFinite(x) ? num(x) : 'no data')}</td></tr>`).join('')
      parts.push(`<b class="map-popup-title">${esc(l.name)}</b><table class="map-popup">${rows}</table>`)
    }
    if (!parts.length) return
    L.popup({ maxWidth: 320 }).setLatLng(latlng)
      .setContent(`${parts.join('')}<div class="map-popup-foot">${latlng.lat.toFixed(5)}, ${latlng.lng.toFixed(5)}</div>`)
      .openOn(map.current)
  }

  const ds = layers.find((l) => l.id === 'dataset')
  const n = layers.find((l) => l.id === 'dataset')?.count ?? (info?.features?.length || 0)
  const src: RasterSource = info?.raster
  return (
    <div className="data-map">
      <div className="map-tools">
        <div className="seg" role="radiogroup" aria-label="Basemap">
          {Object.entries(BASEMAPS).map(([k, b]) => (
            <button key={k} type="button" role="radio" aria-checked={basemap === k} className={basemap === k ? 'on' : ''} onClick={() => setBasemap(k)}>{b.label}</button>
          ))}
        </div>
        {basemap === 'imagery' && (
          <label className="check-line small"><input type="checkbox" checked={showLabels} onChange={(e) => setShowLabels(e.target.checked)} /> Place names and boundaries</label>
        )}
        <button type="button" className="btn btn-sm btn-outline" onClick={() => fitTo()}>{layers.length ? 'Zoom to data' : 'Zoom to Rwanda'}</button>
      </div>

      <div className="gis-layout">
        <div className="map-wrap">
          <div ref={el} className="map-canvas" role="region" aria-label={`Map of ${d.title}`} />
          {status === 'loading' && <div className="map-badge">Loading {d.title} on the map…</div>}
        </div>

        <aside className="gis-panel" aria-label="Layers">
          <div className="gis-panel-head">
            <b><Icon name="layers" size={18} /> Layers</b>
          </div>

          {!layers.length && <p className="muted small gis-empty">{status === 'loading' ? 'Loading…' : 'This dataset has no layer to draw.'}</p>}
          <ul className="gis-layers">
            {layers.map((l) => (
              <li key={l.id} className={l.visible ? '' : 'off'}>
                <div className="gis-row">
                  <input type="checkbox" checked={l.visible} onChange={(e) => setVisible(l, e.target.checked)} aria-label={`Show ${l.name}`} />
                  {l.kind === 'raster'
                    ? <Icon name="image" size={17} className="gis-kind" />
                    : <span className="gis-swatch" style={{ background: l.color }} aria-hidden="true" />}
                  <button type="button" className="gis-name" onClick={() => setOpen(open === l.id ? null : l.id)} aria-expanded={open === l.id}>
                    <span>{l.name}</span>
                    <span className="muted small">
                      This dataset ·{' '}
                      {l.kind === 'raster'
                        ? (l.src ? `${l.src.bands.length} band${l.src.bands.length > 1 ? 's' : ''}`
                          : `Image${l.geo?.bands?.length ? ` · ${l.geo.bands.length} band${l.geo.bands.length > 1 ? 's' : ''}` : ''}`)
                        : `${(l.count || 0).toLocaleString()} features`}
                    </span>
                  </button>
                  <button type="button" className="icon-btn" title="Zoom to layer" aria-label={`Zoom to ${l.name}`} onClick={() => fitTo([l.id])}><Icon name="zoomin" size={17} /></button>
                </div>
                {l.kind === 'raster' && l.legend && <Legend legend={l.legend} />}
                {open === l.id && (
                  <div className="gis-settings">
                    <label className="gis-field">Transparency
                      <input type="range" min={0} max={100} value={Math.round((1 - l.opacity) * 100)}
                             onChange={(e) => setOpacity(l, 1 - Number(e.target.value) / 100)} />
                      <span className="small muted">{Math.round((1 - l.opacity) * 100)}%</span>
                    </label>
                    {l.kind === 'vector' && (
                      <>
                        <label className="gis-field">Colour <input type="color" value={l.color} onChange={(e) => setColor(l, e.target.value)} /></label>
                        {l.geomTypes && <p className="small muted">Geometry: {l.geomTypes}</p>}
                      </>
                    )}
                    {l.kind === 'raster' && l.src && <Symbology l={l} onChange={(p) => setStyle(l, p)} />}
                    {l.kind === 'raster' && l.geo && <GeoBands l={l} onChange={(b, s) => setGeoBands(l, b, s)} />}
                  </div>
                )}
              </li>
            ))}
          </ul>
        </aside>
      </div>

      {status === 'error' && (
        <p className="alert map-note">
          The basemap is ready, but this dataset's {kind === 'raster' ? 'image' : 'layer'} could not be drawn: {err}
        </p>
      )}
      {status === 'empty' && (
        <p className="alert map-note">
          This dataset has no geometry (no map layer and no latitude/longitude columns), so only the basemap is shown.
          Use Preview to see its rows.
        </p>
      )}
      {status === 'ready' && src && (
        <p className="muted small">
          Map preview of the image ({src.width.toLocaleString()} × {src.height.toLocaleString()} px,
          {' '}{src.bands.length} band{src.bands.length > 1 ? 's' : ''}, shown in {src.crsLabel}).
          Click the image to read its pixel values; open the layer in the Layers panel to change bands, stretch and colours.
          Download the GeoTIFF for the full image.
        </p>
      )}
      {status === 'ready' && info?.geo && (
        <p className="muted small">
          {info.geo.note || 'The image is drawn by the server, as on the internal portal.'} Open the layer in the Layers
          panel to change its bands and stretch. Download the GeoTIFF for the full image.
        </p>
      )}
      {status === 'ready' && !src && !info?.geo && ds && (
        <p className="muted small">
          {info.fromSample
            ? `Showing ${n.toLocaleString()} sample rows placed by their coordinates. Download the dataset for all of them.`
            : info.loading
              ? `${n.toLocaleString()}${info.total ? ` of ${info.total.toLocaleString()}` : ''} features loaded… still loading.`
              : info.truncated
                ? `Showing the first ${n.toLocaleString()} of ${(info.total ?? n).toLocaleString()} features (the most a browser can hold). Download the dataset for all of them.`
                : `${(info.total ?? n).toLocaleString()} features.`}{' '}
          Click a feature for details. Scroll to zoom after clicking the map.
        </p>
      )}
    </div>
  )
}

function Legend({ legend }: { legend: Rendered['legend'] }) {
  if (legend.kind === 'ramp') {
    return (
      <div className="gis-legend">
        <span className="gis-ramp" style={{ background: legend.colors }} />
        <span className="gis-ramp-labels small muted"><span>{num(legend.lo)}</span><span>{num(legend.hi)}</span></span>
      </div>
    )
  }
  if (legend.kind === 'rgb') {
    return (
      <div className="gis-legend small">
        {['Red', 'Green', 'Blue'].map((c, i) => <div key={c}><span className={`gis-chan ${c.toLowerCase()}`} />{c}: {legend.bands[i]}</div>)}
      </div>
    )
  }
  return (
    <ul className="gis-legend gis-classes small">
      {legend.items.slice(0, 40).map((it) => <li key={it.value}><span className="gis-swatch" style={{ background: it.color }} />{num(it.value)}</li>)}
    </ul>
  )
}

// Symbology for an image, like ArcGIS Pro: RGB composite, stretched single band, or unique values
function Symbology({ l, onChange }: { l: Layer; onChange: (p: Partial<RasterStyle>) => void }) {
  const [ramps, setRamps] = useState<Record<string, { label: string }>>({})
  useEffect(() => { loadGis().then((g) => setRamps(g.RAMPS)) }, [])
  const s = l.style, src = l.src
  const bands = src.bandNames
  const canUnique = src.stats.some((x) => x.unique)
  const bandSelect = (value: number, set: (i: number) => void, label: string) => (
    <label className="gis-field">{label}
      <select value={value} onChange={(e) => set(Number(e.target.value))}>
        {bands.map((b, i) => <option key={i} value={i}>{b}</option>)}
      </select>
    </label>
  )
  return (
    <>
      <label className="gis-field">Show as
        <select value={s.mode} onChange={(e) => onChange({ mode: e.target.value as RasterStyle['mode'] })}>
          {bands.length >= 3 && <option value="rgb">RGB composite</option>}
          <option value="single">Stretched (one band)</option>
          {canUnique && <option value="unique">Unique values (classes)</option>}
        </select>
      </label>
      {s.mode === 'rgb' && (
        <>
          {bandSelect(s.rgb[0], (i) => onChange({ rgb: [i, s.rgb[1], s.rgb[2]] }), 'Red')}
          {bandSelect(s.rgb[1], (i) => onChange({ rgb: [s.rgb[0], i, s.rgb[2]] }), 'Green')}
          {bandSelect(s.rgb[2], (i) => onChange({ rgb: [s.rgb[0], s.rgb[1], i] }), 'Blue')}
        </>
      )}
      {s.mode !== 'rgb' && bands.length > 1 && bandSelect(s.band, (i) => onChange({ band: i }), 'Band')}
      {s.mode === 'single' && (
        <label className="gis-field">Colour ramp
          <select value={s.ramp} onChange={(e) => onChange({ ramp: e.target.value })}>
            {Object.entries(ramps).map(([k, r]) => <option key={k} value={k}>{r.label}</option>)}
          </select>
        </label>
      )}
      {s.mode !== 'unique' && (
        <label className="gis-field">Stretch
          <select value={s.stretch} onChange={(e) => onChange({ stretch: e.target.value as RasterStyle['stretch'] })}>
            <option value="percent">Percent clip (2% – 98%)</option>
            <option value="minmax">Minimum – maximum</option>
          </select>
        </label>
      )}
      <label className="check-line small"><input type="checkbox" checked={s.hideZero} onChange={(e) => onChange({ hideZero: e.target.checked })} /> Hide 0 values (background)</label>
      <p className="small muted">
        Map preview {src.fullWidth.toLocaleString()} × {src.fullHeight.toLocaleString()} px · {src.crsLabel}
        {src.noData !== null ? ` · no data ${src.noData}` : ''}
      </p>
    </>
  )
}

// Bands and stretch of an image drawn by the server (as on the internal portal)
function GeoBands({ l, onChange }: { l: Layer; onChange: (bands: number[], stretch: string) => void }) {
  const g = l.geo
  if (!g.canChooseBands || !g.bands?.length) {
    return <p className="small muted">{g.note || 'This image is drawn as published; its bands cannot be chosen.'}</p>
  }
  const bands = l.bands || g.defaultBands || [1]
  const rgb = bands.length >= 3
  const pick = (value: number, set: (n: number) => void, label: string) => (
    <label className="gis-field">{label}
      <select value={value} onChange={(e) => set(Number(e.target.value))}>
        {g.bands.map((b) => <option key={b.index} value={b.index}>{b.name}</option>)}
      </select>
    </label>
  )
  return (
    <>
      {g.presets?.length > 0 && (
        <label className="gis-field">Bands
          <select value={g.presets.findIndex((p) => p.bands.join(',') === bands.join(','))}
                  onChange={(e) => { const p = g.presets[Number(e.target.value)]; if (p) onChange(p.bands, l.stretch) }}>
            <option value={-1}>Custom</option>
            {g.presets.map((p, i) => <option key={p.label} value={i}>{p.label}</option>)}
          </select>
        </label>
      )}
      {g.bands.length >= 3 && (
        <label className="gis-field">Show as
          <select value={rgb ? 'rgb' : 'single'}
                  onChange={(e) => onChange(e.target.value === 'rgb' ? (g.defaultBands?.length >= 3 ? g.defaultBands : [1, 2, 3]) : [bands[0]], l.stretch)}>
            <option value="rgb">RGB composite</option>
            <option value="single">One band (grey)</option>
          </select>
        </label>
      )}
      {rgb ? (
        <>
          {pick(bands[0], (n) => onChange([n, bands[1], bands[2]], l.stretch), 'Red')}
          {pick(bands[1], (n) => onChange([bands[0], n, bands[2]], l.stretch), 'Green')}
          {pick(bands[2], (n) => onChange([bands[0], bands[1], n], l.stretch), 'Blue')}
        </>
      ) : g.bands.length > 1 && pick(bands[0], (n) => onChange([n], l.stretch), 'Band')}
      <label className="gis-field">Stretch
        <select value={l.stretch} onChange={(e) => onChange(bands, e.target.value)}>
          <option value="percent">Percent clip</option>
          <option value="stddev">Standard deviation</option>
          <option value="minmax">Minimum – maximum</option>
          <option value="none">None</option>
        </select>
      </label>
      {g.sourceLabel && <p className="small muted">From {g.sourceLabel}</p>}
    </>
  )
}
