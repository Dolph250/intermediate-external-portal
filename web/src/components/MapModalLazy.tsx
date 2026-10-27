import { Suspense, lazy } from 'react'
import { SkelMap } from './Skeleton'

// The map (Leaflet) is only downloaded the first time someone opens one.
const MapModal = lazy(() => import('./MapModal'))

export default function MapModalLazy(props: { dataset?: any; onClose?: any }) {
  if (!props.dataset) return null
  return (
    <Suspense fallback={
      <div className="modal-backdrop">
        <div className="modal map-modal" role="dialog" aria-label={`Map of ${props.dataset.title || 'the dataset'}`}>
          <header><div><b>{props.dataset.title}</b><span>Opening the map…</span></div></header>
          <div className="mapmodal-wrap"><SkelMap label="Opening the map…" /></div>
        </div>
      </div>}>
      <MapModal {...props} />
    </Suspense>
  )
}
