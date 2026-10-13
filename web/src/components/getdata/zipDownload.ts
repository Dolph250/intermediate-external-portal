import { strToU8, zipSync } from 'fflate'
import type { HttpError } from '../../store/types'
import { downloadUrl } from '../../services/api'
import { secureFetch } from '../../store/baseQuery'

// Downloads <name>.zip with four files:
//   <name>.<geojson|csv>    the dataset in its built-in format
//   <name>_metadata.json    catalogue metadata, machine-readable
//   <name>_metadata.csv     the same metadata as a table (Excel)
//   README.txt              a plain-language description of the whole dataset
//
// 1. Ask the access API for its ready-made ZIP (/download.zip, built by dataset_package.py).
// 2. If that server does not have the ZIP route yet (an older access_api.py answers 404),
//    build the same ZIP here in the browser from /download.geojson or /download.csv and the
//    dataset details the page already has. Keep this in step with server/dataset_package.py.

const PUBLISHER = 'Rwanda Space Agency (RSA) GeoHub'
const GEOM_TYPES = /geometry|geography|point|linestring|polygon/i
const GEOM_NAMES = ['geom', 'geometry', 'the_geom', 'shape', 'wkb_geometry', 'geog']
const isGeom = (c) => GEOM_TYPES.test(c.type || '') || GEOM_NAMES.includes((c.name || '').toLowerCase())
const BOM = '﻿'

async function get(url) {
  const r = await secureFetch(url)          // same address check and timeout as every API call
  if (r.ok) return r
  let msg = `The download failed (${r.status}).`
  try { const j = await r.json(); if (j.detail && j.detail !== 'Not Found' && typeof j.detail === 'string') msg = j.detail } catch {}
  const e: HttpError = new Error(msg); e.status = r.status
  throw e
}

function save(blob, fileName) {
  const a = document.createElement('a')
  a.href = URL.createObjectURL(blob)
  a.download = fileName
  document.body.appendChild(a); a.click(); a.remove()
  setTimeout(() => URL.revokeObjectURL(a.href), 60000)
}

// ---------------------------------------------------------------- reading the data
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

// ---------------------------------------------------------------- metadata
function metadata(d, fmt, name, records, access, note, spatial, prof) {
  const columns = (d.columnList || []).map((c) => {
    const col: Record<string, any> = { name: c.name, type: c.type || null, description: c.description || null, inFile: !(fmt === 'csv' && isGeom(c)) }
    if (isGeom(c) && fmt === 'geojson') col.inFile = 'as the GeoJSON geometry of each feature'
    if (prof[c.name]) col.profile = prof[c.name]
    return col
  })
  const known = new Set(columns.map((c) => c.name))
  Object.entries(prof).forEach(([k, p]) => { if (!known.has(k)) columns.push({ name: k, type: null, description: null, inFile: true, profile: p }) })
  const base = `${window.location.origin}${import.meta.env.BASE_URL || '/'}`.replace(/\/$/, '')
  return {
    title: d.title || d.name, name: d.name, identifier: d.fqn, description: d.description || '',
    theme: d.theme || null, tags: d.tags || [], owners: d.owners || [], publisher: PUBLISHER,
    source: d.source || null, provider: d.provider || null,
    lastUpdated: d.updatedAt ? new Date(d.updatedAt).toISOString().replace(/\.\d+Z$/, 'Z') : null,
    landingPage: `${base}/datasets/${d.fqn}`,
    spatial,
    columns,
    distribution: {
      file: `${name}.${fmt}`, format: fmt === 'geojson' ? 'GeoJSON' : 'CSV',
      mediaType: fmt === 'geojson' ? 'application/geo+json' : 'text/csv', encoding: 'UTF-8',
      crs: fmt === 'geojson' ? 'EPSG:4326' : null, records, ...(note ? { note } : {}),
    },
    download: {
      downloadedAt: new Date().toISOString().replace(/\.\d+Z$/, 'Z'),
      downloadedBy: access.email || null, accessRequest: access.id || null,
      usageType: access.usageType || null, purposes: access.purposes || null,
      accessValidUntil: access.expires ? new Date(access.expires * 1000).toISOString().slice(0, 10) : null,
    },
    packageFiles: {
      [`${name}.${fmt}`]: 'the data',
      [`${name}_metadata.json`]: 'this metadata, machine-readable',
      [`${name}_metadata.csv`]: 'the same metadata as a table',
      'README.txt': 'a plain-language description of the dataset',
    },
  }
}

function metadataCsv(m) {
  const esc = (v) => { const s = plain(v); return /[",\n\r]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s }
  const pad = Array(9).fill('')
  const rows = [['section', 'field', 'value', 'type', 'description', 'in_file', 'filled', 'empty', 'distinct', 'min', 'max', 'examples']]
  for (const k of ['title', 'name', 'identifier', 'description', 'theme', 'tags', 'owners', 'publisher', 'source', 'provider', 'lastUpdated', 'landingPage'])
    rows.push(['dataset', k, m[k], ...pad])
  if (m.spatial) {
    rows.push(['spatial', 'crs', m.spatial.crs, ...pad], ['spatial', 'geometryTypes', m.spatial.geometryTypes, ...pad])
    Object.entries(m.spatial.boundingBox).forEach(([k, v]) => rows.push(['spatial', `bbox_${k}`, v, ...pad]))
  }
  for (const c of m.columns) {
    const p = c.profile || {}
    rows.push(['column', c.name, '', c.type, c.description, c.inFile, p.filled ?? '', p.empty ?? '', p.distinct ?? '', p.min ?? '', p.max ?? '', p.examples])
  }
  for (const sec of ['distribution', 'download']) Object.entries(m[sec]).forEach(([k, v]) => rows.push([sec, k, v, ...pad]))
  Object.entries(m.packageFiles).forEach(([k, v]) => rows.push(['file', k, v, ...pad]))
  return BOM + rows.map((r) => r.map(esc).join(',')).join('\r\n') + '\r\n'
}

function wrap(text, indent = '', width = 88) {
  const lines = []; let line = indent
  for (const w of String(text || '').split(/\s+/).filter(Boolean)) {
    if (line.length + w.length + 1 > width && line.trim()) { lines.push(line.trimEnd()); line = indent }
    line += w + ' '
  }
  if (line.trim()) lines.push(line.trimEnd())
  return lines.join('\n') || `${indent}-`
}

function readme(m) {
  const d = m.distribution, dl = m.download, bar = '='.repeat(88), n = (x) => Number(x).toLocaleString('en-US')
  const out = [bar, String(m.title).toUpperCase(), m.identifier, `Published by ${m.publisher}`, bar, '',
    '1. ABOUT THIS DATASET', '-'.repeat(21), wrap(m.description || 'No description in the catalogue.'), '']
  const facts = [['Theme', m.theme], ['Tags', plain(m.tags)], ['Owners', plain(m.owners)], ['Source system', m.source],
    ['Provider', m.provider], ['Last updated', m.lastUpdated], ['Landing page', m.landingPage]].filter(([, v]) => v)
  const w = Math.max(...facts.map(([k]) => k.length))
  out.push(...facts.map(([k, v]) => `  ${k.padEnd(w)} : ${v}`), '',
    '2. WHAT IS IN THIS ZIP', '-'.repeat(22), ...Object.entries(m.packageFiles).map(([f, t]) => `  ${f.padEnd(32)} ${t}`), '',
    '3. THE DATA FILE', '-'.repeat(16), `  File      : ${d.file}`, `  Format    : ${d.format} (${d.mediaType}), ${d.encoding}`,
    `  Records   : ${n(d.records)}`)
  if (d.crs) out.push(`  CRS       : ${d.crs}`)
  if (d.note) out.push(wrap(`Note: ${d.note}`, '  '))
  if (m.spatial) {
    const b = m.spatial.boundingBox
    out.push(`  Geometry  : ${Object.entries(m.spatial.geometryTypes).map(([t, c]) => `${t} (${n(c)})`).join(', ')}`,
      `  Extent    : west ${b.west}, south ${b.south}, east ${b.east}, north ${b.north}`)
  }
  out.push('', '4. COLUMNS (DATA DICTIONARY)', '-'.repeat(28))
  m.columns.forEach((c, i) => {
    const p = c.profile
    out.push(`  ${String(i + 1).padStart(2)}. ${c.name}  [${c.type || 'unknown type'}]`)
    if (c.description) out.push(wrap(c.description, '      '))
    if (c.inFile === false) out.push('      Not in the CSV file (geometry; download the layer as GeoJSON for shapes).')
    else if (typeof c.inFile === 'string') out.push(`      Stored ${c.inFile}.`)
    if (p) {
      out.push(`      filled ${n(p.filled)}, empty ${n(p.empty)}, distinct ${n(p.distinct)}${'min' in p ? `, min ${p.min}, max ${p.max}` : ''}`)
      if (p.examples?.length) out.push(`      e.g. ${p.examples.join(' | ')}`)
    }
  })
  out.push('', '5. HOW TO OPEN IT', '-'.repeat(17))
  if (d.format === 'GeoJSON') out.push(
    `  QGIS        Layer > Add Layer > Add Vector Layer, choose ${d.file}`,
    `  ArcGIS Pro  Geoprocessing > JSON To Features, input ${d.file}`,
    `  Python      import geopandas as gpd; gdf = gpd.read_file('${d.file}')`,
    `  R           sf::st_read('${d.file}')`)
  else out.push(
    `  Excel       Data > From Text/CSV, choose ${d.file} (UTF-8)`,
    `  Python      import pandas as pd; df = pd.read_csv('${d.file}')`,
    `  R           read.csv('${d.file}', encoding = 'UTF-8')`)
  const year = (m.lastUpdated || dl.downloadedAt).slice(0, 4)
  out.push(`  Metadata    ${m.name}_metadata.json (code) or ${m.name}_metadata.csv (Excel)`, '',
    '6. LICENCE, CITATION AND TERMS', '-'.repeat(30), '  Licence : See the dataset page or ask the data owner.',
    wrap(`Cite as: ${PUBLISHER} (${year}). ${m.title} [${d.format} dataset]. Identifier ${m.identifier}. Downloaded ${dl.downloadedAt.slice(0, 10)}.`, '  '),
    wrap('This copy was released to the person named below under an approved access request. Use it for the purpose stated in that request and do not redistribute it without permission from the data owner.', '  '), '',
    '7. THIS DOWNLOAD', '-'.repeat(16), `  Downloaded at : ${dl.downloadedAt}`, `  Downloaded by : ${dl.downloadedBy || '-'}`,
    `  Access request: ${dl.accessRequest || '-'}`, `  Usage         : ${dl.usageType || '-'}  ${plain(dl.purposes)}`,
    `  Access valid until: ${dl.accessValidUntil || 'no end date'}`, '', bar)
  return out.join('\n') + '\n'
}

// ---------------------------------------------------------------- the download
export async function downloadDatasetZip(d, access, fmt) {
  const name = d.name || d.fqn.split('.').pop()
  const zipName = `${name}.zip`

  // 1. the server's ZIP
  try {
    const r = await get(downloadUrl(d.fqn, access.token, 'zip'))
    save(await r.blob(), zipName)
    return
  } catch (e) {
    if (e.status !== 404) throw e            // token or data problem: show it
  }

  // 2. build it here
  let body, records, spatial = null, prof = {}, note = null
  if (fmt === 'geojson') {
    try {
      const fc = await (await get(downloadUrl(d.fqn, access.token, 'geojson'))).json()
      const feats = (fc.features || []).filter((f) => f.geometry)
      records = feats.length
      body = JSON.stringify({ type: 'FeatureCollection', name, features: feats })
      const keys = [...new Set<string>(feats.slice(0, 500).flatMap((f) => Object.keys(f.properties || {})))]
      prof = profile(keys, feats.map((f) => keys.map((k) => f.properties?.[k])))
      spatial = geometrySummary(feats)
    } catch (e) {
      if (e.status !== 404 && e.status !== 503) throw e
      fmt = 'csv'
      note = 'Geometry is not available from the server yet, so the table is CSV.'
    }
  }
  if (fmt === 'csv') {
    let text = await (await get(downloadUrl(d.fqn, access.token, 'csv'))).text()
    if (text.startsWith(BOM)) text = text.slice(1)
    const [cols = [], ...rows] = parseCsv(text)
    records = rows.length
    prof = profile(cols, rows)
    body = BOM + text                         // BOM so Excel reads accents
  }
  const meta = metadata(d, fmt, name, records, access, note, spatial, prof)
  const zipped = zipSync({
    [`${name}.${fmt}`]: strToU8(body),
    [`${name}_metadata.json`]: strToU8(JSON.stringify(meta, null, 2)),
    [`${name}_metadata.csv`]: strToU8(metadataCsv(meta)),
    'README.txt': strToU8(readme(meta)),
  }, { level: 6 })
  save(new Blob([zipped], { type: 'application/zip' }), zipName)
}
