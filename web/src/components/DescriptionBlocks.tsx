// A dataset description as structured sections (summary, Units / Sharing / Data contact,
// Metadata summary, Known limitations). The server sends plain-text blocks, never HTML.
const CALLOUT = /^(known limitations|limitations|data quality)/i

export default function DescriptionBlocks({ blocks, fallback }: { blocks?: any; fallback?: any; children?: any }) {
  if (!blocks?.length) return <p className="detail-desc">{fallback || 'No description yet.'}</p>
  return (
    <div className="desc-blocks">
      {blocks.map((b, i) => {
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
      })}
    </div>
  )
}
