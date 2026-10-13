// Catalogue endpoints (public_api.py). Hooks for components, e.g.
//   const { data, isLoading } = catalogueApi.useGetDatasetQuery([fqn])
import { api } from '../api'
import type { Args } from '../types'
import { publicReq } from '../requests'
import { enc } from '../../config/services'

export const catalogueApi = api.injectEndpoints({
  endpoints: (b) => ({
    getStats: b.query<any, Args>({ query: () => publicReq('/stats') }),
    getThemes: b.query<any, Args>({ query: () => publicReq('/themes') }),
    getDatasets: b.query<any, Args>({ query: () => publicReq('/datasets') }),
    getDataset: b.query<any, Args>({ query: ([fqn]) => publicReq(`/datasets/${enc(fqn)}`) }),
    getSample: b.query<any, Args>({ query: ([fqn]) => publicReq(`/datasets/${enc(fqn)}/sample`) }),
    getMapLayer: b.query<any, Args>({ query: ([fqn, limit = 5000]) => publicReq(`/datasets/${enc(fqn)}/map?limit=${limit}`) }),
    countView: b.mutation<any, Args>({ query: ([fqn, visitor]) => publicReq(`/datasets/${enc(fqn)}/view`, { method: 'POST', body: { visitor } }) }),
    countShare: b.mutation<any, Args>({ query: ([fqn, platform]) => publicReq(`/datasets/${enc(fqn)}/share`, { method: 'POST', body: { platform } }) }),
  }),
})
