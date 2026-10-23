import { useEffect, useRef, useState } from 'react'
import L from 'leaflet'
import 'leaflet/dist/leaflet.css'
import Icon from './Icon'
import { SkelMap } from './Skeleton'
import { getMapGeojson, rasterUrl } from '../services/api'
import { secureFetch } from '../store/baseQuery'
import { datasetKind } from './getdata/zipDownload'
import { themeOf } from '../data/themes'

// Map preview of a dataset on a basemap: the features of a vector dataset, or the image of a
// raster dataset (a GeoTIFF from GET /datasets/{fqn}/raster, drawn in the browser by gis.ts).
export default function MapModal({ dataset, onClose }: { dataset?: any; onClose?: any; children?: any }) {
  const box = useRef(null)
  const [state, setState] = useState('loading')
  const [count, setCount] = useState(0)
  const [raster, setRaster] = useState(null)       // { bands, crs } once an image is drawn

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
    if (datasetKind(dataset) === 'raster') {
      (async () => {
        try {
          const r = await secureFetch(rasterUrl(dataset.fqn))
          if (!r.ok) {
            let detail = null
            try { detail = (await r.json()).detail } catch {}
            throw new Error(r.status === 404 && (!detail || detail === 'Not Found')
              ? 'Raster map needs the updated portal server' : (typeof detail === 'string' ? detail : `Image not available (${r.status})`))
          }
          const buf = await r.arrayBuffer()
          const gis = await import('./getdata/gis')
          const src = await gis.readGeoTiff(buf, dataset.name || dataset.title)
          if (cancelled) return
          const out = gis.renderRaster(src, gis.defaultStyle(src))
          map.createPane('rasters').style.zIndex = '350'
          const ov = L.imageOverlay(out.url, out.bounds, { pane: 'rasters', className: 'raster-pixels' }).addTo(map)
          map.fitBounds(ov.getBounds(), { padding: [20, 20] })
          map.on('click', (e: L.LeafletMouseEvent) => {
            const v = gis.pixelAt(src, e.latlng.lat, e.latlng.lng)
            if (!v) return
            const rows = v.map((x, i) => `<tr><th>${src.bandNames[i]}</th><td>${Number.isFinite(x) ? x.toLocaleString() : 'no data'}</td></tr>`).join('')
            L.popup().setLatLng(e.latlng).setContent(`<table class="map-pop">${rows}</table>`).openOn(map)
          })
          setRaster({ bands: src.bands.length, crs: src.crsLabel })
          setState('ready')
        } catch (e) {
          if (!cancelled) setState(e.message || 'Map not available')
        }
      })()
    } else getMapGeojson(dataset.fqn)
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
            <span>{state === 'ready'
              ? (raster ? `Image · ${raster.bands} band${raster.bands > 1 ? 's' : ''} · click it for pixel values` : `${count.toLocaleString()} features · click one for details`)
              : state === 'loading' ? 'Loading map…' : state}</span></div>
          <button onClick={onClose} aria-label="Close"><Icon name="close" size={18} /></button>
        </header>
        <div className="mapmodal-wrap">
          <div ref={box} className="map-box" />
          {/* a skeleton until the features or the image are drawn */}
          {state === 'loading' && <SkelMap overlay label="Loading the map…" />}
        </div>
      </div>
    </div>
  )
}
