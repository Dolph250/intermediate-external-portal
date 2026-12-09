// patch_access_source.mjs - run once from the INTERNAL portal repo root
// (D:\dbinfra\geohub-portal): shows on the Data access page whether each
// request came from internal staff (GeoHub) or from the public data portal,
// plus the visitor's phone number.
import { readFileSync, writeFileSync } from 'node:fs'
const f = 'web/src/pages/Access.jsx'
let s = readFileSync(f, 'utf8')
if (s.includes('req-source')) { console.log('Already applied.'); process.exit(0) }
const at = s.indexOf('<b>{r.name}</b>')
if (at < 0) { console.error('Could not find <b>{r.name}</b> in Access.jsx - send this message to the developer.'); process.exit(1) }
s = s.replace('<b>{r.name}</b>',
  `<b>{r.name}</b>{' '}
                      <span className={\`req-source \${r.source === 'public' ? 'pub' : 'int'}\`}
                            title={r.source === 'public' ? 'Requested from the public data portal' : 'Requested from GeoHub (internal staff)'}>
                        {r.source === 'public' ? 'Public portal' : 'Internal'}</span>
                      {r.phone && <div className="muted small">{r.phone}</div>}`)
writeFileSync(f, s)
const css = 'web/src/styles.css'
let c = readFileSync(css, 'utf8')
if (!c.includes('.req-source')) {
  c += `
/* Data access: where a request came from */
.req-source { display: inline-block; margin-left: 6px; padding: 1px 9px; border-radius: 999px; font-size: 11.5px; font-weight: 700; vertical-align: middle; }
.req-source.int { background: rgba(0, 157, 215, .12); color: var(--rsa-blue, #009DD7); }
.req-source.pub { background: rgba(247, 148, 29, .16); color: #B86200; }
`
  writeFileSync(css, c)
}
console.log('Access.jsx: requests now show "Internal" or "Public portal" (and the phone number).')
