// Data access: requests, my approved access, and the first rows of an approved dataset.
import { api } from '../api'
import { dataRowsReq, publicReq } from '../requests'

export const accessApi = api.injectEndpoints({
  endpoints: (b) => ({
    requestAccess: b.mutation({ query: ([form]) => publicReq('/access/request', { method: 'POST', body: form, auth: true }) }),
    getMyAccess: b.query({ query: () => publicReq('/me/access', { auth: true }) }),
    submitDataRequest: b.mutation({ query: ([form]) => publicReq('/data-requests', { method: 'POST', body: form, auth: true }) }),
    getDataRows: b.query({ query: ([fqn, token, limit = 10]) => dataRowsReq(fqn, token, limit) }),
  }),
})
