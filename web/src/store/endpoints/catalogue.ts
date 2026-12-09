// Catalogue endpoints (public_api.py). The visitor's sign-in goes along (auth: true) so a
// dataset they were given access to opens even when it is not published on the portal. Hooks for components, e.g.
//   const { data, isLoading } = catalogueApi.useGetDatasetQuery([fqn])
import { api } from '../api'

import { publicReq } from '../requests'
import { enc } from '../../config/services'
import type { Args } from '../../types/api'

export const catalogueApi = api.injectEndpoints({
  endpoints: (b) => ({
    getStats: b.query<any, Args>({ query: () => publicReq('/stats') }),
    getThemes: b.query<any, Args>({ query: () => publicReq('/themes') }),
    getDatasets: b.query<any, Args>({ query: () => publicReq('/datasets') }),
    getDataset: b.query<any, Args>({ query: ([fqn]) => publicReq(`/datasets/${enc(fqn)}`, { auth: true }) }),
    getSample: b.query<any, Args>({ query: ([fqn]) => publicReq(`/datasets/${enc(fqn)}/sample`, { auth: true }) }),
    getMapLayer: b.query<any, Args>({ query: ([fqn, limit = 5000]) => publicReq(`/datasets/${enc(fqn)}/map?limit=${limit}`, { auth: true }) }),
    countView: b.mutation<any, Args>({ query: ([fqn, visitor]) => publicReq(`/datasets/${enc(fqn)}/view`, { method: 'POST', body: { visitor }, auth: true }) }),
    countShare: b.mutation<any, Args>({ query: ([fqn, platform]) => publicReq(`/datasets/${enc(fqn)}/share`, { method: 'POST', body: { platform }, auth: true }) }),
  }),
})
