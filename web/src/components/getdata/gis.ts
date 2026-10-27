// Drawing the portal's raster datasets (GeoTIFF) on the "Visualize" map, the way ArcGIS Pro does:
//   any band count and pixel type; UTM / WGS 84 / Web Mercator / Arc 1960 projections
//   - an RGB composite, a single band with a colour ramp and stretch, or unique values
//     (classified rasters such as land cover, or GeoTIFFs with their own colour table)
//   - pixel values on click (Identify)
// The GeoTIFF comes from the portal's API (GET /datasets/{fqn}/raster). This module is loaded only
// for raster datasets, so the rest of the portal does not carry geotiff.js / proj4.
import { fromArrayBuffer, fromBlob } from 'geotiff'
import proj4 from 'proj4'

type Arr = ArrayLike<number>

export interface BandStats { min: number; max: number; lo: number; hi: number; unique: number[] | null }
export interface RasterSource {
  name: string
  width: number; height: number              // size of the pixels held here (may be an overview)
  fullWidth: number; fullHeight: number      // size of the original image
  bands: Arr[]
  bandNames: string[]
  noData: number | null
  bbox: number[]                             // [minX, minY, maxX, maxY] in the image's own CRS
  crsLabel: string
  toLonLat: (x: number, y: number) => number[]
  fromLonLat: (lon: number, lat: number) => number[]
  stats: BandStats[]
  palette: Map<number, number[]> | null      // colour table stored in the GeoTIFF (paletted images)
  pixelType: string
}
export type RenderMode = 'rgb' | 'single' | 'unique'
export interface RasterStyle {
  mode: RenderMode
  rgb: number[]          // band indexes (0-based) for red, green, blue
  band: number           // band index for single / unique
  ramp: string
  stretch: 'percent' | 'minmax'
  hideZero: boolean
}
export interface Rendered {
  url: string
  bounds: [[number, number], [number, number]]   // [[south, west], [north, east]]
  legend: { kind: 'ramp'; colors: string; lo: number; hi: number }
    | { kind: 'classes'; items: { value: number; color: string }[] }
    | { kind: 'rgb'; bands: string[] }
}

// ------------------------------------------------------------------ coordinate systems
const KNOWN: Record<number, string> = {
  4326: '+proj=longlat +datum=WGS84 +no_defs',
  4269: '+proj=longlat +datum=NAD83 +no_defs',
  4210: '+proj=longlat +ellps=clrk80 +towgs84=-160,-6,-302,0,0,0,0 +no_defs',            // Arc 1960
  21035: '+proj=utm +zone=35 +south +ellps=clrk80 +towgs84=-160,-6,-302,0,0,0,0 +units=m +no_defs',
  21036: '+proj=utm +zone=36 +south +ellps=clrk80 +towgs84=-160,-6,-302,0,0,0,0 +units=m +no_defs',
  21096: '+proj=utm +zone=36 +ellps=clrk80 +towgs84=-160,-6,-302,0,0,0,0 +units=m +no_defs',
  21097: '+proj=utm +zone=37 +ellps=clrk80 +towgs84=-160,-6,-302,0,0,0,0 +units=m +no_defs',
  3857: '+proj=merc +a=6378137 +b=6378137 +lat_ts=0 +lon_0=0 +x_0=0 +y_0=0 +k=1 +units=m +nadgrids=@null +wktext +no_defs',
}
KNOWN[900913] = KNOWN[3857]; KNOWN[102100] = KNOWN[3857]; KNOWN[102113] = KNOWN[3857]

function epsgDef(code: number): string | null {
  if (KNOWN[code]) return KNOWN[code]
  if (code >= 32601 && code <= 32660) return `+proj=utm +zone=${code - 32600} +datum=WGS84 +units=m +no_defs`
  if (code >= 32701 && code <= 32760) return `+proj=utm +zone=${code - 32700} +south +datum=WGS84 +units=m +no_defs`
  return null
}

// The projection of a GeoTIFF from its GeoKeys: an EPSG code we know, or a "UTM zone 35S" citation.
function crsOf(keys: Record<string, any>, bbox: number[]): { def: string; label: string } {
  const projected = keys.ProjectedCSTypeGeoKey
  const geographic = keys.GeographicTypeGeoKey
  const code = projected && projected !== 32767 ? projected : (!projected && geographic && geographic !== 32767 ? geographic : null)
  if (code) {
    const def = epsgDef(code)
    if (def) return { def, label: `EPSG:${code}` }
    throw new Error(`This image uses EPSG:${code}, which the map cannot draw yet. Reproject it to WGS 84 (EPSG:4326) or UTM.`)
  }
  const cite = `${keys.PCSCitationGeoKey || ''} ${keys.GTCitationGeoKey || ''} ${keys.GeogCitationGeoKey || ''}`
  const utm = cite.match(/UTM\s*zone\s*(\d{1,2})\s*([NS])?/i)
  if (utm) {
    const south = (utm[2] || '').toUpperCase() === 'S' || /south/i.test(cite)
    const arc = /arc[\s_]*1960/i.test(cite)
    const def = `+proj=utm +zone=${utm[1]}${south ? ' +south' : ''} ${arc ? '+ellps=clrk80 +towgs84=-160,-6,-302,0,0,0,0' : '+datum=WGS84'} +units=m +no_defs`
    return { def, label: `UTM zone ${utm[1]}${south ? 'S' : 'N'}` }
  }
  // no usable keys: values that look like degrees are taken as WGS 84
  if (keys.GTModelTypeGeoKey === 2 || (Math.abs(bbox[0]) <= 180 && Math.abs(bbox[2]) <= 180 && Math.abs(bbox[1]) <= 90 && Math.abs(bbox[3]) <= 90))
    return { def: KNOWN[4326], label: 'EPSG:4326 (assumed)' }
  throw new Error('The projection of this image is not recorded in a way the map understands. Reproject it to WGS 84 (EPSG:4326) or UTM.')
}

// ------------------------------------------------------------------ reading a GeoTIFF
const SAMPLE_TYPES = { 1: 'UInt', 2: 'Int', 3: 'Float' }

export async function readGeoTiff(input: ArrayBuffer | Blob, name: string, maxPx = 2048): Promise<RasterSource> {
  const tiff = input instanceof ArrayBuffer ? await fromArrayBuffer(input) : await fromBlob(input as Blob)
  const image = await tiff.getImage()
  const W = image.getWidth(), H = image.getHeight()
  let bbox: number[]
  try { bbox = image.getBoundingBox() } catch {
    throw new Error(`${name} has no georeferencing (it is a plain TIFF picture, not a GeoTIFF).`)
  }
  const keys = (image.getGeoKeys() || {}) as Record<string, any>
  const { def, label } = crsOf(keys, bbox)
  const conv = proj4(def, 'EPSG:4326')
  const f = Math.min(1, maxPx / Math.max(W, H))
  const w = Math.max(1, Math.round(W * f)), h = Math.max(1, Math.round(H * f))
  let rasters: any
  try { rasters = await tiff.readRasters({ width: w, height: h, resampleMethod: 'nearest', interleave: false } as any) }
  catch { rasters = await image.readRasters({ width: w, height: h, resampleMethod: 'nearest', interleave: false } as any) }
  const bands: Arr[] = Array.from({ length: rasters.length }, (_, i) => rasters[i])
  const nd = image.getGDALNoData()
  const noData = nd === null || nd === undefined || Number.isNaN(Number(nd)) ? null : Number(nd)

  // band names written by GeoHub (GDAL_METADATA DESCRIPTION), else Band 1, Band 2 ...
  // (read the tag once: loading it for every band at the same time races inside geotiff.js)
  const described: Record<number, string> = {}
  try {
    if (image.fileDirectory.hasTag('GDAL_METADATA' as any)) {
      const xml = String(await image.fileDirectory.loadValue('GDAL_METADATA' as any) || '')
      for (const m of xml.matchAll(/<Item\s+([^>]*)>([^<]*)<\/Item>/g)) {
        const attr = (k: string) => (m[1].match(new RegExp(`${k}="([^"]*)"`)) || [])[1]
        if (/^description$/i.test(attr('name') || '') && attr('sample') !== undefined) described[Number(attr('sample'))] = m[2].trim()
      }
    }
  } catch { /* names are optional */ }
  const bandNames = bands.map((_, i) => (described[i] ? `Band ${i + 1}: ${described[i]}` : `Band ${i + 1}`))

  // a colour table: palette images, and single-band images GDAL saved with a ColorMap
  // (as ArcGIS Pro and QGIS do, it is used whatever the PhotometricInterpretation says)
  let palette: Map<number, number[]> | null = null
  try {
    if (bands.length === 1 && image.fileDirectory.hasTag('ColorMap' as any)) {
      const cm = await image.fileDirectory.loadValue('ColorMap' as any) as ArrayLike<number>
      if (cm && cm.length) {
        const n = cm.length / 3
        palette = new Map()
        for (let v = 0; v < n; v++) palette.set(v, [cm[v] >> 8, cm[n + v] >> 8, cm[2 * n + v] >> 8])
      }
    }
  } catch { palette = null }

  const fmt = image.getSampleFormat ? image.getSampleFormat(0) : 1
  const bits = image.getBitsPerSample ? image.getBitsPerSample(0) : 8
  const pixelType = `${SAMPLE_TYPES[fmt] || 'UInt'}${bits}`
  return {
    name, width: w, height: h, fullWidth: W, fullHeight: H, bands, bandNames, noData, bbox, crsLabel: label,
    toLonLat: (x, y) => conv.forward([x, y]), fromLonLat: (lon, lat) => conv.inverse([lon, lat]),
    stats: bands.map((b) => bandStats(b, noData, fmt !== 3 && !palette ? 40 : palette ? 256 : 0)),
    palette, pixelType,
  }
}

function bandStats(a: Arr, noData: number | null, maxClasses: number): BandStats {
  const step = Math.max(1, Math.floor(a.length / 250000))
  const vals: number[] = []
  let distinct: Set<number> | null = maxClasses ? new Set() : null
  for (let i = 0; i < a.length; i += step) {
    const v = a[i]
    if (!Number.isFinite(v) || v === noData) continue
    vals.push(v)
    if (distinct) { distinct.add(v); if (distinct.size > maxClasses) distinct = null }
  }
  if (!vals.length) return { min: 0, max: 0, lo: 0, hi: 0, unique: null }
  vals.sort((x, y) => x - y)
  const q = (p: number) => vals[Math.min(vals.length - 1, Math.max(0, Math.round(p * (vals.length - 1))))]
  return { min: vals[0], max: vals[vals.length - 1], lo: q(0.02), hi: q(0.98),
           unique: distinct ? [...distinct].sort((x, y) => x - y) : null }
}

// A sensible first look, like ArcGIS Pro's default symbology.
export function defaultStyle(src: RasterSource): RasterStyle {
  const n = src.bands.length
  const name = src.name.toLowerCase()
  const ramp = /ndvi|evi|savi|veg/.test(name) ? 'ndvi' : /dem|elev|srtm|height|slope|terrain/.test(name) ? 'terrain'
    : /water|ndwi|rain|precip/.test(name) ? 'blues' : /lst|temp|heat/.test(name) ? 'magma' : 'greys'
  const s0 = src.stats[0]
  if (n === 1 && (src.palette || (s0.unique && s0.unique.length <= 40)))
    return { mode: 'unique', rgb: [0, 0, 0], band: 0, ramp, stretch: 'percent', hideZero: !src.palette && src.noData === null && s0.min === 0 && !!s0.unique }
  if (n >= 3) {
    const find = (re: RegExp, d: number) => { const i = src.bandNames.findIndex((b) => re.test(b)); return i >= 0 ? i : d }
    return { mode: 'rgb', rgb: [find(/red\b|\bB4\b/i, 0), find(/green|\bB3\b/i, 1), find(/blue|\bB2\b/i, 2)], band: 0,
             ramp, stretch: 'percent', hideZero: true }      // pure black (0, 0, 0) = background, as in ArcGIS
  }
  return { mode: 'single', rgb: [0, 0, 0], band: 0, ramp, stretch: 'percent', hideZero: false }
}

// ------------------------------------------------------------------ colours
export const RAMPS: Record<string, { label: string; stops: string[] }> = {
  greys: { label: 'Greyscale', stops: ['#000000', '#ffffff'] },
  viridis: { label: 'Viridis', stops: ['#440154', '#482878', '#3e4989', '#31688e', '#26828e', '#1f9e89', '#35b779', '#6ece58', '#b5de2b', '#fde725'] },
  ndvi: { label: 'Vegetation (red to green)', stops: ['#a50026', '#d73027', '#f46d43', '#fdae61', '#fee08b', '#d9ef8b', '#a6d96a', '#66bd63', '#1a9850', '#006837'] },
  terrain: { label: 'Elevation', stops: ['#33a02c', '#b2df8a', '#ffffbf', '#fdae61', '#a6611a', '#f5f5f5'] },
  magma: { label: 'Heat (magma)', stops: ['#000004', '#1c1044', '#4f127b', '#812581', '#b5367a', '#e55964', '#fb8761', '#fec287', '#fcfdbf'] },
  blues: { label: 'Water (blues)', stops: ['#f7fbff', '#c6dbef', '#6baed6', '#2171b5', '#08306b'] },
  spectral: { label: 'Spectral', stops: ['#9e0142', '#f46d43', '#fee08b', '#e6f598', '#66c2a5', '#5e4fa2'] },
}
const hex = (s: string) => [parseInt(s.slice(1, 3), 16), parseInt(s.slice(3, 5), 16), parseInt(s.slice(5, 7), 16)]
function lut(stops: string[]): Uint8Array {
  const c = stops.map(hex), out = new Uint8Array(256 * 3)
  for (let i = 0; i < 256; i++) {
    const t = (i / 255) * (c.length - 1), k = Math.min(c.length - 2, Math.floor(t)), u = t - k
    for (let j = 0; j < 3; j++) out[i * 3 + j] = Math.round(c[k][j] + (c[k + 1][j] - c[k][j]) * u)
  }
  return out
}
// distinct colours for classes (ColorBrewer Set3/Paired-like, then golden-angle hues)
const CLASS_COLORS = ['#1f78b4', '#33a02c', '#e31a1c', '#ff7f00', '#6a3d9a', '#b15928', '#a6cee3', '#b2df8a',
  '#fb9a99', '#fdbf6f', '#cab2d6', '#ffff99', '#8dd3c7', '#bebada', '#80b1d3', '#fccde5']
export function classColor(i: number): number[] {
  if (i < CLASS_COLORS.length) return hex(CLASS_COLORS[i])
  const h = (i * 137.508) % 360, s = 0.55, l = 0.55
  const f = (n: number) => { const k = (n + h / 30) % 12; return Math.round(255 * (l - s * Math.min(l, 1 - l) * Math.max(-1, Math.min(k - 3, 9 - k, 1)))) }
  return [f(0), f(8), f(4)]
}
const css = (c: number[]) => `rgb(${c[0]},${c[1]},${c[2]})`

// ------------------------------------------------------------------ drawing (warped to Web Mercator)
const R = 6378137, MAXLAT = 85.05112878
const mercY = (lat: number) => R * Math.log(Math.tan(Math.PI / 4 + (Math.max(-MAXLAT, Math.min(MAXLAT, lat)) * Math.PI) / 360))
const latOf = (y: number) => (2 * Math.atan(Math.exp(y / R)) - Math.PI / 2) * 180 / Math.PI

export function lonLatBounds(src: RasterSource): [[number, number], [number, number]] {
  const [x0, y0, x1, y1] = src.bbox
  let s = 90, w = 180, n = -90, e = -180
  for (let i = 0; i <= 24; i++) {
    const t = i / 24
    for (const [x, y] of [[x0 + (x1 - x0) * t, y0], [x0 + (x1 - x0) * t, y1], [x0, y0 + (y1 - y0) * t], [x1, y0 + (y1 - y0) * t]]) {
      const [lon, lat] = src.toLonLat(x, y)
      if (!Number.isFinite(lon) || !Number.isFinite(lat)) continue
      s = Math.min(s, lat); n = Math.max(n, lat); w = Math.min(w, lon); e = Math.max(e, lon)
    }
  }
  return [[Math.max(-MAXLAT, s), w], [Math.min(MAXLAT, n), e]]
}

export function renderRaster(src: RasterSource, st: RasterStyle): Rendered {
  const [[s, w], [n, e]] = lonLatBounds(src)
  const mx0 = (R * w * Math.PI) / 180, mx1 = (R * e * Math.PI) / 180, my0 = mercY(s), my1 = mercY(n)
  const aspect = (mx1 - mx0) / (my1 - my0 || 1)
  const long = Math.min(2048, Math.round(Math.max(src.width, src.height) * 1.1))
  const ow = Math.max(1, Math.round(aspect >= 1 ? long : long * aspect)), oh = Math.max(1, Math.round(aspect >= 1 ? long / aspect : long))

  // source pixel position for every 8th output pixel, then interpolated in between
  const G = 8, gw = Math.ceil(ow / G) + 1, gh = Math.ceil(oh / G) + 1
  const gc = new Float32Array(gw * gh), gr = new Float32Array(gw * gh)
  const [bx0, by0, bx1, by1] = src.bbox
  const sx = src.width / (bx1 - bx0), sy = src.height / (by1 - by0)
  for (let j = 0; j < gh; j++) {
    const lat = latOf(my1 - ((my1 - my0) * Math.min(oh, j * G)) / oh)
    for (let i = 0; i < gw; i++) {
      const lon = ((mx0 + ((mx1 - mx0) * Math.min(ow, i * G)) / ow) / R) * 180 / Math.PI
      const p = src.fromLonLat(lon, lat)
      gc[j * gw + i] = (p[0] - bx0) * sx
      gr[j * gw + i] = (by1 - p[1]) * sy
    }
  }

  const canvas = document.createElement('canvas')
  canvas.width = ow; canvas.height = oh
  const ctx = canvas.getContext('2d')
  const img = ctx.createImageData(ow, oh)
  const px = img.data
  const nd = src.noData, hideZero = st.hideZero
  const colour = painter(src, st)

  for (let y = 0; y < oh; y++) {
    const gy = y / G, j = Math.min(gh - 2, Math.floor(gy)), v = gy - j
    for (let x = 0; x < ow; x++) {
      const gx = x / G, i = Math.min(gw - 2, Math.floor(gx)), u = gx - i
      const k = j * gw + i
      const c = (gc[k] * (1 - u) + gc[k + 1] * u) * (1 - v) + (gc[k + gw] * (1 - u) + gc[k + gw + 1] * u) * v
      const r = (gr[k] * (1 - u) + gr[k + 1] * u) * (1 - v) + (gr[k + gw] * (1 - u) + gr[k + gw + 1] * u) * v
      if (!(c >= 0 && r >= 0 && c < src.width && r < src.height)) continue
      const idx = Math.floor(r) * src.width + Math.floor(c)
      const o = (y * ow + x) * 4
      if (colour(idx, px, o, nd, hideZero)) px[o + 3] = 255
    }
  }
  ctx.putImageData(img, 0, 0)
  return { url: canvas.toDataURL('image/png'), bounds: [[s, w], [n, e]], legend: legendFor(src, st) }
}

// returns a function that writes the colour of source pixel idx into px[o..o+2]; false = transparent
function painter(src: RasterSource, st: RasterStyle) {
  const bad = (v: number, nd: number | null, hz: boolean) => !Number.isFinite(v) || v === nd || (hz && v === 0)
  if (st.mode === 'rgb') {
    const b = st.rgb.map((i) => src.bands[Math.min(i, src.bands.length - 1)])
    const lim = st.rgb.map((i) => { const s = src.stats[Math.min(i, src.stats.length - 1)]; return st.stretch === 'minmax' ? [s.min, s.max] : [s.lo, s.hi] })
    return (idx, px, o, nd, hz) => {
      const r = b[0][idx], g = b[1][idx], bl = b[2][idx]
      if ((bad(r, nd, false) && bad(g, nd, false) && bad(bl, nd, false)) || (hz && r === 0 && g === 0 && bl === 0)) return false
      const t = (v: number, k: number) => Math.max(0, Math.min(255, ((v - lim[k][0]) / (lim[k][1] - lim[k][0] || 1)) * 255))
      px[o] = t(r, 0); px[o + 1] = t(g, 1); px[o + 2] = t(bl, 2)
      return true
    }
  }
  const band = src.bands[st.band] || src.bands[0], s = src.stats[st.band] || src.stats[0]
  if (st.mode === 'unique') {
    const colours = classColours(src, st)
    return (idx, px, o, nd, hz) => {
      const v = band[idx]
      if (bad(v, nd, hz)) return false
      const c = colours.get(v)
      if (!c) return false
      px[o] = c[0]; px[o + 1] = c[1]; px[o + 2] = c[2]
      return true
    }
  }
  const table = lut(RAMPS[st.ramp]?.stops || RAMPS.greys.stops)
  const lo = st.stretch === 'minmax' ? s.min : s.lo, hi = st.stretch === 'minmax' ? s.max : s.hi
  return (idx, px, o, nd, hz) => {
    const v = band[idx]
    if (bad(v, nd, hz)) return false
    const t = Math.max(0, Math.min(255, Math.round(((v - lo) / (hi - lo || 1)) * 255))) * 3
    px[o] = table[t]; px[o + 1] = table[t + 1]; px[o + 2] = table[t + 2]
    return true
  }
}

function classColours(src: RasterSource, st: RasterStyle): Map<number, number[]> {
  const s = src.stats[st.band] || src.stats[0]
  const values = s.unique || []
  const out = new Map<number, number[]>()
  values.forEach((v, i) => out.set(v, (src.palette && src.palette.get(v)) || classColor(i)))
  return out
}

function legendFor(src: RasterSource, st: RasterStyle): Rendered['legend'] {
  if (st.mode === 'rgb') return { kind: 'rgb', bands: st.rgb.map((i) => src.bandNames[i] || `Band ${i + 1}`) }
  if (st.mode === 'unique') {
    const items = [...classColours(src, st).entries()].filter(([v]) => !(st.hideZero && v === 0) && v !== src.noData)
    return { kind: 'classes', items: items.map(([value, c]) => ({ value, color: css(c) })) }
  }
  const s = src.stats[st.band] || src.stats[0]
  return { kind: 'ramp', colors: `linear-gradient(90deg, ${(RAMPS[st.ramp] || RAMPS.greys).stops.join(', ')})`,
           lo: st.stretch === 'minmax' ? s.min : s.lo, hi: st.stretch === 'minmax' ? s.max : s.hi }
}

// Identify: band values under a map click (at the resolution held here)
export function pixelAt(src: RasterSource, lat: number, lng: number): number[] | null {
  const [x, y] = src.fromLonLat(lng, lat)
  const [bx0, by0, bx1, by1] = src.bbox
  const c = Math.floor(((x - bx0) / (bx1 - bx0)) * src.width), r = Math.floor(((by1 - y) / (by1 - by0)) * src.height)
  if (!(c >= 0 && r >= 0 && c < src.width && r < src.height)) return null
  const vals = src.bands.map((b) => b[r * src.width + c])
  return vals.every((v) => !Number.isFinite(v) || v === src.noData) ? null : vals
}
