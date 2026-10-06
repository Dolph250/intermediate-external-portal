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

  const load = useCallback(async () => {
    setLoading(true)
    try {
      const [d, s] = await Promise.all([getDatasets(), getStats().catch(() => null)])
      setDatasets(d.datasets || []); setStats(s); setError(null)
    } catch (e) { setError(e.message) } finally { setLoading(false) }
  }, [])
  useEffect(() => { load() }, [load])

  const themeCounts = useMemo(() => datasets.reduce((c, d) => ({ ...c, [d.theme]: (c[d.theme] || 0) + 1 }), {}), [datasets])
  const update = (fqn, changes) => setDatasets((all) => all.map((d) => (d.fqn === fqn ? { ...d, ...changes } : d)))

  return (
    <CatalogueContext.Provider value={{ datasets, stats, loading, error, reload: load, themeCounts, update }}>
      {children}
    </CatalogueContext.Provider>
  )
}
export const useCatalogue = () => useContext(CatalogueContext)
