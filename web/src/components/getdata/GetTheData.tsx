import { useSearchParams } from 'react-router-dom'
import Icon from '../Icon'
import DataPreview from './DataPreview'
import DataMap from './DataMap'
import DataDownload from './DataDownload'
import { datasetKind } from './zipDownload'

// "Get the data" tab: three sub-tabs. The choice is kept in the URL
// (?tab=data&view=preview|visualize|download) so it can be linked to and so
// people come back to the right place after signing in.
export const VIEWS = [
  ['preview', 'Preview', 'eye'],
  ['visualize', 'Visualize', 'pin'],
  ['download', 'Download', 'download'],
]

export default function GetTheData({ d }: { d?: any; children?: any }) {
  const [params, setParams] = useSearchParams()
  // An image (raster) has no rows to preview: Preview is switched off and Visualize opens instead.
  const raster = datasetKind(d) === 'raster'
  const asked = VIEWS.some(([k]) => k === params.get('view')) ? params.get('view') : 'preview'
  const view = raster && asked === 'preview' ? 'visualize' : asked

  const choose = (k) => {
    const next = new URLSearchParams(params)
    next.set('tab', 'data')
    next.set('view', k)
    setParams(next, { replace: true })
  }

  return (
    <div className="getdata">
      <div className="subtabs" role="tablist" aria-label="Get the data">
        {VIEWS.map(([k, label, icon]) => (
          <button key={k} role="tab" id={`sub-${k}`} aria-selected={view === k} aria-controls={`subpanel-${k}`}
                  className={view === k ? 'active' : ''} onClick={() => choose(k)}
                  disabled={raster && k === 'preview'}
                  title={raster && k === 'preview' ? 'An image has no rows to preview: use Visualize to see it' : undefined}>
            <Icon name={icon} size={17} /> {label}
          </button>
        ))}
      </div>
      <div className="subpanel" role="tabpanel" id={`subpanel-${view}`} aria-labelledby={`sub-${view}`}>
        {view === 'preview' && <DataPreview d={d} />}
        {view === 'visualize' && <DataMap d={d} />}
        {view === 'download' && <DataDownload d={d} />}
      </div>
    </div>
  )
}
