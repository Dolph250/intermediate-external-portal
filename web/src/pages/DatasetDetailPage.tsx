import { useEffect, useRef, useState } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import Icon from '../components/Icon'
import ShareButtons from '../components/ShareButtons'
import GetTheData from '../components/getdata/GetTheData'
import MapModal from '../components/MapModalLazy'
import DescriptionBlocks from '../components/DescriptionBlocks'
import MetadataTab, { MoreMetadataButton } from '../components/MetadataTab'
import { useCatalogue } from '../context/CatalogueContext'
import { useAuth } from '../context/AuthContext'
import { themeOf } from '../utils/themes'
import { countView, getDataset } from '../services/api'
import { datasetPath, fmtDateTime, fmtNumber, visitorId, copyText } from '../services/format'
import { SkelDetail } from '../components/Skeleton'
import { isPublicDataset, loadSnapshot, withSnapshot } from '../services/publicRule'
import Button from '../components/ui/Button'

const TABS = [['overview', 'Overview'], ['metadata', 'Column metadata'], ['data', 'Get the data']]
// older links (?tab=preview / ?tab=access, e.g. the card menu's "API access") land in Get the data
const OLD_TABS = { preview: 'preview', access: 'download' }

// One view per page visit (development mode mounts pages twice; ignore a repeat within 3 s).
const lastView = new Map()

export default function DatasetDetailPage() {
  const { fqn: raw } = useParams()
  const fqn = decodeURIComponent(raw)
  const navigate = useNavigate()
  const { update, remove } = useCatalogue()
  const [d, setD] = useState(null)
  const [error, setError] = useState(null)
  // the browser tab shows the dataset's display name (put back when leaving the page)
  useEffect(() => {
    if (!d?.title) return
    const before = document.title
    document.title = `${d.title} · Geospatial Data Portal`
    return () => { document.title = before }
  }, [d?.title])
  // ?tab=overview|metadata|data (and ?view= for the Get the data sub-tabs) so links and
  // the return from Sign in land on the right place
  const [params, setParams] = useSearchParams()
  const tab = TABS.some(([k]) => k === params.get('tab')) ? params.get('tab')
    : OLD_TABS[params.get('tab')] ? 'data' : 'overview'
  const openDownload = () => {
    setTab('data', 'download')
    setTimeout(() => document.querySelector('.detail-tabs')?.scrollIntoView({ behavior: 'smooth' }), 150)
  }
  const setTab = (k: string, view?: string) => setParams(k === 'overview' ? {} : { tab: k, ...(view ? { view } : {}) }, { replace: true })
  const [showMap, setShowMap] = useState(false)
  // the dataset as the server sent it, and the catalogue export it was combined with
  const base = useRef<{ fqn: string; raw: any; at?: string } | null>(null)

  const { user, ready } = useAuth()

  // Links in the access emails carry ?signin=1: sign in first (then come straight back
  // here, on the same tab), or, when already signed in, just open the page.
  useEffect(() => {
    if (params.get('signin') !== '1' || !ready) return
    const rest = new URLSearchParams(params); rest.delete('signin')
    if (!user) {
      const back = `${datasetPath(fqn)}${rest.toString() ? `?${rest}` : ''}`
      navigate(`/signin?next=${encodeURIComponent(back)}`, { replace: true })
    } else setParams(rest, { replace: true })
  }, [params, ready, user]) // eslint-disable-line react-hooks/exhaustive-deps

  // Arriving on "Get the data" (from an email or after signing in): show it, not the page top.
  useEffect(() => {
    if (d && params.get('tab') === 'data' && params.get('signin') !== '1') {
      setTimeout(() => document.querySelector('.detail-tabs')?.scrollIntoView({ behavior: 'smooth' }), 200)
    }
  }, [d?.fqn]) // eslint-disable-line react-hooks/exhaustive-deps

  // API access: the Download sub-tab, scrolled to the code (Python, curl, R, JavaScript)
  const openApi = () => {
    setParams({ tab: 'data', view: 'download', focus: 'code' }, { replace: true })
    setTimeout(() => (document.getElementById('api-code') || document.querySelector('.detail-tabs'))?.scrollIntoView({ behavior: 'smooth' }), 150)
  }

  useEffect(() => {                       // translate an old ?tab= link once
    const old = OLD_TABS[params.get('tab')]
    if (old) setTab('data', old)
  }, [params])

  useEffect(() => {
    setD(null); setError(null)
    Promise.all([getDataset(fqn), loadSnapshot()]).then(([raw, snap]) => {
      // an old link with the catalogue identifier: show the public name in the address bar instead
      if (raw?.fqn && raw.fqn !== fqn) {
        navigate(`${datasetPath(raw.fqn)}${window.location.search}`, { replace: true }); return
      }
      if (!isPublicDataset(raw, snap)) {        // not classified Public internally: not on this portal
        setError('That dataset is not published on this portal.'); remove(fqn); return
      }
      const x = withSnapshot(raw, snap)         // table / column custom properties from the catalogue
      base.current = { fqn, raw, at: snap?.generatedAt }
      setD(x)
      if (Date.now() - (lastView.get(fqn) || 0) < 3000) return
      lastView.set(fqn, Date.now())
      countView(fqn, visitorId()).then((r) => { setD((cur) => cur && { ...cur, views: r.views }); update(fqn, { views: r.views }) }).catch(() => {})
    }).catch((e) => {
      setError(e.message)
      // no longer published (tagged Sensitive or isReady = No): drop it from the home page and search too
      if (/not published/i.test(e.message)) remove(decodeURIComponent(fqn))
    })
  }, [fqn])

  // Live update: when the catalogue export changes (a column's Unit, a custom property, a tag ...),
  // the open page takes it over within about 30 s - no reload. Counts shown on the page are kept.
  useEffect(() => {
    const timer = setInterval(() => {
      const b = base.current
      if (!b || b.fqn !== fqn || document.visibilityState !== 'visible') return
      loadSnapshot().then((snap) => {
        if (!snap || snap.generatedAt === b.at || base.current !== b) return
        b.at = snap.generatedAt
        if (!isPublicDataset(b.raw, snap)) { setError('That dataset is not published on this portal.'); remove(fqn); return }
        const x = withSnapshot(b.raw, snap)
        setD((cur) => cur && { ...x, views: cur.views, shares: cur.shares, downloads: cur.downloads })
      }).catch(() => {})
    }, 30000)
    return () => clearInterval(timer)
  }, [fqn])

  if (error) return <div className="container page"><p className="alert error">{error}</p><Link to="/datasets">Back to datasets</Link></div>
  if (!d) return <SkelDetail />
  const th = themeOf(d.theme)
  const sharing: string = d.access?.classification || (d.restricted ? 'Restricted' : 'Public')
  const otherTags = (d.tags || []).filter((t: string) => t.split('.').pop().toLowerCase() !== sharing.toLowerCase()
                                                     && !/^(DataClassification|Classification|DataSharing)\./i.test(t))

  return (
    <div className="container page">
      <button className="back" onClick={() => navigate(-1)}><Icon name="back" size={18} /> Back</button>

      <article className="detail-card">
        <div className="detail-head">
          <span className="detail-thumb" role="img" aria-label={`${th.label} sector`}
            style={{ backgroundImage: `url("${th.image}"), linear-gradient(135deg, ${th.color}, #0B3C5D)`, borderColor: th.color }} />
          <div>
            <h1>{d.title}</h1>
            <div className="badges">
              <span className={`badge ${d.restricted ? 'b-red' : 'b-green'}`}>{d.restricted ? 'RESTRICTED' : 'PUBLIC'}</span>
              <span className="badge" style={{ color: th.color, borderColor: th.color }}>{th.label}</span>
              {d.tier && <span className="badge b-grey">{d.tier}</span>}
            </div>
          </div>
        </div>

        <DescriptionBlocks blocks={d.descriptionBlocks} fallback={d.description}>
          <div className="more-meta-row">
            <MoreMetadataButton d={d} />
            {/* quick way to the files: opens Get data > Download (the tab itself stays below) */}
            <button type="button" className="more-meta-btn download-btn" onClick={openDownload}>
              <Icon name="download" size={16} /> Download</button>
          </div>
        </DescriptionBlocks>
        {/* Sharing comes from the dataset's classification and Contact from its owner in the catalogue:
            a new owner or classification shows here at once, without editing the description */}
        <div className="dataset-facts">
          <span className="term-chip fact-chip"><Icon name="share" size={14} /> Sharing: <b>{sharing}</b></span>
          {d.contact?.name && (
            <span className="term-chip fact-chip"><Icon name="user" size={14} /> Contact: <b>{d.contact.name}</b>
              {d.contact.email && <> · <a href={`mailto:${d.contact.email}`}>{d.contact.email}</a></>}</span>
          )}
        </div>
        {/* the classification is already shown as Sharing above */}
        {otherTags.length > 0 && <div className="tag-row">{otherTags.map((t) => <span key={t} className="tag">{t.split('.').pop()}</span>)}</div>}

        <div className="detail-stats">
          <span><Icon name="columns" size={17} /> Columns: <b>{d.columns}</b></span>
          <span><Icon name="download" size={17} /> Downloads: <b>{fmtNumber(d.downloads)}</b></span>
          <span><Icon name="eye" size={17} /> Views: <b>{fmtNumber(d.views)}</b></span>
          <span><Icon name="share" size={17} /> Shares: <b>{fmtNumber(d.shares)}</b></span>
          <span><Icon name="calendar" size={17} /> Last updated: <b>{fmtDateTime(d.updatedAt)}</b></span>
        </div>
        <div className="detail-actions">
          {d.hasMap && <Button variant="outline" onClick={() => setShowMap(true)}><Icon name="pin" size={16} /> View map</Button>}
          <Button variant="primary" onClick={openApi}>
            <Icon name="download" size={16} /> API access</Button>
        </div>
        <ShareButtons fqn={d.fqn} title={d.title} onShared={(shares) => { setD((cur) => ({ ...cur, shares })); update(fqn, { shares }) }} />
      </article>

      <div className="detail-tabs">
        <div className="tabs">
          {TABS.map(([k, label]) => (
            <button key={k} className={tab === k ? 'active' : ''} onClick={() => setTab(k)}>{label}</button>
          ))}
        </div>
        <div className="tab-panel">
          {tab === 'overview' && <Overview d={d} />}
          {tab === 'metadata' && <MetadataTab d={d} />}
          {tab === 'data' && <GetTheData d={d} />}
        </div>
      </div>
      {showMap && <MapModal dataset={d} onClose={() => setShowMap(false)} />}
    </div>
  )
}

function Overview({ d }: { d?: any; children?: any }) {
  return (
    <div className="guidelines">
      <h3><Icon name="check" size={20} /> Usage guidelines</h3>
      <p className="muted">Please follow these guidelines when accessing and using this dataset:</p>
      <ul>
        <li>Cite the source; ready-made citations are at the bottom of this tab.</li>
        <li>Do not redistribute the data without permission.</li>
        <li>Respect the stated purpose of your access request.</li>
        <li>Report errors or gaps to <a href="mailto:geospatialsupport@space.gov.rw">geospatialsupport@space.gov.rw</a>.</li>
      </ul>
      <dl className="facts">
        <div><dt>Owner</dt><dd>{d.owners.join(', ') || '—'}</dd></div>
        <div><dt>Provider</dt><dd>{d.provider || 'Not recorded yet'}</dd></div>
        <div><dt>Columns</dt><dd>{d.columns}</dd></div>
        {d.access?.classification && (
          <div><dt>Classification</dt><dd title={`From the ${d.access.source}`}>{d.access.classification}</dd></div>
        )}
        <div><dt>Access</dt><dd>{d.restricted ? 'Named approval required' : 'Free, after a short request'}</dd></div>
      </dl>
      <Citation d={d} />
    </div>
  )
}

// ---- Citation -------------------------------------------------------------
// Institution, year, dataset title, portal name, date accessed (today) and the
// dataset link, in four common styles. Parts marked `i` are shown in italics.
const CITE_INSTITUTION = 'Rwanda Space Agency'
const CITE_PORTAL = 'Geospatial Data Portal'
const MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December']
const IEEE_MONTHS = ['Jan.', 'Feb.', 'Mar.', 'Apr.', 'May', 'Jun.', 'Jul.', 'Aug.', 'Sep.', 'Oct.', 'Nov.', 'Dec.']
const MLA_MONTHS = ['Jan.', 'Feb.', 'Mar.', 'Apr.', 'May', 'June', 'July', 'Aug.', 'Sept.', 'Oct.', 'Nov.', 'Dec.']

const CITE_STYLES = {
  APA: ({ title, year, url, now, type }) => [
    `${CITE_INSTITUTION}. (${year}). `, { i: title }, ` [${type.apa}]. ${CITE_PORTAL}. `,
    `Retrieved ${MONTHS[now.getMonth()]} ${now.getDate()}, ${now.getFullYear()}, from ${url}`,
  ],
  IEEE: ({ title, year, url, now }) => [
    `${CITE_INSTITUTION}, “${title},” `, { i: CITE_PORTAL }, `, ${year}. [Online]. Available: ${url}. `,
    `[Accessed: ${IEEE_MONTHS[now.getMonth()]} ${now.getDate()}, ${now.getFullYear()}].`,
  ],
  MLA: ({ title, year, url, now }) => [
    `${CITE_INSTITUTION}. `, { i: title }, `. ${CITE_PORTAL}, ${year}, ${url}. `,
    `Accessed ${now.getDate()} ${MLA_MONTHS[now.getMonth()]} ${now.getFullYear()}.`,
  ],
  CHICAGO: ({ title, year, url, now, type }) => [
    `${CITE_INSTITUTION}. ${year}. `, { i: title }, `. ${CITE_PORTAL}. ${type.text}. `,
    `Accessed ${MONTHS[now.getMonth()]} ${now.getDate()}, ${now.getFullYear()}. ${url}.`,
  ],
}

// Citation label for each value of the DataType tag. Untagged datasets get the plain label.
const CITE_TYPES = {
  Point:   { apa: 'Geospatial data set; point features',   text: 'Point vector data' },
  Line:    { apa: 'Geospatial data set; line features',    text: 'Line vector data' },
  Polygon: { apa: 'Geospatial data set; polygon features', text: 'Polygon vector data' },
  Raster:  { apa: 'Raster data set',                       text: 'Raster data' },
  Table:   { apa: 'Data set',                              text: 'Dataset' },
}
const citeType = (dataType) => CITE_TYPES[dataType] || CITE_TYPES.Table

function Citation({ d }: { d?: any; children?: any }) {
  const [style, setStyle] = useState('APA')
  const [copied, setCopied] = useState(false)
  const base = import.meta.env.BASE_URL.replace(/\/$/, '')
  const info = {
    title: d.title,
    year: (d.updatedAt ? new Date(d.updatedAt) : new Date()).getFullYear(),
    url: `${window.location.origin}${base}${datasetPath(d.fqn)}`,
    now: new Date(),
    type: citeType(d.dataType),
  }
  const parts = CITE_STYLES[style](info)
  const plain = parts.map((p) => (typeof p === 'string' ? p : p.i)).join('')
  const copy = () => { copyText(plain); setCopied(true); setTimeout(() => setCopied(false), 1800) }

  return (
    <section className="cite">
      <div className="cite-head">
        <span className="cite-icon">“”</span>
        <div><h3>Citation</h3><p className="muted">This dataset can be reused and cited in research publications.</p></div>
      </div>
      <div className="cite-box">
        <div className="cite-bar">
          <div className="cite-tabs" role="tablist">
            {Object.keys(CITE_STYLES).map((k) => (
              <button key={k} type="button" role="tab" aria-selected={style === k} className={style === k ? 'active' : ''} onClick={() => setStyle(k)}>{k}</button>
            ))}
          </div>
          <button type="button" className="cite-copy" onClick={copy}><Icon name={copied ? 'check' : 'copy'} size={15} /> {copied ? 'Copied' : 'Copy'}</button>
        </div>
        <p className="cite-text">{parts.map((p, i) => (typeof p === 'string' ? p : <em key={i}>{p.i}</em>))}</p>
      </div>
    </section>
  )
}
