import { useEffect, useState } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import Icon from '../components/Icon'
import Loader from '../components/Loader'
import ShareButtons from '../components/ShareButtons'
import GetTheData from '../components/getdata/GetTheData'
import MapModal from '../components/MapModal'
import DescriptionBlocks from '../components/DescriptionBlocks'
import { useCatalogue } from '../context/CatalogueContext'
import { useAuth } from '../context/AuthContext'
import { themeOf } from '../data/themes'
import { countView, getDataset } from '../services/api'
import { datasetPath, fmtDateTime, fmtNumber, visitorId, copyText } from '../services/format'

const TABS = [['overview', 'Overview'], ['metadata', 'Metadata'], ['data', 'Get the data']]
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
  // ?tab=overview|metadata|data (and ?view= for the Get the data sub-tabs) so links and
  // the return from Sign in land on the right place
  const [params, setParams] = useSearchParams()
  const tab = TABS.some(([k]) => k === params.get('tab')) ? params.get('tab')
    : OLD_TABS[params.get('tab')] ? 'data' : 'overview'
  const setTab = (k: string, view?: string) => setParams(k === 'overview' ? {} : { tab: k, ...(view ? { view } : {}) }, { replace: true })
  const [showMap, setShowMap] = useState(false)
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
    setD(null); setError(null); window.scrollTo(0, 0)
    getDataset(fqn).then((x) => {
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

  if (error) return <div className="container page"><p className="alert error">{error}</p><Link to="/datasets">Back to datasets</Link></div>
  if (!d) return <div className="container page"><Loader text="Loading dataset…" /></div>
  const th = themeOf(d.theme)

  return (
    <div className="container page">
      <button className="back" onClick={() => navigate(-1)}><Icon name="back" size={18} /> Back</button>

      <article className="detail-card">
        <div className="detail-head">
          <span className="detail-thumb" role="img" aria-label={`${th.label} theme`}
            style={{ backgroundImage: `url("${th.image}"), linear-gradient(135deg, ${th.color}, #0B3C5D)`, borderColor: th.color }} />
          <div>
            <h1>{d.title}</h1>
            <div className="badges">
              <span className={`badge ${d.restricted ? 'b-red' : 'b-green'}`}>{d.restricted ? 'RESTRICTED' : 'PUBLIC'}</span>
              <span className="badge" style={{ color: th.color, borderColor: th.color }}>{th.label}</span>
              {d.source && <span className="badge b-grey"><Icon name="layers" size={13} /> {d.source}</span>}
              {d.tier && <span className="badge b-grey">{d.tier}</span>}
            </div>
          </div>
        </div>

        <DescriptionBlocks blocks={d.descriptionBlocks} fallback={d.description} />
        {d.tags.length > 0 && <div className="tag-row">{d.tags.map((t) => <span key={t} className="tag">{t.split('.').pop()}</span>)}</div>}

        <div className="detail-stats">
          <span><Icon name="columns" size={17} /> Columns: <b>{d.columns}</b></span>
          <span><Icon name="download" size={17} /> Downloads: <b>{fmtNumber(d.downloads)}</b></span>
          <span><Icon name="eye" size={17} /> Views: <b>{fmtNumber(d.views)}</b></span>
          <span><Icon name="share" size={17} /> Shares: <b>{fmtNumber(d.shares)}</b></span>
          <span><Icon name="calendar" size={17} /> Last updated: <b>{fmtDateTime(d.updatedAt)}</b></span>
        </div>
        <div className="detail-actions">
          {d.hasMap && <button className="btn btn-outline" onClick={() => setShowMap(true)}><Icon name="pin" size={16} /> View map</button>}
          <button className="btn btn-primary" onClick={openApi}>
            <Icon name="download" size={16} /> API access</button>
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
          {tab === 'metadata' && <Metadata d={d} />}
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
        <li>Report errors or gaps to <a href="mailto:info@space.gov.rw">info@space.gov.rw</a>.</li>
      </ul>
      <dl className="facts">
        <div><dt>Owner</dt><dd>{d.owners.join(', ') || '—'}</dd></div>
        <div><dt>Provider</dt><dd>{d.provider || 'Not recorded yet'}</dd></div>
        <div><dt>Source system</dt><dd>{d.source || '—'}</dd></div>
        <div><dt>Columns</dt><dd>{d.columns}</dd></div>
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

function Metadata({ d }: { d?: any; children?: any }) {
  return (
    <div className="table-wrap">
      <table className="table">
        <thead><tr><th>#</th><th>Column</th><th>Type</th><th>Description</th></tr></thead>
        <tbody>{d.columnList.map((c, i) => (
          <tr key={c.name}><td className="muted">{i + 1}</td><td><code>{c.name}</code></td><td>{c.type}</td><td>{c.description || <span className="muted">—</span>}</td></tr>
        ))}</tbody>
      </table>
    </div>
  )
}
