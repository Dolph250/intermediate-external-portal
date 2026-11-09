// Which datasets this website shows, and the extra metadata it shows for them.
//
// Source 1 - an up-to-date public_api.py sends only datasets classified Public, marks each row
//            "published": true, and sends the custom properties itself. Nothing else is needed.
// Source 2 - public/catalogue-metadata.json, written by `npm run metadata` (scripts/export-metadata.mjs)
//            from the internal OpenMetadata catalogue: the Public datasets, their table- and
//            column-level custom properties and their Public columns. Used while the live server
//            still runs an older public_api.py that sends no custom properties.
// Source 3 - no snapshot: a dataset is shown when it carries a Public classification tag
//            ("Data Classification.Public", "RSA_Access.Public"); the tags come with every row.
export type SnapProp = { key: string; label: string; value: string; group?: string; hint?: string | null }
export type SnapTerm = { name: string; fqn?: string; description?: string }
export type SnapDataset = { title?: string; classification?: string; properties: SnapProp[]; glossary?: SnapTerm[];
  columns: Record<string, { tags?: string[]; glossary?: SnapTerm[]; properties?: SnapProp[] }> }
export type Snapshot = { generatedAt?: string; datasets: Record<string, SnapDataset> }

let pending: Promise<Snapshot | null> | null = null
let loadedAt = 0
/** the snapshot, read at most every 20 s (null when the site has none) */
export const loadSnapshot = (): Promise<Snapshot | null> => {
  if (!pending || Date.now() - loadedAt > 20000) {
    loadedAt = Date.now()
    pending = fetch(`${import.meta.env.BASE_URL}catalogue-metadata.json`, { cache: 'no-cache' })
      .then((r) => (r.ok ? r.json() : null))
      .then((j) => (j && typeof j.datasets === 'object' ? (j as Snapshot) : null))
      .catch(() => null)
  }
  return pending
}

const LEVEL_HEADS = ['dataclassification', 'rsaaccess', 'classification', 'accesslevel']
const isPublicTag = (tag: string): boolean => {
  const parts = String(tag || '').split('.')
  if (parts.length < 2) return false
  const head = parts[0].toLowerCase().replace(/[\s_-]/g, '')
  return parts[parts.length - 1].trim().toLowerCase() === 'public'
    && (LEVEL_HEADS.includes(head) || head.includes('classif'))
}
const hasPublicTag = (d: any) => Array.isArray(d?.tags) && d.tags.some(isPublicTag)

const updatedMs = (d: any) => {
  const t = typeof d?.updatedAt === 'number' ? d.updatedAt : Date.parse(d?.updatedAt || '')
  return Number.isFinite(t) ? t : 0
}

/** true when the website may show this dataset */
export const isPublicDataset = (d: any, snap?: Snapshot | null): boolean => {
  if (!d) return false
  if (d.published === true || d.granted === true) return true   // the server decided (or: approved for this visitor)
  if (snap) {
    if (snap.datasets[d.fqn]) return true
    // changed in the catalogue after the snapshot was taken: judge by its tags until the next export
    const taken = Date.parse(snap.generatedAt || '') || 0
    return updatedMs(d) > taken && hasPublicTag(d)
  }
  return hasPublicTag(d)
}

/** adds the snapshot's metadata to a dataset from an older server (properties, Public columns only) */
export const withSnapshot = (d: any, snap?: Snapshot | null): any => {
  const s = snap?.datasets?.[d?.fqn]
  if (!d || d.properties !== undefined) return d                 // newer server: it sent everything
  if (!s) return snap ? { ...d, metadataSnapshot: { at: snap.generatedAt, found: false } } : d
  const cols = (d.columnList || [])
    .filter((c: any) => s.columns[c.name])
    .map((c: any) => ({ ...c, tags: s.columns[c.name].tags || [], glossary: s.columns[c.name].glossary || [],
      properties: s.columns[c.name].properties || [] }))
  return {
    ...d,
    properties: s.properties || [],
    glossary: s.glossary || [],
    metadataGroups: ['General', 'Use & licence', 'Coverage', 'Spatial', 'Quality & lineage', 'Other'],
    access: { classification: s.classification, source: 'GeoHub internal catalogue (snapshot)' },
    columnList: cols,
    columns: cols.length,
    metadataSnapshot: { at: snap?.generatedAt, found: true },
  }
}

/** the headline figures recomputed for the datasets actually shown */
export const statsFor = (shown: any[], stats: any) => stats && {
  ...stats,
  datasets: shown.length,
  themes: new Set(shown.map((d) => d.theme)).size,
  downloads: shown.reduce((n, d) => n + (d.downloads || 0), 0),
  views: shown.reduce((n, d) => n + (d.views || 0), 0),
}
