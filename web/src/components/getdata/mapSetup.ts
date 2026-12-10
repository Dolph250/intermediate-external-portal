// Settings and small helpers of the Visualize map (DataMap.tsx and LayersPanel.tsx):
// basemaps, Rwanda's extent, the coordinate column names, number formatting.
import L from 'leaflet'
import { esriTiles } from '../../constants/links'

// The GeoTIFF reader (gis.ts) loads only for raster datasets.
export const loadGis = () => import('./gis')

// Basemaps the visitor can choose from. They always load, even when the dataset layer cannot,
// so the visitor can still explore Rwanda on satellite imagery or OpenStreetMap.
// Esri tiles: confirm the terms of use with RSA's ArcGIS Online organisation before launch.
// Esri basemaps only (imagery and streets)
export const BASEMAPS = {
  imagery: {
    label: 'Esri World Imagery',
    url: esriTiles('World_Imagery'),
    options: { maxZoom: 19, attribution: 'Imagery © Esri, Maxar, Earthstar Geographics, and the GIS User Community' },
  },
  osm: {
    label: 'Esri Streets',
    url: esriTiles('World_Street_Map'),
    options: { maxZoom: 19, attribution: 'Esri, HERE, Garmin, USGS, NGA, EPA, USDA, NPS' },
  },
}
export const LABELS = esriTiles('Reference/World_Boundaries_and_Places')
export const RWANDA: L.LatLngBoundsExpression = [[-2.84, 28.86], [-1.05, 30.9]]
export const STORE = 'rsa-portal-basemap'

export const LAT = ['lat', 'latitude', 'y', 'y_coord', 'ycoord', 'lat_dd', 'gps_lat', 'gps_latitude']
export const LON = ['lon', 'lng', 'long', 'longitude', 'x', 'x_coord', 'xcoord', 'lon_dd', 'gps_lon', 'gps_long', 'gps_longitude']

export const saved = () => { try { return localStorage.getItem(STORE) } catch { return null } }
export const esc = (v) => String(v ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c])
export const num = (v: number) => (Number.isInteger(v) ? v.toLocaleString() : Math.abs(v) >= 1000 ? v.toFixed(1) : v.toPrecision(4))

// Fallback when the map endpoint has nothing: turn sample rows with latitude/longitude columns
// (or WKT POINT text) into GeoJSON points, so the visitor still sees where the data is.
export function pointsFromSample(sample) {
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
