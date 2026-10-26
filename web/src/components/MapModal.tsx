import { useEffect, useRef, useState } from 'react'
import L from 'leaflet'
import 'leaflet/dist/leaflet.css'
import Icon from './Icon'
import { SkelMap } from './Skeleton'
import { getMapGeojson, rasterUrl } from '../services/api'
import { secureFetch } from '../store/baseQuery'
import { datasetKind } from './getdata/zipDownload'
import { themeOf } from '../data/themes'
import { cleanGeojson } from './cleanGeojson'

// The same four basemaps, switched the same way, as the map window of the internal catalogue.
const esriTiles = (service: string) => `https://server.arcgisonline.com/ArcGIS/rest/services/${service}/MapServer/tile/{z}/{y}/{x}`
const BASEMAPS = {
  Satellite: { url: esriTiles('World_Imagery'), attribution: 'Imagery © Esri, Maxar, Earthstar Geographics', maxZoom: 19,
    // Esri imagery carries no place names, so labels go on top of it
    labels: esriTiles('Reference/World_Boundaries_and_Places') },
  Topographic: { url: esriTiles('World_Topo_Map'), attribution: '© Esri, HERE, Garmin, FAO, NOAA, USGS', maxZoom: 19 },
  Streets: { url: 'https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', attribution: '© OpenStreetMap contributors', maxZoom: 19 },
  Grey: { url: esriTiles('Canvas/World_Light_Gray_Base'), attribution: '© Esri, HERE, Garmin', maxZoom: 16,
    labels: esriTiles('Canvas/World_Light_Gray_Reference') },
} as const
type Base = keyof typeof BASEMAPS
const BASE_KEY = 'rsa-portal-basemap'
const savedBase = (): Base => {
  try { const b = localStorage.getItem(BASE_KEY); if (b && b in BASEMAPS) return b as Base } catch {}
  return 'Satellite'
}

// Map preview of a dataset on a basemap: the features of a vector dataset, or the image of a
// raster dataset (a GeoTIFF from GET /datasets/{fqn}/raster, drawn in the browser by gis.ts).
export default function MapModal({ dataset, onClose }: { dataset?: any; onClose?: any; children?: any }) {
  const box = useRef(null)
  const [state, setState] = useState('loading')
  const [count, setCount] = useState(0)
  const [raster, setRaster] = useState(null)       // { bands, crs } once an image is drawn
  const [base, setBase] = useState<Base>(savedBase)
  const mapRef = useRef<L.Map | null>(null)
  const tilesRef = useRef<L.TileLayer[]>([])

  useEffect(() => {
    if (!dataset) return
    const color = themeOf(dataset.theme).color
    const map = L.map(box.current, { zoomControl: true }).setView([-1.95, 29.9], 8)
    mapRef.current = map
    L.control.scale({ imperial: false }).addTo(map)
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
        const layer = L.geoJSON(cleanGeojson(gj) as any, {
          style: { color, weight: 2, fillColor: color, fillOpacity: 0.25 },
          pointToLayer: (_, ll) => L.circleMarker(ll, { radius: 4, color: '#fff', weight: 1, fillColor: color, fillOpacity: 0.9 }),
          onEachFeature: (f, l) => {
            const p = f.properties || {}
            const rows = Object.entries(p).slice(0, 8).map(([k, v]) => `<tr><th>${k}</th><td>${v ?? ''}</td></tr>`).join('')
            if (rows) l.bindPopup(`<table class="map-pop">${rows}</table>`)
          },
        }).addTo(map)
        setCount(layer.getLayers().length)
        const b = layer.getBounds()
        if (b.isValid()) map.fitBounds(b, { padding: [20, 20] })
        setState('ready')
      })
      .catch((e) => !cancelled && setState(e.message || 'Map not available'))
    const esc = (e) => e.key === 'Escape' && onClose()
    document.addEventListener('keydown', esc)
    setTimeout(() => map.invalidateSize(), 50)
    return () => { cancelled = true; mapRef.current = null; tilesRef.current = []; map.remove(); document.removeEventListener('keydown', esc) }
  }, [dataset])

  // The basemap: swapped in place, the data stays on top
  useEffect(() => {
    const map = mapRef.current
    if (!map) return
    tilesRef.current.forEach(t => t.remove())
    const cfg = BASEMAPS[base]
    const tiles = [L.tileLayer(cfg.url, { attribution: `${cfg.attribution} · Rwanda Space Agency`, maxZoom: cfg.maxZoom })]
    if ('labels' in cfg) tiles.push(L.tileLayer(cfg.labels, { maxZoom: cfg.maxZoom, pane: 'shadowPane' }))
    tiles.forEach(t => t.addTo(map))
    tilesRef.current = tiles
    try { localStorage.setItem(BASE_KEY, base) } catch {}
  }, [base, dataset])

  if (!dataset) return null
  const th = themeOf(dataset.theme)
  const status = state === 'ready'
    ? (raster ? `Image · ${raster.bands} band${raster.bands > 1 ? 's' : ''}${raster.crs ? ` · ${raster.crs}` : ''} · click it for pixel values`
      : `${count.toLocaleString()} feature${count === 1 ? '' : 's'} · click one for details`)
    : state === 'loading' ? 'Loading the map…' : state
  return (
    <div className="pmap-scrim" onClick={onClose}>
      <div className="pmap" role="dialog" aria-modal="true" aria-label={`Map of ${dataset.title}`} onClick={(e) => e.stopPropagation()}>
        <div className="pmap-head">
          <div className="pmap-title">
            <b>{dataset.title}</b>
            {dataset.name && dataset.name !== dataset.title && <code>{dataset.name}</code>}
            <span className="pmap-meta">
              <i style={{ background: th.color }} />{th.label}
              {dataset.source && <> · {dataset.source}</>}
              {dataset.owners?.length > 0 && <> · Owner: <b>{dataset.owners.join(', ')}</b></>}
            </span>
          </div>
          <div className="pmap-actions">
            <div className="pmap-basemaps" role="group" aria-label="Basemap">
              {(Object.keys(BASEMAPS) as Base[]).map(b => (
                <button key={b} type="button" aria-pressed={base === b} onClick={() => setBase(b)}>{b}</button>
              ))}
            </div>
            <button type="button" className="pmap-x" onClick={onClose} aria-label="Close"><Icon name="close" size={18} /></button>
          </div>
        </div>
        <div className="pmap-body">
          <div ref={box} className="pmap-canvas" />
          {/* a skeleton until the features or the image are drawn */}
          {state === 'loading' && <SkelMap overlay label="Loading the map…" />}
        </div>
        <div className={`pmap-foot${state !== 'ready' && state !== 'loading' ? ' bad' : ''}`} role="status">{status}</div>
      </div>
    </div>
  )
}
