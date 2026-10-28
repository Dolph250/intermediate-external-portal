import { useEffect, useState } from 'react'
import { datasetKind, imageSnippets, type DataKind } from '../services/imagery'
import { copyText } from '../services/format'
import { ACCESS_API } from '../services/api'

// Ready-to-paste examples for an approved token.
const build = (base, fqn, token) => ({
  Python: `import requests

TOKEN = "${token}"
url = "${base}/data/${fqn}"

r = requests.get(url, params={"token": TOKEN, "page": 1, "limit": 1000}, timeout=60)
r.raise_for_status()
payload = r.json()
print(payload["pagination"])
rows = payload["data"]`,
  'Jupyter (browser)': `from pyodide.http import pyfetch

TOKEN = "${token}"
url = "${base}/data/${fqn}?token=" + TOKEN + "&page=1&limit=1000"
payload = await (await pyfetch(url)).json()
print(payload["pagination"]); rows = payload["data"]`,
  curl: `curl "${base}/data/${fqn}?token=${token}&page=1&limit=100"
curl -OJ "${base}/data/${fqn}/download.csv?token=${token}"`,
  R: `library(httr); library(jsonlite)
res <- GET("${base}/data/${fqn}", query = list(token = "${token}", page = 1, limit = 1000))
df <- fromJSON(content(res, "text"))$data`,
  JavaScript: `const url = new URL("${base}/data/${fqn}")
url.search = new URLSearchParams({ token: "${token}", page: 1, limit: 100 })
const { data, pagination } = await (await fetch(url)).json()`,
})

export default function CodeSnippets({ fqn, token, base }: { fqn?: any; token?: any; base?: any; children?: any }) {
  const [lang, setLang] = useState('Python')
  const [copied, setCopied] = useState(false)
  // An image (raster) has no rows: its code downloads the GeoTIFF instead
  const [kind, setKind] = useState<DataKind>('table')
  useEffect(() => {
    let alive = true
    if (fqn && token) datasetKind(base || ACCESS_API, fqn, token).then((k) => alive && setKind(k))
    return () => { alive = false }
  }, [fqn, token, base])
  const all = kind === 'raster' ? imageSnippets(base || ACCESS_API, fqn, token) : build(base || ACCESS_API, fqn, token)
  const code = all[lang] ?? all.Python
  return (
    <div className="snippets">
      {kind === 'raster' && <p className="muted small">This dataset is an image: the code downloads it as GeoTIFF (with its metadata and README) and opens it.</p>}
      <div className="tabs small">
        {Object.keys(all).map((l) => (
          <button key={l} className={l === lang ? 'active' : ''} onClick={() => setLang(l)}>{l}</button>
        ))}
      </div>
      <div className="codebox">
        <pre>{code}</pre>
        <button className="btn btn-sm" onClick={() => { copyText(code); setCopied(true); setTimeout(() => setCopied(false), 1500) }}>
          {copied ? 'Copied' : 'Copy'}</button>
      </div>
    </div>
  )
}
