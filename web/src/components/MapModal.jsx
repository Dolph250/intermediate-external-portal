import { useEffect, useRef, useState } from 'react'
import L from 'leaflet'
import 'leaflet/dist/leaflet.css'
import Icon from './Icon'
import { API } from '../services/api'
import { themeOf } from '../data/themes'

// Map preview of a dataset (the layer exported for the map), on OpenStreetMap.
export default function MapModal({ dataset, onClose }) {
  const box = useRef(null)
  const [state, setState] = useState('loading')
  const [count, setCount] = useState(0)

  useEffect(() => {
    if (!dataset) return
    const color = themeOf(dataset.theme).color
    const map = L.map(box.current, { zoomControl: true }).setView([-1.95, 29.9], 8)
    const esri = (service, extra = {}) => L.tileLayer(
      `https://server.arcgisonline.com/ArcGIS/rest/services/${service}/MapServer/tile/{z}/{y}/{x}`,
      { maxZoom: 19, attribution: 'Tiles &copy; Esri · Rwanda Space Agency', ...extra })
    const basemaps = {
      'Streets (OpenStreetMap)': L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
        maxZoom: 19, attribution: '&copy; OpenStreetMap contributors · Rwanda Space Agency' }),
      'Satellite (Esri)': esri('World_Imagery'),
      'Topographic (Esri)': esri('World_Topo_Map'),
      'Light grey (Esri)': esri('Canvas/World_Light_Gray_Base', { maxZoom: 16 }),
      'Dark (CARTO)': L.tileLayer('https://{s}.basemaps.cartocdn.com/dark_all/{z}/{x}/{y}{r}.png', {
        maxZoom: 19, attribution: '&copy; OpenStreetMap contributors &copy; CARTO' }),
    }
    const overlays = {
      'Place names & boundaries': esri('Reference/World_Boundaries_and_Places', { pane: 'overlayPane', zIndex: 450 }),
    }
    const saved = (() => { try { return localStorage.getItem('rsa-portal-basemap') } catch { return null } })()
    ;(basemaps[saved] || basemaps['Streets (OpenStreetMap)']).addTo(map)
    L.control.layers(basemaps, overlays, { position: 'topright', collapsed: window.innerWidth < 700 }).addTo(map)
    L.control.scale({ imperial: false }).addTo(map)
    map.on('baselayerchange', (e) => { try { localStorage.setItem('rsa-portal-basemap', e.name) } catch {} })
    let cancelled = false
    fetch(`${API}/datasets/${encodeURIComponent(dataset.fqn)}/map`)
      .then((r) => (r.ok ? r.json() : r.json().then((e) => Promise.reject(new Error(e.detail || r.status)))))
      .then((gj) => {
        if (cancelled) return
        const layer = L.geoJSON(gj, {
          style: { color, weight: 2, fillColor: color, fillOpacity: 0.25 },
          pointToLayer: (_, ll) => L.circleMarker(ll, { radius: 4, color: '#fff', weight: 1, fillColor: color, fillOpacity: 0.9 }),
          onEachFeature: (f, l) => {
            const p = f.properties || {}
            const rows = Object.entries(p).slice(0, 8).map(([k, v]) => `<tr><th>${k}</th><td>${v ?? ''}</td></tr>`).join('')
            if (rows) l.bindPopup(`<table class="map-pop">${rows}</table>`)
          },
        }).addTo(map)
        setCount(gj.features?.length || 0)
        const b = layer.getBounds()
        if (b.isValid()) map.fitBounds(b, { padding: [20, 20] })
        setState('ready')
      })
      .catch((e) => !cancelled && setState(e.message || 'Map not available'))
    const esc = (e) => e.key === 'Escape' && onClose()
    document.addEventListener('keydown', esc)
    setTimeout(() => map.invalidateSize(), 50)
    return () => { cancelled = true; map.remove(); document.removeEventListener('keydown', esc) }
  }, [dataset])

  if (!dataset) return null
  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal map-modal" role="dialog" aria-label={`Map of ${dataset.title}`} onClick={(e) => e.stopPropagation()}>
        <header>
          <div><b>{dataset.title}</b>
            <span>{state === 'ready' ? `${count.toLocaleString()} features · click one for details` : state === 'loading' ? 'Loading map…' : state}</span></div>
          <button onClick={onClose} aria-label="Close"><Icon name="close" size={18} /></button>
        </header>
        <div ref={box} className="map-box" />
      </div>
    </div>
  )
}
