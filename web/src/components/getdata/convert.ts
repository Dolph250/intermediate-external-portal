// Converts a GeoJSON FeatureCollection (WGS 84) into the download formats, in the browser:
//   shapefile  .shp .shx .dbf .prj .cpg   (one set per geometry kind: points / lines / polygons)
//   kml        .kml and .kmz (zipped doc.kml)
//   csv        attributes + longitude/latitude (points) + geometry_wkt
//   gpkg       OGC GeoPackage 1.2 (SQLite via sql.js, loaded only for this format)
//   geojson    as it is
// Used when the data server cannot convert (an access_api.py older than the format drop-down):
// the server's GeoJSON download is converted here, so every vector format still works.
// Keep in step with server/dataset_package.py and server/data_package.py (_write_shapefile).
import { zipSync, strToU8 } from 'fflate'

export type Files = Record<string, Uint8Array>
type Geom = { type: string; coordinates?: any; geometries?: Geom[] }
type Feature = { type: 'Feature'; geometry: Geom | null; properties: Record<string, any> | null }

export const WGS84_PRJ = 'GEOGCS["GCS_WGS_1984",DATUM["D_WGS_1984",SPHEROID["WGS_1984",6378137.0,298.257223563]],'
  + 'PRIMEM["Greenwich",0.0],UNIT["Degree",0.0174532925199433]]'

// ------------------------------------------------------------------ helpers
export function columnsOf(features: Feature[]): string[] {
  const cols: string[] = []
  for (const f of features.slice(0, 500)) for (const k of Object.keys(f.properties || {})) if (!cols.includes(k)) cols.push(k)
  return cols
}
const cell = (v) => (v == null ? null : typeof v === 'object' ? JSON.stringify(v) : v)
const enc = new TextEncoder()

function walk(c, box: number[]) {
  if (!c) return
  if (typeof c[0] === 'number') {
    box[0] = Math.min(box[0], c[0]); box[1] = Math.min(box[1], c[1]); box[2] = Math.max(box[2], c[0]); box[3] = Math.max(box[3], c[1])
  } else for (const x of c) walk(x, box)
}
const emptyBox = () => [Infinity, Infinity, -Infinity, -Infinity]

// ------------------------------------------------------------------ WKT + CSV
const pt = (p) => `${p[0]} ${p[1]}`
const ring = (r) => r.map(pt).join(', ')
export function toWkt(g: Geom | null): string {
  if (!g) return ''
  const c = g.coordinates
  switch (g.type) {
    case 'Point': return `POINT (${pt(c)})`
    case 'MultiPoint': return `MULTIPOINT (${c.map((p) => `(${pt(p)})`).join(', ')})`
    case 'LineString': return `LINESTRING (${ring(c)})`
    case 'MultiLineString': return `MULTILINESTRING (${c.map((l) => `(${ring(l)})`).join(', ')})`
    case 'Polygon': return `POLYGON (${c.map((r) => `(${ring(r)})`).join(', ')})`
    case 'MultiPolygon': return `MULTIPOLYGON (${c.map((p) => `(${p.map((r) => `(${ring(r)})`).join(', ')})`).join(', ')})`
    case 'GeometryCollection': return `GEOMETRYCOLLECTION (${(g.geometries || []).map(toWkt).join(', ')})`
    default: return ''
  }
}

export function toCsv(features: Feature[]): string {
  const cols = columnsOf(features)
  const points = features.length > 0 && features.every((f) => !f.geometry || f.geometry.type === 'Point')
  const head = [...cols, ...(points ? ['longitude', 'latitude'] : []), 'geometry_wkt']
  const q = (v) => { const s = v == null ? '' : String(cell(v)); return /[",\r\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s }
  const rows = features.map((f) => {
    const g = f.geometry
    const extra = points ? (g ? [g.coordinates[0], g.coordinates[1]] : ['', '']) : []
    return [...cols.map((k) => f.properties?.[k]), ...extra, toWkt(g)].map(q).join(',')
  })
  return '﻿' + [head.map(q).join(','), ...rows].join('\r\n') + '\r\n'      // BOM so Excel reads accents
}

// ------------------------------------------------------------------ KML / KMZ
const x = (s) => String(s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&apos;' })[c])
const kc = (c) => c.map((p) => `${p[0]},${p[1]}${p.length > 2 ? `,${p[2]}` : ''}`).join(' ')
function kmlGeom(g: Geom): string {
  const c = g.coordinates
  switch (g.type) {
    case 'Point': return `<Point><coordinates>${kc([c])}</coordinates></Point>`
    case 'LineString': return `<LineString><tessellate>1</tessellate><coordinates>${kc(c)}</coordinates></LineString>`
    case 'Polygon': return '<Polygon>' + `<outerBoundaryIs><LinearRing><coordinates>${kc(c[0])}</coordinates></LinearRing></outerBoundaryIs>`
      + c.slice(1).map((r) => `<innerBoundaryIs><LinearRing><coordinates>${kc(r)}</coordinates></LinearRing></innerBoundaryIs>`).join('') + '</Polygon>'
    case 'MultiPoint': case 'MultiLineString': case 'MultiPolygon': {
      const part = g.type.slice(5)
      return `<MultiGeometry>${c.map((p) => kmlGeom({ type: part, coordinates: p })).join('')}</MultiGeometry>`
    }
    case 'GeometryCollection': return `<MultiGeometry>${(g.geometries || []).map(kmlGeom).join('')}</MultiGeometry>`
    default: return ''
  }
}
export function toKml(features: Feature[], name: string, title?: string): string {
  const cols = columnsOf(features)
  const label = cols.find((c) => ['name', 'title', 'label', 'nom', 'izina'].includes(c.toLowerCase()))
  const out = ['<?xml version="1.0" encoding="UTF-8"?>', '<kml xmlns="http://www.opengis.net/kml/2.2"><Document>',
    `<name>${x(title || name)}</name>`,
    '<Style id="f"><LineStyle><color>ff0ec2ff</color><width>2</width></LineStyle><PolyStyle><color>59d79d00</color></PolyStyle>'
    + '<IconStyle><color>ffd79d00</color><scale>0.8</scale></IconStyle></Style>']
  features.forEach((f, i) => {
    if (!f.geometry) return
    const p = f.properties || {}
    const data = Object.entries(p).filter(([, v]) => v != null).map(([k, v]) => `<Data name="${x(k)}"><value>${x(cell(v))}</value></Data>`).join('')
    out.push(`<Placemark><name>${x(label && p[label] != null ? p[label] : i + 1)}</name><styleUrl>#f</styleUrl>`
      + `<ExtendedData>${data}</ExtendedData>${kmlGeom(f.geometry)}</Placemark>`)
  })
  out.push('</Document></kml>')
  return out.join('\n')
}
export function toKmz(kml: string): Uint8Array {
  return zipSync({ 'doc.kml': strToU8(kml) }, { level: 6 })        // Google Earth looks for doc.kml
}

// ------------------------------------------------------------------ Shapefile
const KIND = { Point: 'points', MultiPoint: 'multipoints', LineString: 'lines', MultiLineString: 'lines', Polygon: 'polygons', MultiPolygon: 'polygons' }
const SHP_TYPE = { points: 1, multipoints: 8, lines: 3, polygons: 5 }

// > 0 when the ring runs clockwise (sum of (x2 - x1)(y2 + y1) over its edges)
const clockwiseness = (r) => { let a = 0; for (let i = 1; i < r.length; i++) a += (r[i][0] - r[i - 1][0]) * (r[i][1] + r[i - 1][1]); return a }
// Shapefile rings: outer clockwise, holes counter-clockwise (GeoJSON is the other way round)
const orient = (r, clockwise) => ((clockwiseness(r) > 0) === clockwise ? r : [...r].reverse())

function parts(g: Geom, kind: string): number[][][] {
  const c = g.coordinates
  if (kind === 'lines') return g.type === 'LineString' ? [c] : c
  const polys = g.type === 'Polygon' ? [c] : c
  return polys.flatMap((poly) => poly.map((r, i) => orient(r, i === 0)))
}

interface DbfField { name: string; type: 'C' | 'N' | 'L'; size: number; dec: number }
function dbfFields(cols: string[], rows: any[][]): DbfField[] {
  const used = new Set<string>()
  return cols.map((col, i) => {
    const base = (col.replace(/[^A-Za-z0-9_]/g, '_').slice(0, 10) || `f${i}`)
    let name = base, n = 1
    while (used.has(name.toLowerCase())) { const s = String(n++); name = base.slice(0, 10 - s.length) + s }
    used.add(name.toLowerCase())
    const vals = rows.map((r) => r[i]).filter((v) => v != null && v !== '')
    if (vals.length && vals.every((v) => typeof v === 'boolean')) return { name, type: 'L', size: 1, dec: 0 }
    if (vals.length && vals.every((v) => typeof v === 'number' && Number.isInteger(v))) return { name, type: 'N', size: 18, dec: 0 }
    if (vals.length && vals.every((v) => typeof v === 'number' && Number.isFinite(v))) return { name, type: 'N', size: 19, dec: 8 }
    return { name, type: 'C', size: 254, dec: 0 }
  })
}
// UTF-8 bytes of s cut to n bytes without breaking a character
function bytesUpTo(s: string, n: number): Uint8Array {
  let b = enc.encode(s)
  if (b.length <= n) return b
  let end = n
  while (end > 0 && (b[end] & 0xc0) === 0x80) end--
  return b.slice(0, end)
}

function writeDbf(fields: DbfField[], rows: any[][]): Uint8Array {
  const recLen = 1 + fields.reduce((a, f) => a + f.size, 0)
  const headLen = 32 + 32 * fields.length + 1
  const buf = new Uint8Array(headLen + recLen * rows.length + 1)
  const dv = new DataView(buf.buffer)
  const now = new Date()
  buf[0] = 0x03; buf[1] = now.getFullYear() - 1900; buf[2] = now.getMonth() + 1; buf[3] = now.getDate()
  dv.setUint32(4, rows.length, true); dv.setUint16(8, headLen, true); dv.setUint16(10, recLen, true)
  buf[29] = 0x00                                     // language driver: none (the .cpg says UTF-8)
  fields.forEach((f, i) => {
    const o = 32 + i * 32
    buf.set(enc.encode(f.name).slice(0, 10), o)
    buf[o + 11] = f.type.charCodeAt(0); buf[o + 16] = f.size; buf[o + 17] = f.dec
  })
  buf[headLen - 1] = 0x0d
  let o = headLen
  for (const r of rows) {
    buf[o] = 0x20
    let p = o + 1
    fields.forEach((f, i) => {
      const v = r[i]
      buf.fill(0x20, p, p + f.size)
      if (v != null && v !== '') {
        if (f.type === 'C') buf.set(bytesUpTo(String(cell(v)), f.size), p)
        else if (f.type === 'L') buf[p] = v ? 0x54 : 0x46
        else {
          const s = f.dec ? Number(v).toFixed(f.dec) : String(Math.trunc(Number(v)))
          const t = s.length > f.size ? Number(v).toExponential(f.size - 8) : s
          buf.set(enc.encode(t.padStart(f.size).slice(-f.size)), p)
        }
      }
      p += f.size
    })
    o += recLen
  }
  buf[o] = 0x1a
  return buf
}

function writeShp(kind: string, geoms: (Geom | null)[]): { shp: Uint8Array; shx: Uint8Array } {
  const type = SHP_TYPE[kind]
  const contents: ArrayBuffer[] = []
  const all = emptyBox()
  for (const g of geoms) {
    if (!g) { const b = new ArrayBuffer(4); new DataView(b).setInt32(0, 0, true); contents.push(b); continue }
    const box = emptyBox(); walk(g.coordinates, box); walk(g.coordinates, all)
    if (kind === 'points') {
      const b = new ArrayBuffer(20), dv = new DataView(b)
      dv.setInt32(0, 1, true); dv.setFloat64(4, g.coordinates[0], true); dv.setFloat64(12, g.coordinates[1], true)
      contents.push(b); continue
    }
    if (kind === 'multipoints') {
      const pts = g.type === 'Point' ? [g.coordinates] : g.coordinates
      const b = new ArrayBuffer(40 + 16 * pts.length), dv = new DataView(b)
      dv.setInt32(0, 8, true); [0, 1, 2, 3].forEach((k) => dv.setFloat64(4 + k * 8, box[k], true))
      dv.setInt32(36, pts.length, true)
      pts.forEach((p, i) => { dv.setFloat64(40 + i * 16, p[0], true); dv.setFloat64(48 + i * 16, p[1], true) })
      contents.push(b); continue
    }
    const ps = parts(g, kind), n = ps.reduce((a, p) => a + p.length, 0)
    const b = new ArrayBuffer(44 + 4 * ps.length + 16 * n), dv = new DataView(b)
    dv.setInt32(0, type, true); [0, 1, 2, 3].forEach((k) => dv.setFloat64(4 + k * 8, box[k], true))
    dv.setInt32(36, ps.length, true); dv.setInt32(40, n, true)
    let start = 0, o = 44 + 4 * ps.length
    ps.forEach((p, i) => { dv.setInt32(44 + i * 4, start, true); start += p.length })
    for (const p of ps) for (const q of p) { dv.setFloat64(o, q[0], true); dv.setFloat64(o + 8, q[1], true); o += 16 }
    contents.push(b)
  }
  const header = (len: number) => {
    const b = new ArrayBuffer(100), dv = new DataView(b)
    dv.setInt32(0, 9994, false); dv.setInt32(24, len / 2, false); dv.setInt32(28, 1000, true); dv.setInt32(32, type, true)
    const bb = Number.isFinite(all[0]) ? all : [0, 0, 0, 0]
    ;[0, 1, 2, 3].forEach((k) => dv.setFloat64(36 + k * 8, bb[k], true))
    return new Uint8Array(b)
  }
  const shpLen = 100 + contents.reduce((a, c) => a + 8 + c.byteLength, 0)
  const shp = new Uint8Array(shpLen), shx = new Uint8Array(100 + 8 * contents.length)
  shp.set(header(shpLen)); shx.set(header(shx.length))
  const sdv = new DataView(shp.buffer), xdv = new DataView(shx.buffer)
  let o = 100
  contents.forEach((c, i) => {
    sdv.setInt32(o, i + 1, false); sdv.setInt32(o + 4, c.byteLength / 2, false)
    xdv.setInt32(100 + i * 8, o / 2, false); xdv.setInt32(104 + i * 8, c.byteLength / 2, false)
    shp.set(new Uint8Array(c), o + 8); o += 8 + c.byteLength
  })
  return { shp, shx }
}

// One set of files per geometry kind (a shapefile holds one kind). Features without geometry
// are kept, as empty shapes, with the first kind so the attribute rows are not lost.
export function toShapefile(features: Feature[], base: string): { files: Files; notes: string[] } {
  const cols = columnsOf(features)
  const groups: Record<string, Feature[]> = {}, nulls: Feature[] = []
  let skipped = 0
  for (const f of features) {
    const k = KIND[f.geometry?.type]
    if (k) (groups[k] = groups[k] || []).push(f)
    else if (!f.geometry) nulls.push(f)
    else skipped++                                   // GeometryCollection: GeoJSON only
  }
  const kinds = Object.keys(groups)
  if (!kinds.length) throw new Error('This layer has no points, lines or polygons to write as a Shapefile.')
  groups[kinds[0]].push(...nulls)
  const files: Files = {}, notes: string[] = []
  for (const k of kinds) {
    const name = kinds.length === 1 ? base : `${base}_${k}`
    const items = groups[k]
    const rows = items.map((f) => cols.map((c) => cell(f.properties?.[c])))
    const { shp, shx } = writeShp(k, items.map((f) => f.geometry))
    files[`${name}.shp`] = shp; files[`${name}.shx`] = shx
    files[`${name}.dbf`] = writeDbf(dbfFields(cols, rows), rows)
    files[`${name}.prj`] = strToU8(WGS84_PRJ); files[`${name}.cpg`] = strToU8('UTF-8')
    notes.push(`${name}.shp (${items.length} ${k})`)
  }
  if (nulls.length) notes.push(`${nulls.length} feature(s) without geometry kept as empty shapes`)
  if (skipped) notes.push(`${skipped} feature(s) with a geometry collection are left out (use GeoJSON)`)
  return { files, notes }
}

// ------------------------------------------------------------------ GeoPackage (sql.js)
const WKB = { Point: 1, LineString: 2, Polygon: 3, MultiPoint: 4, MultiLineString: 5, MultiPolygon: 6, GeometryCollection: 7 }
const MULTI = { Point: 'MultiPoint', LineString: 'MultiLineString', Polygon: 'MultiPolygon' }
const GPKG_KIND = { Point: 'points', MultiPoint: 'points', LineString: 'lines', MultiLineString: 'lines', Polygon: 'polygons', MultiPolygon: 'polygons' }

function wkb(g: Geom): number[] {
  const out: number[] = []
  const u32 = (n) => { const b = new DataView(new ArrayBuffer(4)); b.setUint32(0, n, true); out.push(...new Uint8Array(b.buffer)) }
  const f64 = (n) => { const b = new DataView(new ArrayBuffer(8)); b.setFloat64(0, n, true); out.push(...new Uint8Array(b.buffer)) }
  const pts = (ps) => { u32(ps.length); for (const p of ps) { f64(p[0]); f64(p[1]) } }
  out.push(1); u32(WKB[g.type])
  const c = g.coordinates
  if (g.type === 'Point') { f64(c[0]); f64(c[1]) }
  else if (g.type === 'LineString') pts(c)
  else if (g.type === 'Polygon') { u32(c.length); for (const r of c) pts(r) }
  else if (g.type.startsWith('Multi')) { u32(c.length); for (const p of c) out.push(...wkb({ type: g.type.slice(5), coordinates: p })) }
  return out
}
function gpkgBlob(g: Geom): Uint8Array {
  const box = emptyBox(); walk(g.coordinates, box)
  const head = new DataView(new ArrayBuffer(40))
  head.setUint8(0, 0x47); head.setUint8(1, 0x50); head.setUint8(2, 0); head.setUint8(3, 0b00000011)   // 'GP', v0, LE + envelope
  head.setInt32(4, 4326, true)
  ;[box[0], box[2], box[1], box[3]].forEach((v, i) => head.setFloat64(8 + i * 8, v, true))
  return new Uint8Array([...new Uint8Array(head.buffer), ...wkb(g)])
}
const sqlName = (s: string, used: Set<string>) => {
  let b = String(s).replace(/[^A-Za-z0-9_]/g, '_') || 'field'
  if (/^\d/.test(b)) b = `f_${b}`
  let out = b, n = 2
  while (used.has(out.toLowerCase())) out = `${b}_${n++}`
  used.add(out.toLowerCase())
  return out
}

export async function toGpkg(features: Feature[], name: string, title?: string, description = ''): Promise<Uint8Array> {
  const [{ default: initSqlJs }, { default: wasmUrl }] = await Promise.all([
    import('sql.js'), import('sql.js/dist/sql-wasm.wasm?url')])
  const SQL = await initSqlJs({ locateFile: () => wasmUrl })
  const db = new SQL.Database()
  try {
    const cols = columnsOf(features)
    const groups: Record<string, Feature[]> = {}
    for (const f of features) { const k = GPKG_KIND[f.geometry?.type]; if (k) (groups[k] = groups[k] || []).push(f) }
    if (!Object.keys(groups).length) throw new Error('This layer has no points, lines or polygons to write as a GeoPackage.')
    db.run('PRAGMA application_id = 1196444487; PRAGMA user_version = 10200;')
    db.run(`CREATE TABLE gpkg_spatial_ref_sys (srs_name TEXT NOT NULL, srs_id INTEGER PRIMARY KEY, organization TEXT NOT NULL,
              organization_coordsys_id INTEGER NOT NULL, definition TEXT NOT NULL, description TEXT);
            CREATE TABLE gpkg_contents (table_name TEXT NOT NULL PRIMARY KEY, data_type TEXT NOT NULL, identifier TEXT UNIQUE,
              description TEXT DEFAULT '', last_change DATETIME NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
              min_x DOUBLE, min_y DOUBLE, max_x DOUBLE, max_y DOUBLE, srs_id INTEGER,
              CONSTRAINT fk_gc_r_srs_id FOREIGN KEY (srs_id) REFERENCES gpkg_spatial_ref_sys(srs_id));
            CREATE TABLE gpkg_geometry_columns (table_name TEXT NOT NULL, column_name TEXT NOT NULL, geometry_type_name TEXT NOT NULL,
              srs_id INTEGER NOT NULL, z TINYINT NOT NULL, m TINYINT NOT NULL, CONSTRAINT pk_geom_cols PRIMARY KEY (table_name, column_name));`)
    const srs = db.prepare('INSERT INTO gpkg_spatial_ref_sys VALUES (?,?,?,?,?,?)')
    srs.run(['Undefined cartesian SRS', -1, 'NONE', -1, 'undefined', 'undefined cartesian coordinate reference system'])
    srs.run(['Undefined geographic SRS', 0, 'NONE', 0, 'undefined', 'undefined geographic coordinate reference system'])
    srs.run(['WGS 84 geodetic', 4326, 'EPSG', 4326, 'GEOGCS["WGS 84",DATUM["WGS_1984",SPHEROID["WGS 84",6378137,298.257223563,'
      + 'AUTHORITY["EPSG","7030"]],AUTHORITY["EPSG","6326"]],PRIMEM["Greenwich",0,AUTHORITY["EPSG","8901"]],'
      + 'UNIT["degree",0.0174532925199433,AUTHORITY["EPSG","9122"]],AUTHORITY["EPSG","4326"]]', 'longitude/latitude coordinates in decimal degrees'])
    srs.free()
    const rowsAll = features.map((f) => cols.map((c) => f.properties?.[c]))
    const types = cols.map((_, i) => {
      const v = rowsAll.map((r) => r[i]).filter((y) => y != null)
      if (v.length && v.every((y) => typeof y === 'boolean')) return 'BOOLEAN'
      if (v.length && v.every((y) => typeof y === 'number' && Number.isInteger(y))) return 'INTEGER'
      if (v.length && v.every((y) => typeof y === 'number')) return 'REAL'
      return 'TEXT'
    })
    const used = new Set(['fid', 'geom'])
    const names = cols.map((c) => sqlName(c, used))
    const base = sqlName(name, new Set())
    const kinds = Object.keys(groups)
    for (const k of kinds) {
      const table = kinds.length === 1 ? base : `${base}_${k}`
      const items = groups[k]
      const gtypes = new Set(items.map((f) => f.geometry.type))
      const single = gtypes.size === 1 ? [...gtypes][0] : null
      const gtype = (single || MULTI[[...gtypes].find((t) => MULTI[t])]).toUpperCase()
      db.run(`CREATE TABLE "${table}" (fid INTEGER PRIMARY KEY AUTOINCREMENT, geom ${gtype}${names.map((n, i) => `, "${n}" ${types[i]}`).join('')})`)
      const ins = db.prepare(`INSERT INTO "${table}" (geom${names.map((n) => `, "${n}"`).join('')}) VALUES (${['?', ...names.map(() => '?')].join(', ')})`)
      const box = emptyBox()
      db.run('BEGIN')
      for (const f of items) {
        let g = f.geometry
        if (!single && MULTI[g.type]) g = { type: MULTI[g.type], coordinates: [g.coordinates] }   // one type per layer
        walk(g.coordinates, box)
        ins.run([gpkgBlob(g), ...cols.map((c, i) => {
          const v = f.properties?.[c]
          if (v == null) return null
          if (types[i] === 'BOOLEAN') return v ? 1 : 0
          return types[i] === 'TEXT' ? String(cell(v)) : v
        })])
      }
      db.run('COMMIT')
      ins.free()
      db.run(`INSERT INTO gpkg_contents (table_name, data_type, identifier, description, min_x, min_y, max_x, max_y, srs_id)
              VALUES (?, 'features', ?, ?, ?, ?, ?, ?, 4326)`,
             [table, (title || name) + (kinds.length === 1 ? '' : ` (${k})`), description.slice(0, 2000), ...box])
      db.run('INSERT INTO gpkg_geometry_columns VALUES (?, \'geom\', ?, 4326, 0, 0)', [table, gtype])
    }
    return db.export()
  } finally {
    db.close()
  }
}
