import { useEffect, useRef, useState } from 'react'
import { captionsFor } from '../../services/captions'
import L from 'leaflet'
import 'leaflet/dist/leaflet.css'
import { geoImageUrl, geoInfoUrl, geoTileTemplate, getMapLayer, getSample, rasterUrl } from '../../services/api'
import { secureFetch } from '../../store/baseQuery'
import { datasetKind } from './zipDownload'

import { cleanGeojson } from '../cleanGeojson'
import { loadMapPages, MAX_FEATURES } from '../../services/mapPages'
import type { DataMapLayer, GeoInfo, RasterSource, RasterStyle } from '../../types/gis'
import { BASEMAPS, LABELS, RWANDA, STORE, esc, loadGis, num, pointsFromSample, saved } from './mapSetup'
import LayersPanel from './LayersPanel'
import Button from '../ui/Button'

// The "Visualize" sub-tab: a small GIS viewer, organised like ArcGIS Pro's map + Contents pane.
//   - vector datasets: their features (or points from latitude/longitude columns of the sample)
//   - raster datasets: the GeoTIFF drawn in the browser with its bands, colour stretch and pixel
//     values on click
//   - the Layers panel: show/hide, transparency, colour or symbology, legend, zoom to
// Only the portal's own datasets are shown: visitors cannot add their own data.
// Basemaps and helpers: mapSetup.ts; the Layers panel: LayersPanel.tsx.


export default function DataMap({ d }: { d?: any; children?: any }) {
  // pop-ups show the catalogue's names for the fields (display name, glossary term), not raw column names
  const caption = captionsFor(d?.columnList)
  const el = useRef(null)
  const map = useRef<L.Map>(null)
  const base = useRef(null)
  const labels = useRef(null)
  const objs = useRef(new Map<string, any>())     // layer id -> Leaflet layer
  const layersRef = useRef<DataMapLayer[]>([])
  const zTop = useRef(10)
  const [layers, setLayersState] = useState<DataMapLayer[]>([])
  const [open, setOpen] = useState<string | null>(null)        // layer whose settings are shown
  const [info, setInfo] = useState(null)        // what the dataset layer is (FeatureCollection meta or raster)
  const [status, setStatus] = useState('loading') // loading | ready | empty | error
  const [err, setErr] = useState(null)
  const [basemap, setBasemap] = useState(() => (BASEMAPS[saved()] ? saved() : 'imagery'))
  const [showLabels, setShowLabels] = useState(true)
  const kind = datasetKind(d)
  const bounds = useRef(new Map<string, L.LatLngBounds>())   // layers without getBounds (tiles)

  const setLayers = (fn: (l: DataMapLayer[]) => DataMapLayer[]) => {
    setLayersState((prev) => { const next = fn(prev); layersRef.current = next; return next })
  }
  const patch = (id: string, p: Partial<DataMapLayer>) => setLayers((ls) => ls.map((l) => (l.id === id ? { ...l, ...p } : l)))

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
  function addVector(id: string, name: string, fc, origin: DataMapLayer['origin'], color: string, fields?: string[]) {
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
    const entry: DataMapLayer = { id, name, kind: 'vector', origin, visible: true, opacity: 1, color, count: (fc.features || []).length, geomTypes: types }
    setLayers((ls) => [entry, ...ls.filter((l) => l.id !== id)])
  }

  async function addRaster(id: string, name: string, src: RasterSource, origin: DataMapLayer['origin']) {
    const m = map.current
    if (!m) return
    const gis = await loadGis()
    const style = gis.defaultStyle(src)
    const out = gis.renderRaster(src, style)
    removeLayer(id)
    const ov = L.imageOverlay(out.url, out.bounds, { pane: 'rasters', opacity: 1, interactive: false, className: 'raster-pixels' }).addTo(m)
    ov.setZIndex(zTop.current++)
    objs.current.set(id, ov)
    const entry: DataMapLayer = { id, name, kind: 'raster', origin, visible: true, opacity: 1, src, style, legend: out.legend }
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
    const entry: DataMapLayer = { id, name, kind: 'raster', origin: 'dataset', visible: true, opacity, geo: g, bands, stretch }
    setLayers((ls) => [entry, ...ls.filter((l) => l.id !== id)])
  }

  async function setGeoBands(l: DataMapLayer, bands: number[], stretch: string) {
    try { await addGeoRaster(l.id, l.name, l.geo, bands, stretch, l.opacity) }
    catch (e) { setErr(e.message); setStatus('error') }
  }

  function removeLayer(id: string) {
    const o = objs.current.get(id)
    if (o && map.current) map.current.removeLayer(o)
    objs.current.delete(id)
    setLayers((ls) => ls.filter((l) => l.id !== id))
  }

  function setVisible(l: DataMapLayer, v: boolean) {
    const o = objs.current.get(l.id), m = map.current
    if (o && m) { if (v) o.addTo(m); else m.removeLayer(o) }
    patch(l.id, { visible: v })
  }

  function setOpacity(l: DataMapLayer, v: number) {
    const o = objs.current.get(l.id)
    if (l.kind === 'raster') o?.setOpacity(v)
    else o?.setStyle?.({ opacity: v, fillOpacity: 0.35 * v })
    if (l.kind === 'vector') o?.eachLayer?.((x) => x instanceof L.CircleMarker && x.setStyle({ fillOpacity: 0.95 * v, opacity: v }))
    patch(l.id, { opacity: v })
  }

  function setColor(l: DataMapLayer, c: string) {
    const o = objs.current.get(l.id)
    o?.eachLayer?.((x) => x.setStyle?.(x instanceof L.CircleMarker ? { fillColor: c } : { fillColor: c }))
    patch(l.id, { color: c })
  }

  async function setStyle(l: DataMapLayer, p: Partial<RasterStyle>) {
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
        <Button type="button" variant="outline" size="sm" onClick={() => fitTo()}>{layers.length ? 'Zoom to data' : 'Zoom to Rwanda'}</Button>
      </div>

      <div className="gis-layout">
        <div className="map-wrap">
          <div ref={el} className="map-canvas" role="region" aria-label={`Map of ${d.title}`} />
          {status === 'loading' && <div className="map-badge">Loading {d.title} on the map…</div>}
        </div>

        <LayersPanel layers={layers} status={status} open={open} setOpen={setOpen} setVisible={setVisible}
                     setOpacity={setOpacity} setColor={setColor} setStyle={setStyle} setGeoBands={setGeoBands} fitTo={fitTo} />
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
