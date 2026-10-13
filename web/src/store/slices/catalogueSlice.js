// The published datasets and the headline figures, loaded once and shared by every page.
// The list is read again every minute and when the tab comes back (CatalogueProvider), so a
// dataset unpublished in GeoHub leaves the home page and search on its own.
import { createAsyncThunk, createSelector, createSlice } from '@reduxjs/toolkit'
import { getDatasets, getStats } from '../../services/api'

export const loadCatalogue = createAsyncThunk('catalogue/load', async () => {
  const [d, s] = await Promise.all([getDatasets(), getStats().catch(() => null)])
  return { datasets: d.datasets || [], stats: s }
})

const catalogueSlice = createSlice({
  name: 'catalogue',
  initialState: { datasets: [], stats: null, loading: true, error: null },
  reducers: {
    datasetUpdated: (s, a) => { s.datasets = s.datasets.map(d => (d.fqn === a.payload.fqn ? { ...d, ...a.payload.changes } : d)) },
    datasetRemoved: (s, a) => { s.datasets = s.datasets.filter(d => d.fqn !== a.payload) },
  },
  extraReducers: (b) => {
    b.addCase(loadCatalogue.pending, (s, a) => { if (!a.meta.arg?.quiet) s.loading = true })
     .addCase(loadCatalogue.fulfilled, (s, a) => { Object.assign(s, a.payload, { loading: false, error: null }) })
     .addCase(loadCatalogue.rejected, (s, a) => { s.loading = false; s.error = a.error.message })
  },
})
export const { datasetUpdated, datasetRemoved } = catalogueSlice.actions
export const selectThemeCounts = createSelector((st) => st.catalogue.datasets,
  (datasets) => datasets.reduce((c, d) => ({ ...c, [d.theme]: (c[d.theme] || 0) + 1 }), {}))
export default catalogueSlice.reducer
