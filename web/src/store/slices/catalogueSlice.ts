// The published datasets and the headline figures, loaded once and shared by every page.
// The list is read again every minute and when the tab comes back (CatalogueProvider), so a
// dataset unpublished in GeoHub leaves the home page and search on its own.
import { createAsyncThunk, createSelector, createSlice, type PayloadAction } from '@reduxjs/toolkit'
import type { Dataset } from '../types'

export interface CatalogueState { datasets: Dataset[]; stats: any; loading: boolean; error: string | null }
/** quiet: refresh in the background without showing the loader */
export type LoadOpts = { quiet?: boolean } | void
import { getDatasets, getStats } from '../../services/api'
import { isPublicDataset, loadSnapshot, statsFor } from '../../services/publicRule'
import { themeKey } from '../../data/themes'

export const loadCatalogue = createAsyncThunk<{ datasets: Dataset[]; stats: any }, LoadOpts>('catalogue/load', async () => {
  const [d, s, snap] = await Promise.all([getDatasets(), getStats().catch(() => null), loadSnapshot()])
  // only datasets classified Public internally (see services/publicRule.ts)
  const shown = (d.datasets || []).filter((x: any) => isPublicDataset(x, snap))
    .map((x: Dataset) => ({ ...x, theme: themeKey(x.theme) }))
  return { datasets: shown, stats: statsFor(shown, s) }
})

const catalogueSlice = createSlice({
  name: 'catalogue',
  initialState: { datasets: [], stats: null, loading: true, error: null } as CatalogueState,
  reducers: {
    datasetUpdated: (s, a: PayloadAction<{ fqn: string; changes: Partial<Dataset> }>) => { s.datasets = s.datasets.map(d => (d.fqn === a.payload.fqn ? { ...d, ...a.payload.changes } : d)) },
    datasetRemoved: (s, a: PayloadAction<string>) => { s.datasets = s.datasets.filter(d => d.fqn !== a.payload) },
  },
  extraReducers: (b) => {
    b.addCase(loadCatalogue.pending, (s, a) => { if (!(a.meta.arg && a.meta.arg.quiet)) s.loading = true })
     .addCase(loadCatalogue.fulfilled, (s, a) => { Object.assign(s, a.payload, { loading: false, error: null }) })
     .addCase(loadCatalogue.rejected, (s, a) => { s.loading = false; s.error = a.error.message ?? null })
  },
})
export const { datasetUpdated, datasetRemoved } = catalogueSlice.actions
export const selectThemeCounts = createSelector((st: { catalogue: CatalogueState }) => st.catalogue.datasets,
  (datasets) => datasets.reduce<Record<string, number>>((c, d) => ({ ...c, [d.theme]: (c[d.theme] || 0) + 1 }), {}))
export default catalogueSlice.reducer
