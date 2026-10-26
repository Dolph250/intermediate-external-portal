import { Suspense, lazy } from 'react'
import { SkelMap } from './Skeleton'

// The map (Leaflet) is only downloaded the first time someone opens one.
const MapModal = lazy(() => import('./MapModal'))

export default function MapModalLazy(props: { dataset?: any; onClose?: any }) {
  if (!props.dataset) return null
  return (
    <Suspense fallback={
      <div className="pmap-scrim">
        <div className="pmap" role="dialog" aria-label={`Map of ${props.dataset.title || 'the dataset'}`}>
          <div className="pmap-head"><div className="pmap-title"><b>{props.dataset.title}</b></div></div>
          <div className="pmap-body"><SkelMap label="Opening the map…" /></div>
          <div className="pmap-foot">Opening the map…</div>
        </div>
      </div>}>
      <MapModal {...props} />
    </Suspense>
  )
}
