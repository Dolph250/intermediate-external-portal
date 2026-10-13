// Catalogue endpoints (public_api.py). Hooks for components, e.g.
//   const { data, isLoading } = catalogueApi.useGetDatasetQuery([fqn])
import { api } from '../api'
import { publicReq } from '../requests'
import { enc } from '../../config/services'

export const catalogueApi = api.injectEndpoints({
  endpoints: (b) => ({
    getStats: b.query({ query: () => publicReq('/stats') }),
    getThemes: b.query({ query: () => publicReq('/themes') }),
    getDatasets: b.query({ query: () => publicReq('/datasets') }),
    getDataset: b.query({ query: ([fqn]) => publicReq(`/datasets/${enc(fqn)}`) }),
    getSample: b.query({ query: ([fqn]) => publicReq(`/datasets/${enc(fqn)}/sample`) }),
    getMapLayer: b.query({ query: ([fqn, limit = 5000]) => publicReq(`/datasets/${enc(fqn)}/map?limit=${limit}`) }),
    countView: b.mutation({ query: ([fqn, visitor]) => publicReq(`/datasets/${enc(fqn)}/view`, { method: 'POST', body: { visitor } }) }),
    countShare: b.mutation({ query: ([fqn, platform]) => publicReq(`/datasets/${enc(fqn)}/share`, { method: 'POST', body: { platform } }) }),
  }),
})
