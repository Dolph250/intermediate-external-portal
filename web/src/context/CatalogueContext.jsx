import { useEffect, useMemo } from 'react'
import { useDispatch, useSelector } from 'react-redux'
import { datasetRemoved, datasetUpdated, loadCatalogue, selectThemeCounts } from '../store/slices/catalogueSlice'

// The public catalogue is loaded once and shared by every page, so moving between pages is
// instant. It lives in the Redux store (state.catalogue, store/slices/catalogueSlice.js).
// CatalogueProvider loads it and keeps it fresh; useCatalogue() reads it:
//   const { datasets, stats, loading, error, reload, themeCounts, update, remove } = useCatalogue()
export function CatalogueProvider({ children }) {
  const dispatch = useDispatch()
  useEffect(() => { dispatch(loadCatalogue()) }, [dispatch])
  // The list is read again every minute while the page is open, and when you come back to
  // the tab, so a dataset unpublished in GeoHub (Sensitive / Internal / ... or isReady = No)
  // leaves the home page and search on its own - no reload, no restart.
  useEffect(() => {
    let last = Date.now()
    const again = () => {
      if (document.visibilityState === 'visible' && Date.now() - last > 20000) {
        last = Date.now(); dispatch(loadCatalogue({ quiet: true }))
      }
    }
    const timer = setInterval(again, 60000)
    document.addEventListener('visibilitychange', again)
    window.addEventListener('focus', again)
    return () => { clearInterval(timer); document.removeEventListener('visibilitychange', again); window.removeEventListener('focus', again) }
  }, [dispatch])
  return children
}

export const useCatalogue = () => {
  const dispatch = useDispatch()
  const { datasets, stats, loading, error } = useSelector((s) => s.catalogue)
  const themeCounts = useSelector(selectThemeCounts)
  const actions = useMemo(() => ({
    reload: (quiet = false) => dispatch(loadCatalogue({ quiet })),
    update: (fqn, changes) => dispatch(datasetUpdated({ fqn, changes })),
    remove: (fqn) => dispatch(datasetRemoved(fqn)),
  }), [dispatch])
  return { datasets, stats, loading, error, themeCounts, ...actions }
}
