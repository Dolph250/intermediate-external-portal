// Snapshot of the catalogue's custom properties for the public website.
//
//   npm run metadata            (or: node scripts/export-metadata.mjs)
//
// Reads OpenMetadata / Collate with YOUR token (on this PC only) and writes
// public/catalogue-metadata.json, which the website reads. The file is public, so it holds only:
//   - datasets classified Public internally (tag Data Classification.Public / RSA_Access.Public, or an
//     access-level custom property such as "Classification level" = Public), isReady not No, and
//     no Internal / Confidential / Restricted / Sensitive / Classified tag or property;
//   - their table-level custom properties, minus private fields (people, accounts, e-mails, internal
//     links, internal workflow) and "[confirm]" notes, minus what the description already says;
//   - their Public columns only, with each column's own custom properties and public tags.
//
// Settings (environment, or web/.env.metadata.local - kept out of Git):
//   OM_URL     https://<your-collate>/api/v1
//   OM_TOKEN   your Collate / OpenMetadata token
//   PUBLIC_COLUMN_RULE  strict (default: only columns classified Public) | inherit | off
//   --optional  do nothing (keep the current file) when no token is set - used before deploy
import { readFileSync, writeFileSync, existsSync, mkdirSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { execFileSync, spawnSync } from 'node:child_process'
import dns from 'node:dns'
import { fileURLToPath } from 'node:url'

const here = dirname(fileURLToPath(import.meta.url))
const WEB = join(here, '..')
const OUT = join(WEB, 'public', 'catalogue-metadata.json')
const optional = process.argv.includes('--optional')
// --quiet: the background refresh while "npm run dev" runs - one line, and only when something changed
const QUIET = process.argv.includes('--quiet')
// npm run metadata -- --explain building   -> why each matching dataset / property is or is not published
const explainAt = process.argv.indexOf('--explain')
const EXPLAIN = explainAt > -1 ? String(process.argv[explainAt + 1] || '').toLowerCase() : null

// ---- settings ---------------------------------------------------------------------------------
// The token is looked for, in order: the environment, web/.env.metadata.local (also when Notepad
// saved it as .env.metadata.local.txt or as UTF-16), web/.env.local, and the token already set in
// server/run_public_api.bat. Lines may be KEY=value, set KEY=value or $env:KEY="value".
const readText = (p) => {
  const b = readFileSync(p)
  if (b[0] === 0xff && b[1] === 0xfe) return b.toString('utf16le')            // UTF-16 (Notepad "Unicode")
  if (b[0] === 0xfe && b[1] === 0xff) return Buffer.from(b).swap16().toString('utf16le')
  return b.toString('utf8').replace(/^﻿/, '')
}
const SOURCES = ['.env.metadata.local', '.env.metadata.local.txt', '.env.local', join('..', 'server', 'run_public_api.bat')]
const checked = []
for (const f of SOURCES) {
  const p = join(WEB, f)
  if (!existsSync(p)) { checked.push(`${f} (not found)`); continue }
  let found = []
  for (const line of readText(p).split(/\r?\n/)) {
    if (/^\s*(REM|::|#)/i.test(line)) continue
    const m = line.match(/^\s*(?:set\s+|\$env:)?([A-Z_][A-Z0-9_]*)\s*=\s*(.*?)\s*$/i)
    if (!m || !/^(OM_URL|OM_TOKEN|PUBLIC_COLUMN_RULE|METADATA_VIA_PYTHON)$/.test(m[1].toUpperCase())) continue
    const key = m[1].toUpperCase(), val = m[2].replace(/^["']|["']$/g, '').trim()
    if (!val || /^<.*>$|paste|PASTE_/i.test(val)) continue                     // still the placeholder
    if (!process.env[key]) { process.env[key] = val; found.push(key) }
  }
  checked.push(`${f} (${found.length ? 'read ' + found.join(', ') : 'no token in it'})`)
}
const OM = (process.env.OM_URL || 'https://wheelsgaming-com.free-1.getcollate.cloud/api/v1').replace(/\/$/, '')
const TOKEN = process.env.OM_TOKEN || ''
const COLUMN_RULE = (process.env.PUBLIC_COLUMN_RULE || 'strict').toLowerCase()
if (!TOKEN) {
  const msg = `No OM_TOKEN found. Checked in ${WEB}:\n    ${checked.join('\n    ')}\n  Put a line OM_TOKEN=<your Collate token> in web/.env.metadata.local`
  if (optional) { if (!QUIET) console.log(`[metadata] ${msg} - keeping the current catalogue-metadata.json`); process.exit(0) }
  console.error(`[metadata] ${msg}`); process.exit(1)
}

// ---- the same rules as server/access_api.py, dataset_package.py and public_api.py ---------------
const HIDDEN_LABELS = new Set(['sensitive', 'classified', 'confidential', 'restricted', 'internal'])
const APPROVED = new Set(['public'])
const LEVEL_HEADS = new Set(['dataclassification', 'rsa_access'])
const LEVEL_PROP_RX = /classif|access.?level|sensitiv|security.?level|confidential/i
const READY = 'isReady'
const NOT_READY = new Set(['no', 'false', '0', 'n', 'not ready', 'notready', 'draft'])
const PRIVATE = new Set(['agolItemId', 'agolUrl', 'agolOwner', 'geohubCataloguedBy', 'geohubUpdatedBy', 'isReady',
  'portalStatus', 'coverImage', 'agolSharing', 'agolLayerId'])
const PRIVATE_RX = /email|phone|contact|token|password|secret|user|cataloguedby|updatedby|owner|internal|credential|apikey|api_key|comment|reviewer|steward|confirm/i
const EMAIL_RX = /[\w.+-]+@[\w-]+(\.[\w-]+)+/g
const INTERNAL_URL_RX = /https?:\/\/(localhost|127\.|10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.|gh\.space\.gov\.rw)[^\s<>]*/gi
const CONFIRM_RX = /\s*\[(confirm|to confirm|tbc|todo)[^\]]*\]/gi

// The ONLY table-level custom properties that are published (allow-list; the same list as
// server/dataset_package.py PUBLIC_TABLE_FIELDS), with their public display name and group, in display
// order. Several keys can carry the same fact (an older or ArcGIS name): the first one with a value
// wins. Url, Item ID, Layer ID, Owner, Sharing, GH Catalogued By / Updated By, Is Ready, licence,
// lineage and any new property stay internal. Add a property here only when it is safe for anyone to read.
const LABELS = [
  ['adminLevel', 'Spatial extent – Administrative level', 'Coverage'],
  // Dates: always shown ("Not available" when empty), on one line in "View more metadata"
  ['agolCreated', 'Published', 'Dates'],
  ['temporalStart', 'Temporal extent – Start', 'Dates'],
  ['temporalEnd', 'Temporal extent – End', 'Dates'],
  ['agolCredits', 'Credits', 'Use & licence'],
  ['agolKind', 'Kind', 'General'],
  ['agolExtent', 'Spatial extent – Bounding box', 'Coverage'], ['boundingBox', 'Spatial extent – Bounding box', 'Coverage'],
  ['agolGeometryType', 'Geometry type', 'Spatial'], ['geometryType', 'Geometry type', 'Spatial'],
  ['agolMetadataStandard', 'Metadata Standard', 'Quality & lineage'],
  ['agolModified', 'Modified', 'Quality & lineage'],
  ['agolRecordCount', 'Record Count', 'Spatial'],
  ['agolScale', 'Scale', 'Spatial'],
  ['agolSpatialReference', 'Coordinate reference system', 'Spatial'], ['crs', 'Coordinate reference system', 'Spatial'],
  ['agolSpatialResolution', 'Spatial Resolution', 'Spatial'], ['spatialResolution', 'Spatial Resolution', 'Spatial'],
  ['agolSummary', 'Summary', 'General'],
  ['agolTags', 'Theme', 'General'],
  ['agolTermsOfUse', 'Terms Of Use', 'Use & licence'],
  ['agolVisibleScale', 'Visible Scale', 'Spatial'],
  ['dataProvider', 'Data Provider', 'General'],
  ['dataqualityNotes', 'Data quality notes', 'Quality & lineage'], ['dataQualityNotes', 'Data quality notes', 'Quality & lineage'],
  ['qualityNotes', 'Data quality notes', 'Quality & lineage'],
  ['datasetVersion', 'Version', 'General'],
  ['methodology', 'Methodology', 'Quality & lineage'],
  ['region', 'Spatial extent – Region', 'Coverage'],
  ['productType', 'Product type', 'General'],
  ['updateFrequency', 'Frequency', 'General'],
  ['fileFormat', 'Data format', 'General'],
  ['featureType', 'Feature Type', 'General'],
]
const LABEL = Object.fromEntries(LABELS.map(([k, l, g], i) => [k, { label: l, group: g, order: i }]))
const ALLOWED = new Set(Object.keys(LABEL))
const GROUP_HINTS = [['Coverage', /extent|region|admin|bbox|bounding|coverage|temporal|period|start|end/],
  ['Spatial', /crs|coordinate|reference ?system|geometry|resolution|scale|projection|epsg|record ?count/],
  ['Quality & lineage', /method|lineage|quality|accuracy|validation|source ?imagery|standard|created|modified/],
  ['General', /provider|summary|title|version|format|frequency|licen|terms|credit|keyword|tag|type|purpose|theme/]]

const entities = (t) => t.replace(/&nbsp;/g, ' ').replace(/&amp;/g, '&').replace(/&lt;/g, '<').replace(/&gt;/g, '>')
  .replace(/&quot;/g, '"').replace(/&#39;/g, "'")
// one line of plain text (for comparisons and short values)
const plain = (html) => entities(String(html ?? '')
  .replace(/<\s*(br\s*\/?|\/p|\/div|\/li|\/h\d|\/td|\/th)\s*>/gi, ' ').replace(/<[^>]+>/g, ''))
  .replace(/\*\*(.+?)\*\*/g, '$1').replace(/\s+/g, ' ').trim()
// text that keeps its lines, **bold** and "- " bullets (Methodology, Data quality notes ...)
const textWithLines = (html) => entities(String(html ?? '')
  .replace(/<\s*li[^>]*>/gi, '\n- ').replace(/<\s*(br\s*\/?|\/p|\/div|\/li|\/h\d|\/tr)\s*>/gi, '\n')
  .replace(/<\s*(strong|b)\s*>/gi, '**').replace(/<\s*\/\s*(strong|b)\s*>/gi, '**').replace(/<[^>]+>/g, ''))
  .split(/\r?\n/).map((l) => l.replace(/[ \t]+/g, ' ').trim()).join('\n').replace(/\n{3,}/g, '\n\n').trim()

const leaf = (v) => String(v ?? '').split('.').pop().trim().toLowerCase()
const flat = (v) => Array.isArray(v) ? v.map(flat).filter(Boolean).join(', ')
  : v && typeof v === 'object' ? (v.displayName || v.name || '') : v ?? ''

const levelProps = (ext) => Object.entries(ext || {})
  .filter(([k]) => k !== READY && LEVEL_PROP_RX.test(k))
  .map(([k, v]) => [k, String(Array.isArray(v) ? (v[0] ?? '') : flat(v)).trim()]).filter(([, v]) => v)
const classTags = (e) => (e?.tags || []).filter((t) => (t.source || 'Classification') === 'Classification')
const hiding = (e) => {
  const tag = classTags(e).find((t) => HIDDEN_LABELS.has(leaf(t.tagFQN)))
  if (tag) return `tagged ${tag.tagFQN}`
  const p = levelProps(e?.extension).find(([, v]) => HIDDEN_LABELS.has(leaf(v)))
  return p ? `${p[0]} = ${p[1]}` : null
}
const publicSignals = (e) => [
  ...classTags(e).filter((t) => APPROVED.has(leaf(t.tagFQN))).map((t) => t.tagFQN),
  ...levelProps(e?.extension).filter(([, v]) => APPROVED.has(leaf(v))).map(([k, v]) => `${k} = ${v}`),
]
const ready = (ext) => {
  let v = (ext || {})[READY]
  if (Array.isArray(v)) v = v[0]
  if (v === undefined || v === null || v === '') return true
  if (typeof v === 'boolean') return v
  return !NOT_READY.has(String(v).trim().toLowerCase())
}
const isLevelTag = (t) => LEVEL_HEADS.has(String(t.tagFQN || '').split('.')[0].toLowerCase().replace(/\s/g, ''))
const columnPublic = (c, table) => {
  if (hiding(c)) return false
  if (COLUMN_RULE === 'off') return true
  if (publicSignals(c).length) return true
  const ownLevel = classTags(c).some(isLevelTag) || levelProps(c.extension).length > 0
  return COLUMN_RULE === 'inherit' && !ownLevel && publicSignals(table).length > 0 && !hiding(table)
}


// Working notes for the cataloguers are not for the public: "[confirm ...]", "(... confirm with the
// producer)", and the internal review verdict in the quality notes (score, decision, failed checks).
const INTERNAL_LINE = /^\s*(\*\*)?(results|decision|review|scorecard)\b|provisional score|critical checks? failed|returned to provider|stays internal|decision:/i
const cleanInternal = (text) => text
  .split('\n').filter((l) => !INTERNAL_LINE.test(l)).join('\n')
  .replace(/\s*\([^()]*\bconfirm\b[^()]*\)/gi, '')
  .replace(CONFIRM_RX, '')
  .replace(/\n{3,}/g, '\n\n').trim()

const scrub = (v) => String(v).replace(EMAIL_RX, '').replace(INTERNAL_URL_RX, '').replace(/[ \t]{2,}/g, ' ').replace(/^[ ,;]+|[ ,;]+$/g, '')
// table level: allow-list; column level: every property except private-looking ones
const publicProps = (ext, allowList) => {
  const out = {}
  for (const [k, raw] of Object.entries(ext || {})) {
    if (allowList ? !ALLOWED.has(k) : (PRIVATE.has(k) || PRIVATE_RX.test(k))) continue
    const v = scrub(Array.isArray(raw) ? raw.map(flat).join(', ') : flat(raw))
    if (v) out[k] = v
  }
  return out
}
const metaLabel = (k, defs, table = false) => {
  if (table && LABEL[k]) return LABEL[k].label
  const d = defs[k]
  if (d?.label && d.label !== k) return d.label
  if (LABEL[k]) return LABEL[k].label
  const s = k.replace(/^(agol|geohub)(?=[A-Z])/, '').replace(/(?<=[a-z0-9])(?=[A-Z])|_/g, ' ').trim()
  return s ? s[0].toUpperCase() + s.slice(1).toLowerCase() : k
}
const metaGroup = (k, label) => {
  if (LABEL[k]) return LABEL[k].group
  const text = `${k.replace(/(?<=[a-z])(?=[A-Z])/g, ' ')} ${label}`.toLowerCase()
  return (GROUP_HINTS.find(([, rx]) => rx.test(text)) || ['Other'])[0]
}
const metaValue = (k, v) => {
  let s = textWithLines(v)
  if (/^\s*\[(confirm|to confirm|tbc|todo)/i.test(s)) return ''
  s = cleanInternal(s).replace(/^[ ;,-]+(?!\s)|[ ;,]+$/g, '')
  if (k === 'agolRecordCount' && /^\d+$/.test(s)) s = Number(s).toLocaleString('en-US')
  if (['agolCreated', 'agolModified', 'temporalStart', 'temporalEnd'].includes(k)) {
    if (/^\d{10,}$/.test(s)) s = new Date(Number(s) / (s.length >= 13 ? 1 : 0.001)).toISOString().slice(0, 10)
    const us = s.match(/^(\d{1,2})\/(\d{1,2})\/(\d{4})$/)
    if (us) s = `${us[3]}-${us[1].padStart(2, '0')}-${us[2].padStart(2, '0')}`
    if (k !== 'agolModified') s = s.replace(/^(\d{4}-\d{2}-\d{2})[T ].*$/, '$1')
  }
  return s
}
const norm = (t) => plain(t).toLowerCase().replace(/[–—]/g, '-').replace(/[^a-z0-9]+/g, ' ').trim()
const notInDescription = (props, description) => {
  const desc = norm(description)
  if (!desc) return props
  const words = new Set(desc.split(' '))
  return props.filter((p) => {
    const v = norm(p.value)
    if (!v) return false
    if (v.length >= 3 && ` ${desc} `.includes(` ${v} `)) return false
    const vw = v.split(' ')
    return !(vw.length >= 6 && vw.filter((w) => words.has(w)).length / vw.length >= 0.85)
  })
}
const metadata = (ext, defs, allowList = false) => {
  const props = publicProps(ext, allowList)
  const seen = new Set()
  return Object.entries(props)
    .map(([k, v]) => {
      const label = metaLabel(k, defs, allowList)
      return { key: k, label, value: metaValue(k, v), group: metaGroup(k, label), hint: defs[k]?.hint || null }
    })
    .filter((p) => p.value)
    .sort((a, b) => ((LABEL[a.key]?.order ?? 1000 + (defs[a.key]?.order ?? 999)) - (LABEL[b.key]?.order ?? 1000 + (defs[b.key]?.order ?? 999)))
      || a.label.localeCompare(b.label))
    .filter((p) => !allowList || (!seen.has(p.label) && seen.add(p.label)))   // one per fact
    .concat(allowList ? ALWAYS.filter((k) => !seen.has(LABEL[k].label)).map((k) =>
      ({ key: k, label: LABEL[k].label, value: 'Not available', group: 'Dates', hint: defs[k]?.hint || null })) : [])
    .sort((a, b) => (LABEL[a.key]?.order ?? 999) - (LABEL[b.key]?.order ?? 999))
}
const ALWAYS = ['agolCreated', 'temporalStart', 'temporalEnd']
// Classification tags shown on a column, each with its description (not glossary terms, not PII / Tier
// tags and never a hiding level). The tag label's own description, else the tag itself, read once.
const tagCache = new Map()
const tagInfo = async (label) => {
  const fqn = label.tagFQN
  if (!tagCache.has(fqn)) {
    tagCache.set(fqn, (async () => {
      let desc = plain(label.description || '')
      if (!desc) {
        try { desc = plain((await om(`tags/name/${encodeURIComponent(fqn)}`, {})).description || '') } catch { /* name only */ }
      }
      return { name: fqn.split('.').pop(), fqn, kind: 'tag', description: scrub(desc.replace(CONFIRM_RX, '')).slice(0, 600) }
    })())
  }
  return tagCache.get(fqn)
}
const columnTags = async (c) => {
  const seen = new Set()
  const labels = (c.tags || []).filter((t) => (t.source || 'Classification') !== 'Glossary' && t.tagFQN
    && !/^(PII|Tier)\.|sensitive|internal|confidential|restricted|classified/i.test(t.tagFQN)
    && !seen.has(t.tagFQN) && seen.add(t.tagFQN))
  return Promise.all(labels.map(tagInfo))
}

// Glossary terms on a table or column, each with its description from the glossary
// (the tag label's own description, else the term itself, read once per term).
const termCache = new Map()
const termInfo = async (label) => {
  const fqn = label.tagFQN
  if (!termCache.has(fqn)) {
    termCache.set(fqn, (async () => {
      let desc = plain(label.description || ''), name = label.displayName || label.name || ''
      if (!desc) {
        try {
          const g = await om(`glossaryTerms/name/${encodeURIComponent(fqn)}`, {})
          desc = plain(g.description || ''); name = name || g.displayName || g.name || ''
        } catch { /* term not readable: show the name only */ }
      }
      return { name: name || fqn.split('.').pop(), fqn, kind: 'glossary', description: scrub(desc.replace(CONFIRM_RX, '')).slice(0, 600) }
    })())
  }
  return termCache.get(fqn)
}
const glossaryOf = async (entity) => Promise.all((entity?.tags || [])
  .filter((t) => t.source === 'Glossary' && t.tagFQN).map(termInfo))

// ---- OpenMetadata -----------------------------------------------------------------------------
// Node's own fetch first. Some Windows PCs block it (antivirus / company network inspecting HTTPS,
// a proxy, IPv6 time-outs) while Python reaches the same server; so on a network error the script
// retries once with the Windows certificate store, then reads through Python (requests).
dns.setDefaultResultOrder?.('ipv4first')
let viaPython = process.env.METADATA_VIA_PYTHON === '1'
const CERT_CODES = /CERT|SELF_SIGNED|UNABLE_TO_(GET|VERIFY)|ERR_TLS/i
const why = (e) => { const c = e?.cause || {}; return [c.code, c.message].filter(Boolean).join(' - ') || e?.message || String(e) }

const PY = `
import json, sys, requests
r = requests.get(sys.argv[1], headers={"Authorization": "Bearer " + sys.argv[2], "Accept": "application/json"}, timeout=60)
sys.stdout.write(json.dumps({"status": r.status_code, "body": r.text}))
`
const pythonGet = (url) => {
  for (const exe of process.platform === 'win32' ? ['python', 'py', 'python3'] : ['python3', 'python']) {
    try {
      const out = execFileSync(exe, ['-c', PY, url, TOKEN], { encoding: 'utf8', maxBuffer: 512 * 1024 * 1024, stdio: ['ignore', 'pipe', 'pipe'] })
      return JSON.parse(out)
    } catch (e) {
      if (e.code === 'ENOENT') continue                               // that python is not installed
      throw new Error(`Python could not read OpenMetadata either: ${(e.stderr || e.message || '').toString().trim().split('\n').pop()}`)
    }
  }
  throw new Error('Python is not installed (needed because Node could not connect)')
}

const om = async (path, params = {}) => {
  const url = `${OM}/${path.replace(/^\//, '')}?${new URLSearchParams(params)}`
  let status, body
  if (!viaPython) {
    try {
      const r = await fetch(url, { headers: { Authorization: `Bearer ${TOKEN}`, Accept: 'application/json' } })
      status = r.status; body = await r.text()
    } catch (e) {
      const reason = why(e)
      if (viaPython) return om(path, params)                     // another request already switched
      viaPython = true
      if (!QUIET) console.log(`[metadata] Node could not connect (${reason})`)
      if (CERT_CODES.test(reason) && !process.env.METADATA_RETRIED) {
        console.log('[metadata] retrying with the Windows certificate store ...')
        const r = spawnSync(process.execPath, ['--use-system-ca', ...process.argv.slice(1)],
          { stdio: 'inherit', env: { ...process.env, METADATA_RETRIED: '1' } })
        if (r.status === 0) process.exit(0)
      }
      if (!QUIET) console.log('[metadata] reading through Python instead ...')
    }
  }
  if (viaPython) ({ status, body } = pythonGet(url))
  if (status === 401 || status === 403) throw new Error('OpenMetadata refused the token (OM_TOKEN): check web/.env.metadata.local')
  if (status < 200 || status >= 300) throw new Error(`${status} for ${path}`)
  return JSON.parse(body)
}
const definitions = async (entity) => {
  try {
    const props = (await om(`metadata/types/name/${entity}`, { fields: 'customProperties' })).customProperties || []
    return Object.fromEntries(props.map((p, i) => [p.name, { label: (p.displayName || '').trim(), hint: plain(p.description) || null, order: i }]))
  } catch { return {} }
}

const main = async () => {
  if (!QUIET) console.log(`[metadata] reading ${OM} ... (token from: ${checked.find((c) => c.includes('OM_TOKEN')) || 'environment'})`)
  const [tableDefs, columnDefs] = await Promise.all([definitions('table'), definitions('tableColumn')])
  const datasets = {}
  const skipped = []                                  // [fqn, why] of the datasets left out
  let seen = 0, after = null
  do {
    const page = await om('tables', { limit: 200, fields: 'columns,tags,extension', ...(after ? { after } : {}) })
    for (const t of page.data || []) {
      seen++
      const why = hiding(t) || (!ready(t.extension) ? 'isReady is No / False'
        : publicSignals(t).length === 0 ? 'not marked Public (no Data Classification.Public tag or Classification level = Public)' : null)
      const explaining = EXPLAIN !== null && `${t.fullyQualifiedName} ${t.displayName || ''}`.toLowerCase().includes(EXPLAIN)
      // the list call can leave out (or lag behind on) column-level custom properties such as Unit:
      // every published dataset is read in full, so a change on a column shows at the next refresh
      if ((!why || explaining) && (t.columns || []).length) {
        try {
          const full = await om(`tables/name/${encodeURIComponent(t.fullyQualifiedName)}`, { fields: 'columns,tags,extension' })
          if (Array.isArray(full.columns)) t.columns = full.columns
        } catch { /* keep the list version */ }
      }
      if (explaining) explain(t, why, tableDefs)
      if (why) { skipped.push([t.fullyQualifiedName, why, publicSignals(t).length > 0 || classTags(t).some(isLevelTag)]); continue }
      const level = classTags(t).filter(isLevelTag).map((x) => x.tagFQN.split('.').pop())[0]
        || levelProps(t.extension).map(([, v]) => v.split('.').pop())[0] || 'Public'
      const columns = {}
      for (const c of t.columns || []) {
        if (!columnPublic(c, t)) continue
        columns[c.name] = { tags: await columnTags(c), glossary: await glossaryOf(c), properties: metadata(c.extension, columnDefs) }
      }
      datasets[t.fullyQualifiedName] = {
        title: t.displayName || t.name,
        classification: level,
        glossary: await glossaryOf(t),
        properties: metadata(t.extension, tableDefs, true),        // View More Metadata: the public fields only
        columns,                                    // only the Public columns
      }
    }
    after = page.paging?.after
  } while (after)

  // written only when the public metadata changed, so the website reloads it only then
  let before = null
  try { before = JSON.parse(readFileSync(OUT, 'utf8')).datasets } catch { /* first export */ }
  const changed = JSON.stringify(before) !== JSON.stringify(datasets)
  if (changed) {
    mkdirSync(dirname(OUT), { recursive: true })
    writeFileSync(OUT, JSON.stringify({
      generatedAt: new Date().toISOString(), columnRule: COLUMN_RULE,
      note: 'Public metadata snapshot of the RSA GeoHub catalogue (Public datasets and columns only).',
      datasets,
    }, null, 1))
  }
  const n = Object.keys(datasets).length
  if (QUIET) {
    if (changed) {
      const what = Object.keys(datasets).filter((k) => JSON.stringify(before?.[k]) !== JSON.stringify(datasets[k]))
      const gone = Object.keys(before || {}).filter((k) => !datasets[k])
      console.log(`[metadata] ${new Date().toLocaleTimeString()} catalogue changed - updated: ${what.map((k) => k.split('.').pop()).join(', ') || '-'}`
        + (gone.length ? ` | no longer public: ${gone.map((k) => k.split('.').pop()).join(', ')}` : ''))
    }
    return
  }
  if (!changed) console.log('[metadata] no change since the last export')
  console.log(`[metadata] ${seen} tables read, ${n} Public dataset(s) written to public/catalogue-metadata.json`)
  for (const [fqn, d] of Object.entries(datasets))
    console.log(`  PUBLISHED ${fqn}: ${d.properties.length} properties, ${Object.keys(d.columns).length} public column(s)`)
  // datasets that carry a classification but were left out: the ones a steward most likely expects to see
  const near = skipped.filter(([, , classified]) => classified)
  if (near.length) {
    console.log(`[metadata] ${near.length} classified dataset(s) left out:`)
    for (const [fqn, why] of near) console.log(`  SKIPPED   ${fqn}\n            why: ${why}`)
  }
  console.log(`[metadata] ${skipped.length - near.length} other dataset(s) left out because they are not marked Public.`)
  if (EXPLAIN === null) console.log('[metadata] Details for one dataset:  npm run metadata -- --explain <part of its name>')
}

// --explain: every custom property of one dataset and what happens to it
function explain(t, why, defs) {
  const ext = t.extension || {}
  const published = new Map(metadata(ext, defs, true).map((p) => [p.key, p]))
  const all = new Map(metadata(ext, defs, true).map((p) => [p.key, p]))
  console.log(`\n=== ${t.displayName || t.name}\n    ${t.fullyQualifiedName}`)
  console.log(`    Public portal: ${why ? 'LEFT OUT - ' + why : 'PUBLISHED'}`)
  console.log(`    Marked Public by: ${publicSignals(t).join(', ') || 'nothing'}`)
  console.log(`    Tags: ${(t.tags || []).map((g) => g.tagFQN).join(', ') || 'none'}`)
  console.log(`    Custom properties (${Object.keys(ext).length}):`)
  for (const [k, v] of Object.entries(ext)) {
    const val = String(flat(v)).replace(/\s+/g, ' ').slice(0, 70)
    const state = published.has(k) ? 'SHOWN  ' : !ALLOWED.has(k) ? 'internal' : all.has(k) ? 'in description' : 'empty / placeholder'
    console.log(`      ${state.padEnd(19)} ${k} = ${val}`)
  }
  const cols = t.columns || []
  const pub = cols.filter((c) => columnPublic(c, t))
  console.log(`    Columns: ${cols.length}, public: ${pub.length} (PUBLIC_COLUMN_RULE=${COLUMN_RULE})`)
  for (const c of cols) {
    const unit = (metadata(c.extension, {}).find((p) => /unit|uom/i.test(p.key)) || {}).value
    console.log(`      ${columnPublic(c, t) ? 'SHOWN ' : 'hidden'} ${c.name}${unit ? '  (unit: ' + unit + ')' : ''}`
      + `   tags: ${(c.tags || []).map((g) => g.tagFQN).join(', ') || 'none'}`
      + `   properties: ${Object.keys(c.extension || {}).join(', ') || 'none'}`)
  }
}
main().catch((e) => {
  console.error(`[metadata] ${e.message}${e.cause ? ' (' + why(e) + ')' : ''}`)
  process.exit(optional ? 0 : 1)
})
