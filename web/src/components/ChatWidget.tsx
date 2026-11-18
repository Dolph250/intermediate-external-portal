import { useState } from 'react'
import AskData from './AskData'
import MapModal from './MapModalLazy'
import Swal from 'sweetalert2'
import { askTheData, askModels, askHistory, askRate, getMyAccess, CHAT_ENABLED } from '../services/api'
import { useAuth } from '../context/AuthContext'
import { datasetPath } from '../services/format'

// the short code at the end of a public name: the same dataset whatever its title part says
const codeOf = (name: any) => String(name || '').split('-').pop()

// A CSV from the chat is a download: allowed only when the visitor is signed in and has approved,
// unexpired access to every dataset the rows come from. Otherwise they are sent to the dataset page.
async function mayDownload(turn: any, user: any): Promise<boolean> {
  const sources: any[] = turn.sources || []
  const link = (s: any) => `${import.meta.env.BASE_URL.replace(/\/$/, '')}${datasetPath(s.fqn)}?tab=data&view=download`
  if (!user) {
    const r = await Swal.fire({ icon: 'info', title: 'Sign in to download',
      text: 'Downloads need a free RSA GeoHub account and access to the dataset.',
      showCancelButton: true, confirmButtonText: 'Sign in', confirmButtonColor: '#0079A8' })
    if (r.isConfirmed) window.location.href = `${import.meta.env.BASE_URL}signin?next=${encodeURIComponent(location.pathname + location.search)}`
    return false
  }
  if (!sources.length) {
    await Swal.fire({ icon: 'info', title: 'Download from the dataset page',
      text: 'This answer does not name its dataset, so it cannot be saved here. Open the dataset and use Get the data → Download.',
      confirmButtonColor: '#0079A8' })
    return false
  }
  let reqs: any[] = []
  try { reqs = (await getMyAccess())?.requests || [] } catch { reqs = [] }
  const ok = (s: any) => reqs.some((r: any) => r.status === 'approved' && r.token
    && (!r.expires || !Number.isFinite(Number(r.expires)) || Number(r.expires) * 1000 > Date.now())
    && [r.dataset, ...(r.datasets || []).map((x: any) => x?.fqn ?? x)].some((f: any) => codeOf(f) === codeOf(s.fqn)))
  const missing = sources.filter((s) => !ok(s))
  if (!missing.length) return true
  const r = await Swal.fire({ icon: 'warning', title: 'Access needed to download',
    html: `You do not have access to ${missing.map((s) => `<b>${String(s.title).replace(/</g, '&lt;')}</b>`).join(', ')} yet. `
      + 'Get access on the dataset page (public datasets are approved at once), then download.',
    showCancelButton: true, confirmButtonText: 'Get access', confirmButtonColor: '#0079A8' })
  if (r.isConfirmed) window.location.href = link(missing[0])
  return false
}

const SUGGESTIONS = ['How many towers per operator?', 'Total length of MV lines in Nyarugenge in km',
  'Schools per district as a pie chart', 'Show bus stops in Kicukiro on a map']

// GeoHub AI Assistant: GPT-4o (or the MCP catalogue search) answers from the catalogued
// tables with a table, a chart and a map. A map answer opens in the portal's map window
// (satellite imagery, a short flight to the features). Hidden when VITE_ENABLE_CHAT is not "true".
export default function ChatWidget() {
  const [map, setMap] = useState<any>(null)
  const { user } = useAuth()
  if (!CHAT_ENABLED) return null
  return (
    <>
      <AskData ask={askTheData} models={askModels} loadHistory={askHistory} rate={askRate} portal="public"
               canDownload={(t: any) => mayDownload(t, user)}
               suggestions={SUGGESTIONS} subtitle="Ask about Rwanda's geospatial data"
               onMap={(geojson: any, title: string) => setMap({
                 fqn: `chat-${Date.now()}`, title: title || 'Map from the GeoHub AI Assistant',
                 theme: 'Other', color: '#22D3EE', geojson, total: geojson?.numberMatched, fromChat: true })} />
      {map && <MapModal dataset={map} onClose={() => setMap(null)} />}
    </>
  )
}
