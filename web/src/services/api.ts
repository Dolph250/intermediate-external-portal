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
import { ACCESS_API, API, getToken } from '../config/services'
import type { User } from '../types/catalogue'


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
export const resendSignupCode = run(accountsApi.endpoints.resendSignupCode)
export const verifySignup = run(accountsApi.endpoints.verifySignup)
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
// session: the visitor's sign-in, so an image they were given access to loads even when unpublished
export const rasterUrl = (fqn: string): string => {
  const s = getToken()
  return `${API}/datasets/${encodeURIComponent(fqn)}/raster${s ? `?session=${encodeURIComponent(s)}` : ''}`
}

// ---- "Ask the data" (assistant_api.py: GPT with free Llama / Qwen fallback)
export const askTheData = run(assistantApi.endpoints.askTheData)
export const askHistory = run(assistantApi.endpoints.askHistory)
export const askRate = run(assistantApi.endpoints.askRate)
export const askModels = run(assistantApi.endpoints.askModels)

// Images on the Visualize map, drawn the same way as on the internal portal (map_routes.py,
// served by public_api.py under /geo): what the image is (bands), then 256 px tiles (ArcGIS) or
// one picture (PostGIS). session: the visitor's sign-in, for datasets given to them.
const geoQ = (fqn: string, extra = ''): string => {
  const s = getToken()
  return `fqn=${encodeURIComponent(fqn)}${extra}${s ? `&session=${encodeURIComponent(s)}` : ''}`
}
export const geoInfoUrl = (fqn: string): string => `${API}/geo/map/info?${geoQ(fqn)}`
export const geoTileTemplate = (fqn: string, bands: number[], stretch: string): string =>
  `${API}/geo/map/tile/{z}/{x}/{y}?${geoQ(fqn, `&bands=${bands.join(',')}&stretch=${stretch}`)}`
export const geoImageUrl = (fqn: string, bands: number[], stretch: string): string =>
  `${API}/geo/map/image?${geoQ(fqn, `&bands=${bands.join(',')}&stretch=${stretch}`)}`
