import { Fragment } from 'react'
// A dataset description as structured sections (summary, Units / Sharing / Data contact,
// Metadata summary, Known limitations). The server sends plain-text blocks, never HTML.
const CALLOUT = /^(known limitations|limitations|data quality)/i

// a paragraph that is only "Label: value" lines (Target, Frequency, Data Format ...)
const isFacts = (b, i) => i > 0 && b.type !== 'list' && b.lines?.length && b.lines.every((l) => l.label && l.text)
  && !(b.lines.length === 1 && CALLOUT.test(b.lines[0].label || ''))

// children (the "View more metadata" button) go just above Known limitations, or at the end
export default function DescriptionBlocks({ blocks, fallback, children }: { blocks?: any; fallback?: any; children?: any }) {
  if (!blocks?.length) return <><p className="detail-desc">{fallback || 'No description yet.'}</p>{children}</>
  // consecutive "Label: value" paragraphs become one table of facts (label column + value column)
  const grouped: any[] = []
  blocks.forEach((b, i) => {
    if (isFacts(b, i)) {
      const last = grouped[grouped.length - 1]
      if (last?.type === 'facts') last.lines.push(...b.lines)
      else grouped.push({ type: 'facts', lines: [...b.lines] })
    } else grouped.push(b)
  })
  const isCallout = (b) => b.type !== 'facts' && b.type !== 'list' && b.lines?.length === 1
    && CALLOUT.test(b.lines[0].label || '')
  const at = grouped.findIndex((b, i) => i > 0 && isCallout(b))
  return (
    <div className="desc-blocks">
      {grouped.map((b, i) => {
        const body = block(b, i)
        return at === i ? <Fragment key={i}>{children}{body}</Fragment> : body
      })}
      {at < 0 && children}
    </div>
  )

  function block(b, i) {
        if (b.type === 'facts') {
          return (
            <dl key={i} className="meta-grid">
              {b.lines.map((l, j) => <div key={j}><dt>{l.label}</dt><dd>{l.text}</dd></div>)}
            </dl>
          )
        }
        if (b.type === 'list') {
          if (b.items.filter((it) => it.label).length < Math.max(2, b.items.length / 2)) {
            return (
              <ul key={i} className="desc-bullets">
                {b.items.map((it, j) => <li key={j}>{it.label && <b>{it.label}: </b>}{it.text}</li>)}
              </ul>
            )
          }
          return (
            <dl key={i} className="desc-list">
              {b.items.map((it, j) => (
                <div key={j}>{it.label && <dt>{it.label}</dt>}<dd>{it.text}</dd></div>
              ))}
            </dl>
          )
        }
        const heading = b.lines.length === 1 && b.lines[0].label && !b.lines[0].text
        if (heading) return <h3 key={i} className="desc-heading">{b.lines[0].label}</h3>
        const callout = b.lines.length === 1 && CALLOUT.test(b.lines[0].label || '')
        return (
          <p key={i} className={i === 0 ? 'detail-desc' : callout ? 'desc-callout' : 'desc-facts'}>
            {b.lines.map((l, j) => (
              <span key={j} className="desc-line">
                {l.label && <b>{l.label}: </b>}{l.text}
              </span>
            ))}
          </p>
        )
  }
}
