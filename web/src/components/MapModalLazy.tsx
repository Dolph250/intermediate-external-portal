import { Suspense, lazy } from 'react'

// The map (Leaflet) is only downloaded the first time someone opens one.
const MapModal = lazy(() => import('./MapModal'))

export default function MapModalLazy(props: { dataset?: any; onClose?: any }) {
  if (!props.dataset) return null
  return (
    <Suspense fallback={<div className="map-loading" role="status"><span className="spin" aria-hidden="true" /> Opening the map…</div>}>
      <MapModal {...props} />
    </Suspense>
  )
}
