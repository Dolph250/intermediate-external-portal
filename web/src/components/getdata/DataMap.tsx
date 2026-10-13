import { useEffect, useRef, useState } from 'react'
import L from 'leaflet'
import 'leaflet/dist/leaflet.css'
import { getMapLayer, getSample } from '../../services/api'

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

export default function DataMap({ d }: { d?: any; children?: any }) {
  const el = useRef(null)
  const map = useRef(null)
  const base = useRef(null)
  const labels = useRef(null)
  const data = useRef(null)
  const [layer, setLayer] = useState(null)       // FeatureCollection once loaded
  const [status, setStatus] = useState('loading') // loading | ready | empty | error
  const [err, setErr] = useState(null)
  const [basemap, setBasemap] = useState(() => (BASEMAPS[saved()] ? saved() : 'imagery'))
  const [showLabels, setShowLabels] = useState(true)

  // 1. The map and its basemap are created straight away, centred on Rwanda.
  useEffect(() => {
    const m = L.map(el.current, { preferCanvas: true, scrollWheelZoom: false, worldCopyJump: true })
    m.fitBounds(RWANDA)
    m.on('focus click', () => m.scrollWheelZoom.enable())
    m.on('blur mouseout', () => m.scrollWheelZoom.disable())
    L.control.scale({ imperial: false }).addTo(m)
    map.current = m
    // the tab may have been hidden while the map was created
    const t = setTimeout(() => m.invalidateSize(), 0)
    const ro = typeof ResizeObserver !== 'undefined' ? new ResizeObserver(() => m.invalidateSize()) : null
    ro?.observe(el.current)
    return () => { clearTimeout(t); ro?.disconnect(); m.remove(); map.current = null; base.current = null; labels.current = null; data.current = null }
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
      data.current?.bringToFront()
    }
    try { localStorage.setItem(STORE, basemap) } catch {}
  }, [basemap, showLabels])

  // 3. Load the dataset layer; if the server has none, try points from the sample rows.
  useEffect(() => {
    let live = true
    setLayer(null); setErr(null); setStatus('loading')
    const fallback = (why) => getSample(d.fqn)
      .then((s) => pointsFromSample(s))
      .catch(() => null)
      .then((fc) => {
        if (!live) return
        if (fc && fc.features.length) { setLayer(fc); setStatus('ready') }
        else if (why) { setErr(why); setStatus('error') }
        else setStatus('empty')
      })
    getMapLayer(d.fqn)
      .then((fc) => {
        if (!live) return
        if (fc?.features?.length) { setLayer(fc); setStatus('ready') } else fallback(null)
      })
      .catch((e) => live && fallback(e.message || 'The map layer could not be loaded.'))
    return () => { live = false }
  }, [d.fqn])

  // 4. Draw the dataset on top of the basemap.
  useEffect(() => {
    const m = map.current
    if (!m) return
    if (data.current) { m.removeLayer(data.current); data.current = null }
    if (!layer?.features?.length) return
    const point = { radius: 5, color: '#ffffff', weight: 1.2, fillColor: '#009DD7', fillOpacity: 0.95 }
    data.current = L.geoJSON(layer, {
      style: () => ({ color: '#FFC20E', weight: 2, fillColor: '#009DD7', fillOpacity: 0.35 }),
      pointToLayer: (_, latlng) => L.circleMarker(latlng, point),
      onEachFeature: (f, lyr) => {
        const rows = (layer.fields?.length ? layer.fields : Object.keys(f.properties || {}))
          .map((k) => `<tr><th>${esc(k)}</th><td>${esc(f.properties?.[k])}</td></tr>`).join('')
        if (rows) lyr.bindPopup(`<table class="map-popup">${rows}</table>`, { maxWidth: 300 })
      },
    }).addTo(m)
    fit()
  }, [layer])

  function fit() {
    const m = map.current
    const b = data.current?.getBounds()
    if (!m) return
    if (b?.isValid()) m.fitBounds(b, { padding: [24, 24], maxZoom: 15 })
    else m.fitBounds(RWANDA)
  }

  const n = layer?.features?.length || 0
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
        <button type="button" className="btn btn-sm btn-outline" onClick={fit}>{n ? 'Zoom to data' : 'Zoom to Rwanda'}</button>
      </div>

      <div className="map-wrap">
        <div ref={el} className="map-canvas" role="region" aria-label={`Map of ${d.title}`} />
        {status === 'loading' && <div className="map-badge">Loading {d.title} on the map…</div>}
      </div>

      {status === 'error' && (
        <p className="alert map-note">
          The basemap is ready, but this dataset's layer could not be drawn: {err}
        </p>
      )}
      {status === 'empty' && (
        <p className="alert map-note">
          This dataset has no geometry (no map layer and no latitude/longitude columns), so only the basemap is shown.
          Use Preview to see its rows.
        </p>
      )}
      {status === 'ready' && (
        <p className="muted small">
          {layer.fromSample
            ? `Showing ${n.toLocaleString()} sample rows placed by their coordinates. Download the dataset for all of them.`
            : layer.truncated
              ? `Showing the first ${n.toLocaleString()} of ${layer.total.toLocaleString()} features. Download the dataset for all of them.`
              : `${(layer.total ?? n).toLocaleString()} features.`}{' '}
          Click a feature for details. Scroll to zoom after clicking the map.
        </p>
      )}
    </div>
  )
}