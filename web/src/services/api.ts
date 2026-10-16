// All calls to the public portal's servers, grouped by area. Pages import these functions;
// each one dispatches a Redux Toolkit Query endpoint (src/store/endpoints/*), so every request
// goes through the store and its hardened client (src/store/baseQuery.ts).
// In a component you may also use the endpoint hooks directly, e.g.
//   catalogueApi.useGetDatasetQuery([fqn])
import { call, request } from '../store/api'
import { catalogueApi } from '../store/endpoints/catalogue'
import { accountsApi } from '../store/endpoints/accounts'
import { accessApi } from '../store/endpoints/access'
import { assistantApi } from '../store/endpoints/assistant'
import { mapReq } from '../store/requests'
import { ACCESS_API, API } from '../config/services'
import type { User } from '../store/types'

export { API, ACCESS_API, ASSISTANT, CHAT_ENABLED, getToken, setToken } from '../config/services'

// Each function takes the endpoint's arguments in order, e.g. getDataset(fqn), and resolves
// with the server's answer (or throws an Error with .status).
const run = <T = any>(endpoint: Parameters<typeof call>[0]) => (...args: any[]): Promise<T> => call<T>(endpoint, args)

// ---- catalogue
export const getStats = run(catalogueApi.endpoints.getStats)
export const getThemes = run(catalogueApi.endpoints.getThemes)
export const getDatasets = run(catalogueApi.endpoints.getDatasets)
export const getDataset = run(catalogueApi.endpoints.getDataset)
export const getSample = run(catalogueApi.endpoints.getSample)
export const getMapLayer = run(catalogueApi.endpoints.getMapLayer)
export const countView = run(catalogueApi.endpoints.countView)
export const countShare = run(catalogueApi.endpoints.countShare)
// the full GeoJSON for the dataset map (MapModal)
export const getMapGeojson = (fqn: string): Promise<any> => request(mapReq(fqn))

// ---- accounts
export const signUp = run(accountsApi.endpoints.signUp)
export const signIn = run(accountsApi.endpoints.signIn)
export const getMe = run<User>(accountsApi.endpoints.getMe)
export const forgotPassword = run(accountsApi.endpoints.forgotPassword)
export const checkResetLink = run(accountsApi.endpoints.checkResetLink)
export const resetPassword = run(accountsApi.endpoints.resetPassword)
export const changePassword = run(accountsApi.endpoints.changePassword)

// ---- data access
export const requestAccess = run(accessApi.endpoints.requestAccess)
export const getMyAccess = run(accessApi.endpoints.getMyAccess)
export const submitDataRequest = run(accessApi.endpoints.submitDataRequest)
// The first rows of a dataset with an approved token (data-access API, any server version):
// { data: [{column: value}], pagination: { page, limit, total, pages } }
export const getDataRows = run(accessApi.endpoints.getDataRows)

// Download links for an approved token (served by the data-access API).
// format: 'csv' (attributes) or 'geojson' (attributes + geometry, EPSG:4326)
export const downloadUrl = (fqn: string, token: string, format = 'csv'): string =>
  `${ACCESS_API}/data/${fqn}/download.${format}?token=${encodeURIComponent(token)}`

// The dataset in a format the visitor picks on the Download sub-tab, zipped with its metadata:
// geojson shapefile gpkg kml csv xlsx (map layers) | csv xlsx json (tables) | geotiff (images)
export const downloadAsUrl = (fqn: string, token: string, format: string): string =>
  `${ACCESS_API}/data/${fqn}/download/${encodeURIComponent(format)}?token=${encodeURIComponent(token)}`

// A light GeoTIFF of an image dataset, drawn on the Visualize map (public_api.py)
export const rasterUrl = (fqn: string): string => `${API}/datasets/${encodeURIComponent(fqn)}/raster`

// ---- "Ask the data" (assistant_api.py: GPT with free Llama / Qwen fallback)
export const askTheData = run(assistantApi.endpoints.askTheData)
export const askHistory = run(assistantApi.endpoints.askHistory)
export const askRate = run(assistantApi.endpoints.askRate)
export const askModels = run(assistantApi.endpoints.askModels)
