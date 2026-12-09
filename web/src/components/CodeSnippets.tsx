import { useEffect, useState } from 'react'
import { datasetKind, imageSnippets } from '../services/imagery'
import { copyText } from '../services/format'
import { ACCESS_API } from '../services/api'
import { tableSnippets } from '../constants/codeSnippets'
import type { DataKind } from '../types/catalogue'
import Button from './ui/Button'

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
  const all = kind === 'raster' ? imageSnippets(base || ACCESS_API, fqn, token) : tableSnippets(base || ACCESS_API, fqn, token)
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
        <Button size="sm" onClick={() => { copyText(code); setCopied(true); setTimeout(() => setCopied(false), 1500) }}>
          {copied ? 'Copied' : 'Copy'}</Button>
      </div>
    </div>
  )
}
