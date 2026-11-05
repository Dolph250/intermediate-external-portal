import { strToU8, zipSync } from 'fflate'
import type { HttpError } from '../../store/types'
import { downloadAsUrl, downloadUrl } from '../../services/api'
import { secureFetch } from '../../store/baseQuery'

// The "Download" sub-tab: the visitor picks a format in a drop-down and gets <name>_<format>.zip:
//   <name>.<ext>            the data in the chosen format
//   <name>_metadata.json    catalogue metadata (JSON)
//   <name>_metadata.txt     the same metadata as plain text
//   README.md               the dataset, its columns and how to open the file
//
// Formats (mirrors EXPORTS / FORMATS_BY_KIND in server/dataset_package.py):
//   vector data   GeoJSON, Shapefile, CSV, KML / KMZ, GeoPackage
//   raster data   GeoTIFF
//   plain tables  CSV, Excel, JSON
//
// 1. The access API builds the ZIP (GET /data/{fqn}/download/{format}, dataset_package.py).
// 2. A data server without that route (an older access_api.py answers 404 "Not Found") still
//    serves the layer as GeoJSON (/download.geojson): every vector format is then converted
//    here in the browser (convert.ts), so the visitor gets the same ZIP either way.
//    Raster (GeoTIFF) downloads need the updated server: the browser cannot read the database.

const PUBLISHER = 'Rwanda Space Agency (RSA) GeoHub'
const GEOM_TYPES = /geometry|geography|point|linestring|polygon/i
const GEOM_NAMES = ['geom', 'geometry', 'the_geom', 'shape', 'wkb_geometry', 'geog']
const isGeom = (c) => GEOM_TYPES.test(c.type || '') || GEOM_NAMES.includes((c.name || '').toLowerCase())
const BOM = '﻿'

// error.missingRoute: the server has no such address at all (FastAPI's plain 404 "Not Found"),
// as opposed to a 404 that explains a data problem
// Downloads may take minutes: the server first builds the file (an image is exported from GeoHub,
// a big layer is read page by page), so they get 10 minutes instead of the usual 2.
const DOWNLOAD_TIMEOUT = 600000
async function get(url) {
  let r
  try {
    r = await secureFetch(url, { timeout: DOWNLOAD_TIMEOUT })   // same address check as every API call
  } catch (err) {
    if (err?.name === 'AbortError' || /abort/i.test(String(err?.message))) {
      throw new Error('The server took more than 10 minutes to prepare this file. Large images take time: '
        + 'try again later, or contact the Rwanda Space Agency for the full file.')
    }
    // The browser says only "Failed to fetch" when the data server cannot be reached at all
    if (err instanceof TypeError || /failed to fetch|networkerror|load failed/i.test(String(err?.message))) {
      throw new Error('The data server could not be reached. It may be restarting or stopped: check that the '
        + '"data access 8030" window is running, then try again. If it keeps happening, the error is shown in that window.')
    }
    throw err
  }
  if (r.ok) return r
  let msg = r.status === 500 || r.status === 502
    ? `The server stopped while preparing the file (${r.status}). A very large image can use more memory than `
      + 'the server allows; try again later, or contact the Rwanda Space Agency for the full file.'
    : `The download failed (${r.status}).`, detail = null
  try { const j = await r.json(); detail = j.detail; if (detail && detail !== 'Not Found' && typeof detail === 'string') msg = detail } catch {}
  const e: HttpError & { missingRoute?: boolean } = new Error(msg); e.status = r.status
  e.missingRoute = r.status === 404 && (detail === 'Not Found' || detail === null)
  throw e
}

function save(blob, fileName) {
  const a = document.createElement('a')
  a.href = URL.createObjectURL(blob)
  a.download = fileName
  document.body.appendChild(a); a.click(); a.remove()
  setTimeout(() => URL.revokeObjectURL(a.href), 60000)
}

// ---------------------------------------------------------------- formats
export interface DownloadFormat { id: string; label: string; ext: string; about: string; available?: boolean; native?: boolean; reason?: string }
export const FORMATS: Record<string, DownloadFormat> = {
  geojson: { id: 'geojson', label: 'GeoJSON', ext: 'geojson', about: 'Web maps, QGIS, ArcGIS Pro, geopandas. One file, WGS 84.' },
  shapefile: { id: 'shapefile', label: 'Shapefile', ext: 'shp', about: 'ESRI Shapefile (.shp .shx .dbf .prj). ArcGIS Pro, ArcMap, QGIS.' },
  csv: { id: 'csv', label: 'CSV', ext: 'csv', about: 'Excel, R, pandas. Map layers include the geometry as WKT.' },
  kml: { id: 'kml', label: 'KML / KMZ', ext: 'kml', about: 'Google Earth and most GPS / mobile mapping apps (.kml and zipped .kmz).' },
  gpkg: { id: 'gpkg', label: 'GeoPackage', ext: 'gpkg', about: 'OGC GeoPackage: one file, full field names. QGIS, ArcGIS Pro.' },
  geotiff: { id: 'geotiff', label: 'GeoTIFF', ext: 'tif', about: 'Raster image in its own projection. ArcGIS Pro, QGIS, rasterio.' },
  xlsx: { id: 'xlsx', label: 'Excel', ext: 'xlsx', about: 'Excel workbook with a Data sheet and a Metadata sheet.' },
  json: { id: 'json', label: 'JSON', ext: 'json', about: 'The rows as a JSON list of records, for code and web apps.' },
}
const BY_KIND = { vector: ['geojson', 'shapefile', 'csv', 'kml', 'gpkg'], raster: ['geotiff'], table: ['csv', 'xlsx', 'json'] }

// 'vector' | 'table' | 'raster'
export function datasetKind(d): 'vector' | 'table' | 'raster' {
  if (d.kind === 'vector' || d.kind === 'table' || d.kind === 'raster') return d.kind
  if (d.dataType === 'Raster' || (d.columnList || []).some((c) => /raster/i.test(c.type || ''))) return 'raster'
  const geo = d.format === 'geojson' || d.arcgis || (d.columnList || []).some(isGeom)
  return geo ? 'vector' : 'table'
}

// The formats offered for this dataset, its own (native) format first. The server sends the
// list with the dataset; the same list is built here when it does not.
export function formatsFor(d): DownloadFormat[] {
  const kind = datasetKind(d), ok = BY_KIND[kind]
  const sent = Array.isArray(d.downloadFormats) ? d.downloadFormats.filter((f) => f.available !== false && ok.includes(f.id)) : []
  if (sent.length) return sent.map((f, i) => ({ ...FORMATS[f.id], ...f, native: f.native ?? i === 0 }))
  const native = kind === 'raster' ? 'geotiff' : kind === 'vector' ? 'geojson' : 'csv'
  return ok.map((k) => ({ ...FORMATS[k], available: true, native: k === native }))
}

// ---------------------------------------------------------------- the download
// Progress of a download: 'preparing' while the server builds the file (size unknown yet),
// then 'downloading' with bytes received / total.
export interface DownloadProgress { phase: 'preparing' | 'downloading'; loaded?: number; total?: number }

async function readWithProgress(r: Response, onProgress?: (p: DownloadProgress) => void): Promise<Blob> {
  const total = Number(r.headers.get('Content-Length')) || 0
  if (!onProgress || !r.body) return r.blob()
  const reader = r.body.getReader()
  const parts: BlobPart[] = []
  let loaded = 0
  onProgress({ phase: 'downloading', loaded, total })
  for (;;) {
    const { done, value } = await reader.read()
    if (done) break
    parts.push(value)
    loaded += value.length
    onProgress({ phase: 'downloading', loaded, total })
  }
  return new Blob(parts, { type: r.headers.get('Content-Type') || 'application/zip' })
}

export async function downloadDatasetAs(d, access, format: string, onProgress?: (p: DownloadProgress) => void) {
  const name = d.name || d.fqn.split('.').pop()
  const choice = formatsFor(d).find((f) => f.id === format)
  if (!choice) {
    const kind = datasetKind(d)
    throw new Error(`Download not possible (format conflict): ${FORMATS[format]?.label || format} is not offered for this `
      + `${kind === 'raster' ? 'raster dataset (GeoTIFF only)' : kind === 'vector' ? 'vector dataset' : 'table'}.`)
  }
  try {
    onProgress?.({ phase: 'preparing' })
    const r = await get(downloadAsUrl(d.fqn, access.token, format))
    save(await readWithProgress(r, onProgress), `${name}_${format}.zip`)
    return
  } catch (e) {
    if (!e.missingRoute) throw e                // a real answer from the server (access, data): show it
    if (format === 'geotiff') {
      throw new Error('GeoTIFF downloads are prepared by the data server, which has not been updated for raster '
        + 'downloads yet (access_api.py, dataset_package.py, data_package.py). Please try again after the update.')
    }
  }
  await buildInBrowser(d, access, format)
}

// ---------------------------------------------------------------- built here (older servers)
function parseCsv(text) {
  const rows = []; let row = [], cell = '', q = false
  for (let i = 0; i < text.length; i++) {
    const ch = text[i]
    if (q) {
      if (ch === '"' && text[i + 1] === '"') { cell += '"'; i++ }
      else if (ch === '"') q = false
      else cell += ch
    } else if (ch === '"') q = true
    else if (ch === ',') { row.push(cell); cell = '' }
    else if (ch === '\n' || ch === '\r') {
      if (ch === '\r' && text[i + 1] === '\n') i++
      row.push(cell); rows.push(row); row = []; cell = ''
    } else cell += ch
  }
  if (cell || row.length) { row.push(cell); rows.push(row) }
  return rows.filter((r) => r.length > 1 || r[0] !== '')
}

const plain = (v) => (v == null ? '' : Array.isArray(v) ? v.map(plain).join('; ') : typeof v === 'object' ? JSON.stringify(v) : String(v))
const md = (v) => plain(v).replace(/\|/g, '\\|').replace(/\n/g, ' ').trim() || '-'

function profile(cols, rows) {
  const out: Record<string, any> = {}
  cols.forEach((c, i) => {
    const vals = rows.map((r) => r[i]).filter((v) => v !== null && v !== undefined && v !== '')
    const nums = vals.filter((v) => typeof v !== 'boolean').map((v) => (typeof v === 'number' ? v : Number(String(v).replace(/,/g, '')))).filter((n) => Number.isFinite(n))
    const examples = [...new Set(vals.map((v) => plain(v).slice(0, 40)))].slice(0, 3)
    const p: Record<string, any> = { filled: vals.length, empty: rows.length - vals.length, distinct: new Set(vals.slice(0, 5000).map(plain)).size, examples }
    if (vals.length && nums.length === vals.length) { p.min = Math.min(...nums); p.max = Math.max(...nums) }
    out[c] = p
  })
  return out
}

function geometrySummary(features) {
  const types = {}; const box = [180, 90, -180, -90]
  const walk = (c) => {
    if (!c) return
    if (typeof c[0] === 'number') { box[0] = Math.min(box[0], c[0]); box[1] = Math.min(box[1], c[1]); box[2] = Math.max(box[2], c[0]); box[3] = Math.max(box[3], c[1]) }
    else c.forEach(walk)
  }
  for (const f of features) { const g = f.geometry; if (g?.type) { types[g.type] = (types[g.type] || 0) + 1; walk(g.coordinates) } }
  if (!Object.keys(types).length) return null
  const r = (n) => Math.round(n * 1e6) / 1e6
  return { geometryTypes: types, crs: 'EPSG:4326 (WGS 84, longitude/latitude)',
    boundingBox: { west: r(box[0]), south: r(box[1]), east: r(box[2]), north: r(box[3]) } }
}

const LABEL = { geojson: 'GeoJSON', shapefile: 'Shapefile', csv: 'CSV', kml: 'KML / KMZ', gpkg: 'GeoPackage', xlsx: 'Excel', json: 'JSON' }
const MEDIA = { geojson: 'application/geo+json', shapefile: 'application/x-esri-shape', csv: 'text/csv',
  kml: 'application/vnd.google-earth.kml+xml', gpkg: 'application/geopackage+sqlite3', json: 'application/json' }
const GEOM_IN = { geojson: 'as the GeoJSON geometry of each feature', shapefile: 'as the shape of each record',
  gpkg: 'in the geom column (GeoPackage geometry)', kml: 'as the Placemark geometry', csv: 'as WKT text in the geometry_wkt column' }

function metadata(d, fmt, name, records, access, note, spatial, prof, files: Record<string, string>, withGeometry: boolean) {
  const columns = (d.columnList || []).map((c) => {
    const col: Record<string, any> = { name: c.name, type: c.type || null, description: c.description || null, inFile: true }
    if (isGeom(c)) col.inFile = withGeometry ? GEOM_IN[fmt] : false
    if (prof[c.name]) col.profile = prof[c.name]
    return col
  })
  const known = new Set(columns.map((c) => c.name))
  Object.entries(prof).forEach(([k, p]) => { if (!known.has(k)) columns.push({ name: k, type: null, description: null, inFile: true, profile: p }) })
  const base = `${window.location.origin}${import.meta.env.BASE_URL || '/'}`.replace(/\/$/, '')
  const file = Object.keys(files)[0]
  return {
    title: d.title || d.name, name: d.name, description: d.description || '',
    theme: d.theme || null, tags: d.tags || [], owners: d.owners || [], publisher: PUBLISHER,
    provider: d.provider || null,
    // the catalogue's public custom properties, by display name (never an internal "agol..." key)
    properties: Object.fromEntries((d.properties || []).map((p) => [p.label, String(p.value ?? '').replace(/\*\*/g, '')])),
    lastUpdated: d.updatedAt ? new Date(d.updatedAt).toISOString().replace(/\.\d+Z$/, 'Z') : null,
    landingPage: `${base}/datasets/${d.fqn}`,
    spatial,
    columns,
    distribution: {
      file, format: LABEL[fmt] || fmt.toUpperCase(), mediaType: MEDIA[fmt] || 'application/octet-stream',
      encoding: ['gpkg', 'shapefile'].includes(fmt) ? null : 'UTF-8',
      crs: withGeometry ? 'EPSG:4326' : null, records, ...(note ? { note } : {}),
    },
    download: {
      downloadedAt: new Date().toISOString().replace(/\.\d+Z$/, 'Z'),
      downloadedBy: access.email || null, accessRequest: access.id || null,
      usageType: access.usageType || null, purposes: access.purposes || null,
      accessValidUntil: access.expires ? new Date(access.expires * 1000).toISOString().slice(0, 10) : null,
    },
    packageFiles: { ...files, [`${name}_metadata.json`]: 'metadata of the dataset (JSON)',
      [`${name}_metadata.txt`]: 'the same metadata as plain text (opens in any text editor)', 'README.md': 'this description' },
  }
}

// <name>_metadata.txt: the same metadata as plain text, every field under its display name
function metadataText(m) {
  const rule = '-'.repeat(60), d = m.distribution, dl = m.download
  const out = [m.title, '='.repeat(Math.min(Math.max(m.title.length, 20), 80)), '']
  const props = m.properties || {}
  ;[['Description', m.description], ['Theme', props.Theme ? null : m.theme], ['Tags', plain(m.tags)], ['Owners', plain(m.owners)],
    ['Publisher', m.publisher], ['Last updated', m.lastUpdated], ['Landing page', m.landingPage]]
    .forEach(([k, v]) => { if (v) out.push(`${k}: ${v}`) })
  if (Object.keys(props).length) {
    out.push('', 'PROPERTIES', rule)
    Object.entries(props).forEach(([k, v]) => {
      const s = String(v).trim()
      out.push(s.includes('\n') || s.length > 70 ? `${k}:\n${s}` : `${k}: ${s}`)
    })
  }
  out.push('', 'THE DATA', rule, `File: ${d.file}`, `Format: ${d.format}`, `Records: ${Number(d.records).toLocaleString('en-US')}`)
  if (d.crs) out.push(`Coordinate system: ${d.crs}`)
  if (d.note) out.push(`Note: ${d.note}`)
  if (m.columns?.length) {
    out.push('', 'COLUMNS', rule)
    m.columns.forEach((c, i) => out.push(`${i + 1}. ${c.name} (${c.type || '-'})${c.description ? `: ${c.description}` : ''}`))
  }
  out.push('', 'THIS DOWNLOAD', rule, `Downloaded at: ${dl.downloadedAt}`)
  if (dl.downloadedBy) out.push(`Downloaded by: ${dl.downloadedBy}`)
  if (dl.accessRequest) out.push(`Access request: ${dl.accessRequest}`)
  if (dl.accessValidUntil) out.push(`Access valid until: ${dl.accessValidUntil}`)
  return out.join('\n') + '\n'
}

function readme(m) {
  const d = m.distribution, dl = m.download, n = (x) => Number(x).toLocaleString('en-US')
  const out = [`# ${m.title}`, '', `Published by ${m.publisher}`, '',
    '## About this dataset', '', m.description || 'No description in the catalogue.', '']
  const props = m.properties || {}
  const facts = [['Theme', props.Theme ? null : m.theme], ['Tags', plain(m.tags)], ['Owners', plain(m.owners)],
    ['Provider', props['Data Provider'] ? null : m.provider], ['Last updated', m.lastUpdated], ['Landing page', m.landingPage],
    ...Object.entries(props)].filter(([, v]) => v)
  if (facts.length) out.push('| | |', '|---|---|', ...facts.map(([k, v]) => `| **${k}** | ${md(v)} |`), '')
  out.push('## What is in this ZIP', '', '| File | Contents |', '|---|---|',
    ...Object.entries(m.packageFiles).map(([f, t]) => `| \`${f}\` | ${md(t)} |`), '',
    '## The data', '', '| | |', '|---|---|', `| **File** | \`${d.file}\` |`,
    `| **Format** | ${d.format} (\`${d.mediaType}\`)${d.encoding ? `, ${d.encoding}` : ''} |`, `| **Records** | ${n(d.records)} |`)
  if (d.crs) out.push(`| **Coordinate system** | ${d.crs} |`)
  if (m.spatial) {
    const b = m.spatial.boundingBox
    out.push(`| **Geometry** | ${Object.entries(m.spatial.geometryTypes).map(([t, c]) => `${t} (${n(c)})`).join(', ')} |`,
      `| **Extent (WGS 84)** | west ${b.west}, south ${b.south}, east ${b.east}, north ${b.north} |`)
  }
  out.push('')
  if (d.note) out.push(`> **Note:** ${d.note}`, '')
  out.push('## Columns (data dictionary)', '', '| # | Column | Type | Description | Values |', '|---|---|---|---|---|')
  m.columns.forEach((c, i) => {
    const p = c.profile
    let desc = c.description || ''
    if (c.inFile === false) desc += ' *(geometry: not in this file)*'
    else if (typeof c.inFile === 'string') desc += ` *(stored ${c.inFile})*`
    const vals = p ? `filled ${n(p.filled)}, empty ${n(p.empty)}, distinct ${n(p.distinct)}${'min' in p ? `, min ${p.min}, max ${p.max}` : ''}`
      + (p.examples?.length ? `; e.g. ${p.examples.join(', ')}` : '') : ''
    out.push(`| ${i + 1} | \`${c.name}\` | ${md(c.type)} | ${md(desc)} | ${md(vals)} |`)
  })
  out.push('', '## How to open it', '', '| Software | How |', '|---|---|')
  const f = d.file, py = `| Python | \`import geopandas as gpd; gdf = gpd.read_file('${f}')\` |`, r = `| R | \`sf::st_read('${f}')\` |`
  if (d.format === 'GeoJSON') out.push(`| QGIS | Layer > Add Layer > Add Vector Layer, choose \`${f}\` |`,
    `| ArcGIS Pro | Geoprocessing > JSON To Features, input \`${f}\` |`, py, r)
  else if (d.format === 'Shapefile') out.push(`| ArcGIS Pro | Map > Add Data, choose \`${f}\` (keep the .shx .dbf .prj next to it) |`,
    `| QGIS | drag \`${f}\` onto the map |`, py, r, '| Note | field names are cut to 10 characters (a Shapefile limit); full names are in the metadata |')
  else if (d.format === 'GeoPackage') out.push(`| ArcGIS Pro | Catalog > Add Folder Connection, open \`${f}\`, drag the layer onto the map |`,
    `| QGIS | drag \`${f}\` onto the map |`, py, r)
  else if (d.format === 'KML / KMZ') out.push(`| Google Earth | File > Open, choose \`${f}\` or the \`.kmz\` |`,
    `| ArcGIS Pro | Geoprocessing > KML To Layer, input the \`.kmz\` or \`${f}\` |`, `| QGIS | drag \`${f}\` onto the map |`)
  else out.push(
    `| Excel | Data > From Text/CSV, choose \`${d.file}\` (UTF-8) |`,
    `| Python | \`import pandas as pd; df = pd.read_csv('${d.file}')\` |`,
    `| R | \`read.csv('${d.file}', encoding = 'UTF-8')\` |`,
    '| QGIS | Add Delimited Text Layer, geometry from the `geometry_wkt` column (WKT) |',
    '| ArcGIS Pro | XY Table To Point with the longitude / latitude columns (points) |')
  const year = (m.lastUpdated || dl.downloadedAt).slice(0, 4)
  out.push(`| Metadata | \`${m.name}_metadata.json\` (any JSON reader) or \`${m.name}_metadata.txt\` (any text editor) |`, '',
    '## Licence, citation and terms', '', `**Licence / terms of use:** ${props['Terms Of Use'] || 'see the dataset page or ask the data owner.'}`, '',
    `**Cite as:** ${PUBLISHER} (${year}). *${m.title}* [${d.format} dataset]. ${m.landingPage}. Downloaded ${dl.downloadedAt.slice(0, 10)}.`, '',
    'This copy was released to the person named below under an approved access request. Use it for the purpose stated in that request and do not redistribute it without permission from the data owner.', '',
    '## This download', '', '| | |', '|---|---|', `| **Downloaded at** | ${dl.downloadedAt} |`,
    `| **Downloaded by** | ${md(dl.downloadedBy)} |`, `| **Access request** | ${md(dl.accessRequest)} |`,
    `| **Usage** | ${md(dl.usageType)} ${dl.purposes ? md(dl.purposes) : ''} |`,
    `| **Access valid until** | ${dl.accessValidUntil || 'no end date'} |`, '')
  return out.join('\n')
}

async function buildInBrowser(d, access, fmt) {
  const name = d.name || d.fqn.split('.').pop()
  const title = d.title || name
  const old = (f) => downloadUrl(d.fqn, access.token, f)
  const out: Record<string, Uint8Array> = {}
  let files: Record<string, string> = {}
  let records = 0, spatial = null, prof = {}, note = null, withGeometry = false

  // vector data: the layer with its geometry, converted here into the chosen format
  let feats = null
  if (datasetKind(d) === 'vector') {
    try {
      const fc = await (await get(old('geojson'))).json()
      feats = (fc.features || []).filter((f) => f.geometry)
    } catch (e) {
      if (fmt !== 'csv' || (e.status !== 404 && e.status !== 503)) throw e
      note = `The geometry was not available from the server (${e.message}), so the CSV has the attributes only.`
    }
  }
  if (feats) {
    const cv = await import('./convert')
    withGeometry = true
    records = feats.length
    const keys = cv.columnsOf(feats)
    prof = profile(keys, feats.map((f) => keys.map((k) => f.properties?.[k])))
    spatial = geometrySummary(feats)
    if (fmt === 'geojson') {
      out[`${name}.geojson`] = strToU8(JSON.stringify({ type: 'FeatureCollection', name, features: feats }))
    } else if (fmt === 'shapefile') {
      const shp = cv.toShapefile(feats, name)
      Object.assign(out, shp.files)
      for (const k of Object.keys(shp.files)) if (k.endsWith('.shp')) files[k] = 'the features (with .shx index, .dbf attributes, .prj WGS 84, .cpg UTF-8)'
      if (shp.notes.length) note = `Shapefile: ${shp.notes.join('; ')}.`
    } else if (fmt === 'kml') {
      const kml = cv.toKml(feats, name, title)
      out[`${name}.kml`] = strToU8(kml); out[`${name}.kmz`] = cv.toKmz(kml)
      files = { [`${name}.kml`]: 'the features as KML (WGS 84)', [`${name}.kmz`]: 'the same KML, zipped (KMZ)' }
    } else if (fmt === 'gpkg') {
      out[`${name}.gpkg`] = await cv.toGpkg(feats, name, title, d.description || '')
    } else if (fmt === 'csv') {
      out[`${name}.csv`] = strToU8(cv.toCsv(feats))
    } else {
      throw new Error(`Download not possible (format conflict): ${LABEL[fmt] || fmt} is not offered for vector data.`)
    }
  } else {
    // a plain table (or a layer whose geometry is not on the server): the rows as CSV
    if (fmt !== 'csv') throw new Error(`${LABEL[fmt] || fmt} needs the updated data server. Choose CSV for now.`)
    let text = await (await get(old('csv'))).text()
    if (text.startsWith(BOM)) text = text.slice(1)
    const [cols = [], ...rows] = parseCsv(text)
    records = rows.length
    prof = profile(cols, rows)
    out[`${name}.csv`] = strToU8(BOM + text)                 // BOM so Excel reads accents
  }
  if (!Object.keys(files).length) files = { [Object.keys(out)[0]]: 'the data' }
  const meta = metadata(d, fmt, name, records, access, note, spatial, prof, files, withGeometry)
  const zipped = zipSync({
    ...out,
    [`${name}_metadata.json`]: strToU8(JSON.stringify(meta, null, 2)),
    [`${name}_metadata.txt`]: strToU8(metadataText(meta)),
    'README.md': strToU8(readme(meta)),
  }, { level: 6 })
  save(new Blob([zipped as BlobPart], { type: 'application/zip' }), `${name}_${fmt}.zip`)
}
