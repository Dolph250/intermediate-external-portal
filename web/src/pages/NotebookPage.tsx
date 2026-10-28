import { useEffect, useRef, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import Icon from '../components/Icon'
import { useAuth } from '../context/AuthContext'
import { getDataset, getMyAccess } from '../services/api'
import { accessFor } from '../services/myAccess'
import { buildNotebook, connectionCell, ACCESS_BASE } from '../services/notebook'
import { datasetKind } from '../services/imagery'
import { SkelLines } from '../components/Skeleton'

const LAB = `${import.meta.env.BASE_URL}jupyter/lab/index.html`
const sleep = (ms) => new Promise((r) => setTimeout(r, ms))

export default function NotebookPage() {
  const { fqn: raw } = useParams()
  const fqn = decodeURIComponent(raw)
  const { user } = useAuth()
  const frame = useRef(null)
  const [access, setAccess] = useState(undefined)   // undefined = loading, null = no token
  const [title, setTitle] = useState(fqn)
  const [loaded, setLoaded] = useState(false)
  const [status, setStatus] = useState('Starting Jupyter… (first time takes ~20 s)')

  useEffect(() => {
    if (!user) return
    getDataset(fqn).then((d) => setTitle(d.title)).catch(() => {})
    getMyAccess()
      .then((r) => setAccess(accessFor(r.requests, fqn)?.token ? accessFor(r.requests, fqn) : null))
      .catch(() => setAccess(null))
  }, [user, fqn])

  // Once JupyterLab is up and we have a token: create/refresh the dataset notebook and open it
  useEffect(() => {
    if (!loaded || !access) return
    let cancelled = false
    ;(async () => {
      const win = frame.current.contentWindow
      let app
      // jupyter-lite.json sets exposeAppInBrowser, so JupyterLite publishes itself as window.jupyterapp
      for (let i = 0; i < 600 && !(app = win.jupyterapp); i++) await sleep(100)
      if (!app) return setStatus('Jupyter did not start. Please reload the page.')
      await app.restored
      if (cancelled) return

      // an image (raster) has no rows: its notebook downloads the GeoTIFF instead
      const kind = await datasetKind(ACCESS_BASE, fqn, access.token)
      const path = `${fqn.split('.').pop()}.ipynb`
      const contents = app.serviceManager.contents
      try {
        // Notebook exists: keep the user's work, only refresh the token cell
        const model = await contents.get(path, { content: true })
        const nb = model.content
        nb.cells = nb.cells.map((c) => (c.metadata?.geohub === 'connection' ? connectionCell(fqn, access.token, kind) : c))
        await contents.save(path, { type: 'notebook', format: 'json', content: nb })
      } catch {
        await contents.save(path, { type: 'notebook', format: 'json', content: buildNotebook(fqn, access.token, title, kind) })
      }
      const panel = await app.commands.execute('docmanager:open', { path, factory: 'Notebook' })
      // Run every cell straight away, so the table, charts and map appear without pressing anything
      setStatus(kind === 'raster' ? 'Loading Python and the image… (first time ~1 min)' : 'Loading Python and the data… (first time ~30 s)')
      try {
        await panel?.context?.ready
        await panel?.sessionContext?.ready
        if (cancelled) return
        app.shell.activateById(panel.id)
        await app.commands.execute('notebook:run-all-cells')
      } catch (e) {
        console.warn('[notebook] could not run the cells', e)
      }
      setStatus(null)
    })()
    return () => { cancelled = true }
  }, [loaded, access, fqn, title])

  if (!user) return <div className="container page"><p className="alert">Please <Link to="/signin">sign in</Link> to use notebooks.</p></div>
  if (access === undefined) return <div className="container page"><SkelLines n={4} label="Checking your access…" /></div>
  if (access === null) return (
    <div className="container page">
      <p className="alert">You need approved access to this dataset first.</p>
      <Link to={`/datasets/${encodeURIComponent(fqn)}`}>Back to the dataset</Link>
    </div>
  )

  return (
    <div className="notebook-page">
      <div className="notebook-bar">
        <Link to={`/datasets/${encodeURIComponent(fqn)}`} className="back"><Icon name="back" size={18} /> {title}</Link>
        {status && <span className="muted small">{status}</span>}
      </div>
      <iframe ref={frame} src={LAB} title="GeoHub Jupyter" className="notebook-frame"
              onLoad={() => setLoaded(true)} allow="clipboard-read; clipboard-write" />
    </div>
  )
}