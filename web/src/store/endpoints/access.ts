// Data access: requests, my approved access, and the first rows of an approved dataset.
import { api } from '../api'

import { dataRowsReq, publicReq } from '../requests'
import type { Args } from '../../types/api'

export const accessApi = api.injectEndpoints({
  endpoints: (b) => ({
    requestAccess: b.mutation<any, Args>({ query: ([form]) => publicReq('/access/request', { method: 'POST', body: form, auth: true }) }),
    getMyAccess: b.query<any, Args>({ query: () => publicReq('/me/access', { auth: true }) }),
    submitDataRequest: b.mutation<any, Args>({ query: ([form]) => publicReq('/data-requests', { method: 'POST', body: form, auth: true }) }),
    getDataRows: b.query<any, Args>({ query: ([fqn, token, limit = 10]) => dataRowsReq(fqn, token, limit) }),
  }),
})
