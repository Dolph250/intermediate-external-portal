import { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react'
import { getDatasets, getStats } from '../services/api'

// The public catalogue is loaded once and shared by every page, so moving
// between pages is instant (no page refresh, no repeated downloads).
const CatalogueContext = createContext(null)

export function CatalogueProvider({ children }) {
  const [datasets, setDatasets] = useState([])
  const [stats, setStats] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)

  const load = useCallback(async (quiet = false) => {
    if (!quiet) setLoading(true)
    try {
      const [d, s] = await Promise.all([getDatasets(), getStats().catch(() => null)])
      setDatasets(d.datasets || []); setStats(s); setError(null)
    } catch (e) { setError(e.message) } finally { setLoading(false) }
  }, [])
  useEffect(() => { load() }, [load])
  // The list is read again every minute while the page is open, and when you come back to
  // the tab, so a dataset unpublished in GeoHub (Sensitive / Internal / ... or isReady = No)
  // leaves the home page and search on its own - no reload, no restart.
  useEffect(() => {
    let last = Date.now()
    const again = () => {
      if (document.visibilityState === 'visible' && Date.now() - last > 20000) { last = Date.now(); load(true) }
    }
    const timer = setInterval(again, 60000)
    document.addEventListener('visibilitychange', again)
    window.addEventListener('focus', again)
    return () => { clearInterval(timer); document.removeEventListener('visibilitychange', again); window.removeEventListener('focus', again) }
  }, [load])

  const themeCounts = useMemo(() => datasets.reduce((c, d) => ({ ...c, [d.theme]: (c[d.theme] || 0) + 1 }), {}), [datasets])
  const remove = (fqn) => setDatasets((all) => all.filter((d) => d.fqn !== fqn))
  const update = (fqn, changes) => setDatasets((all) => all.map((d) => (d.fqn === fqn ? { ...d, ...changes } : d)))

  return (
    <CatalogueContext.Provider value={{ datasets, stats, loading, error, reload: load, themeCounts, update, remove }}>
      {children}
    </CatalogueContext.Provider>
  )
}
export const useCatalogue = () => useContext(CatalogueContext)
