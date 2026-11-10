import { useEffect, useRef, useState } from 'react'
import L from 'leaflet'
import 'leaflet/dist/leaflet.css'
import Icon from './Icon'
import { SkelMap } from './Skeleton'
import { getMapGeojson, rasterUrl, geoInfoUrl, geoTileTemplate, geoImageUrl } from '../services/api'
import { secureFetch } from '../store/baseQuery'
import { datasetKind } from './getdata/zipDownload'
import { themeOf } from '../data/themes'
import { cleanGeojson } from './cleanGeojson'
import FastFeatures from './FastFeatures'
import { loadMapPages, MAX_FEATURES } from '../services/mapPages'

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
  const [total, setTotal] = useState<number | null>(null)     // all features, when the server knows
  const [raster, setRaster] = useState(null)       // { bands, crs } once an image is drawn
  // a map asked for in the chat opens on satellite imagery
  const [base, setBase] = useState<Base>(() => (dataset?.geojson ? 'Satellite' : savedBase()))
  const mapRef = useRef<L.Map | null>(null)
  const tilesRef = useRef<L.TileLayer[]>([])

  useEffect(() => {
    if (!dataset) return
    const color = dataset.color || themeOf(dataset.theme).color
    const map = L.map(box.current, { zoomControl: true, preferCanvas: true }).setView([-1.95, 29.9], 8)
    mapRef.current = map
    L.control.scale({ imperial: false }).addTo(map)
    let cancelled = false
    if (dataset.geojson) {
      // features already in hand (a map answer of the GeoHub AI Assistant): the map opens wide on
      // the region, then zooms out and back in to the features (Leaflet's fly animation), and the
      // features appear in small batches while it flies, like the HEATWISE / SmartAgri chat maps
      const clean = cleanGeojson(dataset.geojson).features || []
      const still = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
      const layer = new FastFeatures(still ? clean : [], { color }).addTo(map) as FastFeatures
      const target = (new FastFeatures(clean, { color }) as FastFeatures).getBounds()
      setTotal(dataset.total || null)
      if (!clean.length) setState('No features to show.')
      if (still || !target || !target.isValid()) {
        setCount(clean.length); setState(clean.length ? 'ready' : 'No features to show.')
        if (target && target.isValid()) map.fitBounds(target, { padding: [30, 30], maxZoom: 16 })
      } else {
        map.setView(target.getCenter(), 4, { animate: false })          // the region first
        const step = Math.max(1, Math.ceil(clean.length / 24))           // ~24 batches over the flight
        let i = 0
        const grow = () => {
          if (cancelled || i >= clean.length) return
          layer.addFeatures(clean.slice(i, i + step)); i += step
          setCount(Math.min(i, clean.length))
          if (i < clean.length) setTimeout(grow, 70)
        }
        setState('ready')
        setTimeout(() => {
          if (cancelled) return
          map.flyToBounds(target, { padding: [40, 40], maxZoom: 15, duration: 2.6, easeLinearity: 0.15 })
          grow()
        }, 450)
      }
    } else if (datasetKind(dataset) === 'raster') {
      (async () => {
        try {
          // 1. like the map tab: the server draws the image, as tiles (only the visible ones are
          //    asked for) or as one picture - fast even for very large images
          map.createPane('rasters').style.zIndex = '350'
          try {
            const gi = await secureFetch(geoInfoUrl(dataset.fqn))
            if (gi.ok) {
              const g: any = await gi.json()
              if (cancelled) return
              if (g.kind === 'raster') {
                const bands = g.defaultBands?.length ? g.defaultBands : [1]
                const e = g.extent
                const box = e && e.length === 4 ? L.latLngBounds([e[1], e[0]], [e[3], e[2]]) : null
                if (g.service === 'postgis') {
                  const r = await secureFetch(geoImageUrl(g.fqn, bands, 'percent'))
                  if (!r.ok) throw new Error(`The image could not be drawn (${r.status}).`)
                  const h = (r.headers.get('X-Image-Bounds') || '').split(',').map(Number)
                  const b = h.length === 4 && h.every(Number.isFinite) ? L.latLngBounds([h[1], h[0]], [h[3], h[2]]) : box
                  if (!b) throw new Error('the image came without its location')
                  if (cancelled) return
                  L.imageOverlay(URL.createObjectURL(await r.blob()), b, { pane: 'rasters', interactive: false }).addTo(map)
                  map.fitBounds(b, { padding: [20, 20] })
                } else {
                  L.tileLayer(geoTileTemplate(g.fqn, bands, 'percent'), {
                    pane: 'rasters', maxZoom: 20, maxNativeZoom: 20, keepBuffer: 4, updateWhenZooming: false,
                    ...(box ? { bounds: box.pad(0.05) } : {}),
                  } as any).addTo(map)
                  if (box) map.fitBounds(box, { padding: [20, 20] })
                }
                setRaster({ bands: g.bands?.length || bands.length, crs: g.sourceLabel || '', tiles: true })
                setState('ready')
                return
              }
            }
          } catch (e) {
            if (cancelled) return
            console.warn('server-drawn image not available, reading the GeoTIFF instead', e)
          }
          // 2. older server: the whole GeoTIFF, read in the browser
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
    } else {
      // Vector data in pages (services/mapPages.ts), painted on one canvas (FastFeatures):
      // the first page shows at once, the rest is added while it arrives.
      let layer: FastFeatures | null = null
      const add = (features: any[]) => {
        const clean = cleanGeojson({ type: 'FeatureCollection', features }).features || []
        if (!layer) {
          layer = new FastFeatures(clean, { color }).addTo(map) as FastFeatures
          const b = layer.getBounds()
          if (b && b.isValid()) map.fitBounds(b, { padding: [20, 20], maxZoom: 17 })
        } else layer.addFeatures(clean)
      }
      setTotal(null)
      loadMapPages(dataset.fqn, (page, n) => {
        if (cancelled) return
        add(page.features || [])
        if (page.numberMatched != null) setTotal(page.numberMatched)
        setCount(n)
        setState(page.next && n < MAX_FEATURES ? 'more' : 'ready')
      }, () => !cancelled)
        .then((n) => { if (!cancelled) { setState('ready'); if (!n) setState('No features to show for this dataset.') } })
        .catch((e) => {
          if (cancelled) return
          if (layer) { setState(`ready-stopped:${e.message}`); return }
          // older portal server without pages: everything in one answer
          getMapGeojson(dataset.fqn).then((gj) => {
            if (cancelled) return
            add(gj.features || []); setCount(layer?.count || 0); setState('ready')
          }).catch((e2) => !cancelled && setState(e2.message || e.message || 'Map not available'))
        })
    }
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
    if (!dataset?.geojson) try { localStorage.setItem(BASE_KEY, base) } catch {}
  }, [base, dataset])


  if (!dataset) return null
  const th = themeOf(dataset.theme)
  const n = count.toLocaleString(), all = total ? total.toLocaleString() : null
  const status = state === 'ready' || state.startsWith('ready-stopped:')
    ? (raster ? `Image · ${raster.bands} band${raster.bands > 1 ? 's' : ''}${raster.crs ? ` · ${raster.crs}` : ''}${raster.tiles ? '' : ' · click it for pixel values'}`
      : count >= MAX_FEATURES && total && total > count
        ? `${n} of ${all} features shown (the most a browser can hold; download the dataset for all) · click one for details`
        : state.startsWith('ready-stopped:')
          ? `${n}${all ? ` of ${all}` : ''} features loaded; the rest could not be loaded (${state.slice(14)})`
          : `${n} feature${count === 1 ? '' : 's'} · click one for details`)
    : state === 'more' ? `${n}${all ? ` of ${all}` : ''} features loaded… still loading`
    : state === 'loading' ? 'Loading the map…' : state
  return (
    <div className={`pmap-scrim${dataset.fromChat ? " from-chat" : ""}`} onClick={onClose}>
      <div className="pmap" role="dialog" aria-modal="true" aria-label={`Map of ${dataset.title}`} onClick={(e) => e.stopPropagation()}>
        <div className="pmap-head">
          <div className="pmap-title">
            <b>{dataset.title}</b>
            {dataset.name && dataset.name !== dataset.title && <code>{dataset.name}</code>}
            <span className="pmap-meta">
              <i style={{ background: dataset.color || th.color }} />{dataset.fromChat ? 'From the GeoHub AI Assistant' : th.label}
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
        <div className={`pmap-foot${['ready', 'loading', 'more'].includes(state) || state.startsWith('ready-stopped:') ? '' : ' bad'}`} role="status">{status}</div>
      </div>
    </div>
  )
}
