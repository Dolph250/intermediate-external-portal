// Features Leaflet can draw: ArcGIS sends empty points as [] or NaN, and one such feature makes
// L.geoJSON throw "Invalid LatLng object: (undefined, undefined)" for the whole layer.
const isPos = (p: any) => Array.isArray(p) && p.length >= 2 && Number.isFinite(p[0]) && Number.isFinite(p[1])

function cleanCoords(c: any): any {
  if (isPos(c)) return c
  if (!Array.isArray(c) || !c.length || !Array.isArray(c[0])) return null
  const kept = c.map(cleanCoords).filter(x => x != null)
  return kept.length ? kept : null
}

export function cleanGeometry(g: any): any {
  if (!g || typeof g !== 'object') return null
  if (g.type === 'GeometryCollection') {
    const parts = (g.geometries || []).map(cleanGeometry).filter(Boolean)
    return parts.length ? { ...g, geometries: parts } : null
  }
  const c = cleanCoords(g.coordinates)
  return c ? { ...g, coordinates: c } : null
}

/** The collection without features that have no drawable geometry. */
export function cleanGeojson<T extends { features?: any[] }>(fc: T): T {
  if (!fc || !Array.isArray(fc.features)) return fc
  const features = fc.features.map(f => ({ ...f, geometry: cleanGeometry(f?.geometry) })).filter(f => f.geometry)
  return { ...fc, features }
}
