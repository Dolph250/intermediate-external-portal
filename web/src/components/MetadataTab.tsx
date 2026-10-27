import { useEffect, useId, useMemo, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import Icon from './Icon'
import { fmtDate } from '../services/format'

// The dataset page's Metadata tab.
//  - "View More Metadata": the table-level custom properties from the catalogue (only the ones
//    public_api.py lets through, minus what the description already says), in one pop-up.
//  - Columns: name / type / unit / description, the column's tags and glossary terms (point at one
//    for its description), and "Details" for everything about the column (custom properties too).
// Long lists and long values are folded so the tab stays light.

type Prop = { key: string; label: string; value: string; group?: string; hint?: string | null }
type Stat = { label: string; value: string }
type Term = { name: string; fqn?: string; description?: string; kind?: 'tag' | 'glossary' }
type Col = {
  name: string; type?: string; description?: string; displayName?: string | null
  constraint?: string | null; dataLength?: number | null; tags?: (string | Term)[]
  glossary?: Term[]; properties?: Prop[]; stats?: Stat[]
}

const COLS_SHOWN = 5        // columns shown before "View more"
const INLINE_PROPS = 2      // column custom properties shown in the table row (the rest: Details)
const VALUE_CHARS = 220     // a longer value is cut, with its own "Read more"
const GROUP_ICON = { Dataset: 'table', 'Use & licence': 'lock', General: 'info', Coverage: 'map', Spatial: 'pin', 'Quality & lineage': 'check', Other: 'layers' }

// Light formatting of catalogue text: **bold**, "- " bullets and line breaks (Methodology, quality notes).
function inline(line: string, key: number) {
  const parts = line.split(/\*\*(.+?)\*\*/g)
  return <span key={key}>{parts.map((p, i) => (i % 2 ? <b key={i}>{p}</b> : p.replace(/\*\*/g, '')))}</span>
}
function Rich({ text }: { text: string }) {
  if (!/\n|\*\*/.test(text)) return <>{text}</>
  const out: any[] = []
  let bullets: string[] = []
  const flush = () => { if (bullets.length) { out.push(<ul key={`u${out.length}`} className="rich-list">{bullets.map((b, i) => <li key={i}>{inline(b, i)}</li>)}</ul>); bullets = [] } }
  text.split('\n').forEach((line, i) => {
    const l = line.trim()
    if (/^[-*•]\s+/.test(l)) { bullets.push(l.replace(/^[-*•]\s+/, '')); return }
    flush()
    if (l) out.push(<p key={`p${i}`} className="rich-p">{inline(l, i)}</p>)
  })
  flush()
  return <div className="rich">{out}</div>
}

export function LongValue({ text, max = VALUE_CHARS }: { text: string; max?: number }) {
  const [open, setOpen] = useState(false)
  if (!text || text.length <= max) return <Rich text={text} />
  return (
    <>
      {open ? <Rich text={text} /> : `${text.replace(/\*\*/g, '').replace(/\s+/g, ' ').slice(0, max).replace(/\s+\S*$/, '')}…`}{' '}
      <button type="button" className="link-more" aria-expanded={open}
              onClick={(e) => { e.stopPropagation(); setOpen(!open) }}>
        {open ? 'Show less' : 'Read more'}</button>
    </>
  )
}

function Modal({ icon, title, sub, onClose, children, wide }: {
  icon: string; title: string; sub?: string; onClose: () => void; children?: any; wide?: boolean
}) {
  useEffect(() => {
    const esc = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose() }
    document.addEventListener('keydown', esc)
    const prev = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    return () => { document.removeEventListener('keydown', esc); document.body.style.overflow = prev }
  }, [onClose])
  return createPortal(
    <div className="modal-backdrop" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose() }}>
      <div className={`modal meta-modal${wide ? ' wide' : ''}`} role="dialog" aria-modal="true" aria-label={title}>
        <header className="modal-head">
          <span className="modal-icon"><Icon name={icon} size={20} /></span>
          <div style={{ minWidth: 0 }}>
            <h2>{title}</h2>
            {sub && <p className="muted">{sub}</p>}
          </div>
          <button type="button" className="modal-close" onClick={onClose} aria-label="Close"><Icon name="close" size={18} /></button>
        </header>
        {children}
      </div>
    </div>,
    document.body,
  )
}

function PropList({ props }: { props: Prop[] }) {
  return (
    <dl className="meta-props">
      {props.map((p) => (
        <div key={p.key} className={p.value.length > 80 ? 'wide' : ''}>
          <dt title={p.hint || undefined}>{p.label}{p.hint && <span className="meta-hint" aria-label={p.hint}><Icon name="info" size={12} /></span>}</dt>
          <dd><LongValue text={p.value} /></dd>
        </div>
      ))}
    </dl>
  )
}

// Facts the portal always knows about a dataset, so "View More Metadata" is never empty. A fact is left
// out when a catalogue custom property already gives it (e.g. Data provider).
const LEVEL_TAG = /^(data ?classification|rsa_access|pii|tier)\./i
function datasetFacts(d: any, props: Prop[], columns: number): Prop[] {
  const have = new Set(props.map((p) => p.label.trim().toLowerCase()))
  const keywords = (d.tags || []).filter((t: string) => !LEVEL_TAG.test(t)).map((t: string) => t.split('.').pop())
  const facts: [string, string, any][] = [
    ['_provider', 'Data provider', d.provider],
    ['_theme', 'Theme', d.theme],
    ['_type', 'Data type', d.dataType],
    ['_source', 'Source system', d.source],
    ['_class', 'Classification', d.access?.classification],
    ['_keywords', 'Keywords', [...new Set(keywords)].join(', ')],
    ['_columns', 'Public columns', String(columns)],
    ['_updated', 'Last updated', d.updatedAt ? fmtDate(d.updatedAt) : ''],
  ]
  return facts.filter(([, label, v]) => v && String(v).trim() && !have.has(label.toLowerCase()))
    .map(([key, label, v]) => ({ key, label, value: String(v), group: 'Dataset' }))
}

// ---- Tag or glossary term: a chip; pointing at it (or focusing it) shows its description -----
const asTerm = (t: string | Term, kind: 'tag' | 'glossary'): Term =>
  typeof t === 'string' ? { name: t.split('.').pop() || t, kind } : { ...t, kind: t.kind || kind }
export function GlossaryTerm({ term }: { term: Term }) {
  const ref = useRef<HTMLSpanElement>(null)
  const id = useId()
  const [at, setAt] = useState<{ x: number; y: number; above: boolean } | null>(null)
  const show = () => {
    const r = ref.current?.getBoundingClientRect()
    if (!r) return
    const above = r.bottom + 170 > window.innerHeight && r.top > 190
    setAt({ x: Math.min(Math.max(r.left + r.width / 2, 170), window.innerWidth - 170), y: above ? r.top - 8 : r.bottom + 8, above })
  }
  const hide = () => setAt(null)
  useEffect(() => {
    if (!at) return
    const off = () => setAt(null)
    window.addEventListener('scroll', off, true)
    return () => window.removeEventListener('scroll', off, true)
  }, [at])
  return (
    <>
      <span ref={ref} className={`term-chip ${term.kind === 'tag' ? 'is-tag' : 'is-glossary'}`} tabIndex={0} aria-describedby={at ? id : undefined}
            onMouseEnter={show} onMouseLeave={hide} onFocus={show} onBlur={hide}
            onClick={(e) => { e.stopPropagation(); at ? hide() : show() }}
            onKeyDown={(e) => { if (e.key === 'Escape') hide() }}>
        <Icon name={term.kind === 'tag' ? 'check' : 'info'} size={12} /> {term.name}
      </span>
      {at && createPortal(
        <div id={id} role="tooltip" className={`term-tip${at.above ? ' above' : ''}`} style={{ left: at.x, top: at.y }}>
          <small>{term.kind === 'tag' ? 'Tag' : 'Glossary term'}</small>
          <b>{term.name}</b>
          <span>{term.description || `No description recorded for this ${term.kind === 'tag' ? 'tag' : 'term'} yet.`}</span>
        </div>, document.body)}
    </>
  )
}

const TermList = ({ terms }: { terms?: Term[] }) =>
  terms?.length ? <div className="term-row">{terms.map((t) => <GlossaryTerm key={t.fqn || t.name} term={t} />)}</div> : null

// ---- Full dataset metadata, grouped, with a filter ---------------------------
function DatasetMetadataModal({ d, props, onClose }: { d: any; props: Prop[]; onClose: () => void }) {
  const groups: string[] = ['Dataset', ...(d.metadataGroups || ['General', 'Use & licence', 'Coverage', 'Spatial', 'Quality & lineage', 'Other'])]
  const [q, setQ] = useState('')
  const [group, setGroup] = useState('All')
  const present = groups.filter((g) => props.some((p) => (p.group || 'Other') === g))
  const needle = q.trim().toLowerCase()
  const shown = props.filter((p) => (group === 'All' || (p.group || 'Other') === group)
    && (!needle || `${p.label} ${p.value}`.toLowerCase().includes(needle)))

  return (
    <Modal icon="layers" title="More metadata" wide onClose={onClose}
           sub={`${d.title} · ${props.length} field${props.length === 1 ? '' : 's'}`}>
      <div className="modal-body">
        <div className="meta-toolbar">
          <div className="meta-chips" role="tablist" aria-label="Metadata group">
            {['All', ...present].map((g) => (
              <button key={g} type="button" role="tab" aria-selected={group === g}
                      className={group === g ? 'active' : ''} onClick={() => setGroup(g)}>
                {g !== 'All' && <Icon name={GROUP_ICON[g] || 'layers'} size={14} />} {g}
                <em>{g === 'All' ? props.length : props.filter((p) => (p.group || 'Other') === g).length}</em>
              </button>
            ))}
          </div>
          <label className="meta-search">
            <Icon name="search" size={16} />
            <input type="search" placeholder="Filter metadata…" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Filter metadata" />
          </label>
        </div>

        {shown.length === 0 ? <p className="muted meta-empty">Nothing matches “{q}”.</p>
          : (group === 'All' ? present : [group]).map((g) => {
            const list = shown.filter((p) => (p.group || 'Other') === g)
            return list.length ? (
              <section key={g} className="meta-group">
                <h4><Icon name={GROUP_ICON[g] || 'layers'} size={16} /> {g}</h4>
                <PropList props={list} />
              </section>
            ) : null
          })}
        {(d.glossary?.length || 0) > 0 && !q.trim() && (group === 'All' || group === 'Glossary') && (
          <section className="meta-group">
            <h4><Icon name="info" size={16} /> Glossary terms <small className="muted">point at a term for its meaning</small></h4>
            <TermList terms={d.glossary} />
          </section>
        )}
        {d.metadataSnapshot && (
          <p className="muted small meta-source">
            {d.metadataSnapshot.found
              ? `Catalogue metadata as exported on ${fmtDate(d.metadataSnapshot.at)}.`
              : `This dataset's catalogue properties are not in the latest export (${fmtDate(d.metadataSnapshot.at)}).`}
            {!d.metadataSnapshot.found && import.meta.env.DEV && ' Run "npm run metadata -- --explain <name>" to see why.'}
          </p>
        )}
      </div>
    </Modal>
  )
}

// The unit of a column: its custom property named like "unit" (unit, unitOfMeasure, measurementUnit ...).
const NO_UNIT = '--'           // the column has no unit set in its custom properties
const isUnitProp = (p: Prop) => /unit|uom/i.test(p.key) || /\bunits?\b|unit of measure/i.test(p.label)
const unitOf = (c: Col): string => {
  const v = ((c.properties || []).find(isUnitProp)?.value || '').trim()
  return !v || /^(none|n\/?a|-+|—|not applicable|no unit)$/i.test(v.replace(/\s*\(.*\)$/, '')) ? NO_UNIT : v
}

// ---- One column's full metadata, with previous / next -------------------------
function ColumnModal({ cols, index, setIndex, onClose }: {
  cols: Col[]; index: number; setIndex: (i: number) => void; onClose: () => void
}) {
  const c = cols[index]
  const facts: Prop[] = [
    { key: '_type', label: 'Data type', value: c.type || '—' },
    { key: '_unit', label: 'Unit', value: unitOf(c) },
    ...(c.displayName ? [{ key: '_dn', label: 'Display name', value: c.displayName }] : []),
    ...(c.constraint ? [{ key: '_con', label: 'Constraint', value: c.constraint }] : []),
    ...(c.dataLength ? [{ key: '_len', label: 'Maximum length', value: String(c.dataLength) }] : []),
    { key: '_pos', label: 'Position', value: `${index + 1} of ${cols.length}` },
  ]
  return (
    <Modal icon="columns" title={c.name} sub={c.type ? `Column · ${c.type}` : 'Column'} onClose={onClose}>
      <div className="modal-body col-detail">
        <section className="meta-group">
          <h4><Icon name="info" size={16} /> Description</h4>
          <p className="col-desc">{c.description || <span className="muted">No description recorded.</span>}</p>
        </section>

        <section className="meta-group">
          <h4><Icon name="table" size={16} /> Column facts</h4>
          <PropList props={facts} />
        </section>

        {(c.properties || []).some((p) => !isUnitProp(p)) && (
          <section className="meta-group">
            <h4><Icon name="layers" size={16} /> Custom properties</h4>
            <PropList props={c.properties.filter((p) => !isUnitProp(p))} />
          </section>
        )}

        {(c.glossary?.length || 0) > 0 && (
          <section className="meta-group">
            <h4><Icon name="info" size={16} /> Glossary terms <small className="muted">point at a term for its meaning</small></h4>
            <TermList terms={c.glossary.map((t) => asTerm(t, 'glossary'))} />
          </section>
        )}

        {(c.tags?.length || 0) > 0 && (
          <section className="meta-group">
            <h4><Icon name="check" size={16} /> Tags <small className="muted">point at a tag for its meaning</small></h4>
            <TermList terms={c.tags.map((t) => asTerm(t, 'tag'))} />
          </section>
        )}

        {(c.stats?.length || 0) > 0 && (
          <section className="meta-group">
            <h4><Icon name="trending" size={16} /> Statistics <small className="muted">from the latest data profile</small></h4>
            <div className="col-stats">
              {c.stats.map((s) => <div key={s.label}><b>{s.value}</b><span>{s.label}</span></div>)}
            </div>
          </section>
        )}

        <div className="col-nav">
          <button type="button" className="btn btn-outline" disabled={index === 0} onClick={() => setIndex(index - 1)}>
            <Icon name="back" size={16} /> {index > 0 ? cols[index - 1].name : 'Previous'}</button>
          <button type="button" className="btn btn-outline" disabled={index === cols.length - 1} onClick={() => setIndex(index + 1)}>
            {index < cols.length - 1 ? cols[index + 1].name : 'Next'} <Icon name="arrow" size={16} /></button>
        </div>
      </div>
    </Modal>
  )
}

// ---- The tab ------------------------------------------------------------------
export default function MetadataTab({ d }: { d: any }) {
  const props: Prop[] = d.properties || []
  const cols: Col[] = d.columnList || []
  // the dataset's own facts first, then the catalogue's custom properties
  const allProps = useMemo(() => [...datasetFacts(d, props, cols.length), ...props], [d, props, cols.length])
  const [allCols, setAllCols] = useState(false)
  const [showAll, setShowAll] = useState(false)
  const [colIndex, setColIndex] = useState<number | null>(null)
  const shownCols = allCols ? cols : cols.slice(0, COLS_SHOWN)

  // every column-level custom property that at least one column has, in first-seen order
  const colPropLabels = useMemo(() => {
    const seen = new Map<string, string>()
    cols.forEach((c) => (c.properties || []).forEach((p) => {
      if (!isUnitProp(p) && !seen.has(p.key)) seen.set(p.key, p.label)     // the unit has its own column
    }))
    return [...seen.entries()].map(([key, label]) => ({ key, label }))
  }, [cols])
  const tagsOf = (c: Col): Term[] => (c.tags || []).map((t) => asTerm(t, 'tag'))
  const termsOf = (c: Col): Term[] => (c.glossary || []).map((t) => asTerm(t, 'glossary'))
  const hasTags = cols.some((c) => tagsOf(c).length > 0)
  const hasTerms = cols.some((c) => termsOf(c).length > 0)
  const hidden = cols.length - COLS_SHOWN
  const hasDetails = (c: Col) => !!(c.properties?.length || c.tags?.length || c.glossary?.length || c.stats?.length || c.constraint)

  return (
    <div className="meta-tab">
      {/* ---- one header: the data dictionary, and "View More Metadata" for the rest ---- */}
      <section className="meta-section">
        <div className="meta-top">
          <div>
            <h3>Columns <span className="muted">({cols.length})</span></h3>
            <p className="muted small">Select a column, or its <b>Details</b> button, for its full metadata
              {colPropLabels.length > 0 ? ' and custom properties' : ''}.</p>
          </div>
          <button type="button" className="meta-link meta-open" onClick={() => setShowAll(true)}
                  aria-haspopup="dialog" title="Everything recorded about this dataset in the RSA catalogue">
            <Icon name="layers" size={16} /> View More Metadata <em>{allProps.length}</em> <Icon name="arrow" size={15} />
          </button>
        </div>
        {cols.length === 0 ? (
          <p className="empty">No columns of this dataset have been released for public use yet.</p>
        ) : (
        <div className="table-wrap">
          <table className="table meta-cols">
            <thead><tr>
              <th>#</th><th>Column</th><th>Type</th><th>Unit</th><th>Description</th>
              {hasTags && <th>Tags</th>}
              {hasTerms && <th>Glossary terms</th>}
              <th className="th-details">Details</th>
            </tr></thead>
            <tbody>{shownCols.map((c, i) => (
              <tr key={c.name} className="col-row" onClick={() => setColIndex(i)}>
                <td className="muted">{i + 1}</td>
                <td><code>{c.name}</code></td>
                <td>{c.type}</td>
                <td className={unitOf(c) === NO_UNIT ? 'muted col-unit' : 'col-unit'}>{unitOf(c)}</td>
                <td>{c.description ? <LongValue text={c.description} max={140} /> : <span className="muted">—</span>}</td>
                {hasTags && (
                  <td className="col-tags" onClick={(e) => e.stopPropagation()}>
                    {tagsOf(c).length ? <TermList terms={tagsOf(c)} /> : <span className="muted">—</span>}
                  </td>
                )}
                {hasTerms && (
                  <td className="col-glossary" onClick={(e) => e.stopPropagation()}>
                    {termsOf(c).length ? <TermList terms={termsOf(c)} /> : <span className="muted">—</span>}
                  </td>
                )}
                <td className="td-details">
                  <button type="button" className={`col-details-btn${hasDetails(c) ? ' has' : ''}`}
                          onClick={(e) => { e.stopPropagation(); setColIndex(i) }}
                          aria-label={`Details for column ${c.name}`}>
                    <Icon name="eye" size={15} /> Details</button>
                </td>
              </tr>
            ))}</tbody>
          </table>
        </div>
        )}
        {hidden > 0 && (
          <div className="cols-more">
            <button type="button" className="meta-link cols-more-btn" aria-expanded={allCols}
                    onClick={() => setAllCols(!allCols)}>
              {allCols ? 'Show fewer columns' : `Read more columns (${hidden} more)`}
              <Icon name="chevron" size={15} />
            </button>
            <span className="muted small">Showing {allCols ? cols.length : COLS_SHOWN} of {cols.length} columns</span>
          </div>
        )}
      </section>

      {showAll && <DatasetMetadataModal d={d} props={allProps} onClose={() => setShowAll(false)} />}
      {colIndex !== null && cols[colIndex] &&
        <ColumnModal cols={cols} index={colIndex} setIndex={setColIndex} onClose={() => setColIndex(null)} />}
    </div>
  )
}
