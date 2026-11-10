import { useState } from 'react'
import AskData from './AskData'
import MapModal from './MapModalLazy'
import { askTheData, askModels, askHistory, askRate, CHAT_ENABLED } from '../services/api'

const SUGGESTIONS = ['How many towers per operator?', 'Total length of MV lines in Nyarugenge in km',
  'Schools per district as a pie chart', 'Show bus stops in Kicukiro on a map']

// GeoHub AI Assistant: GPT-4o (or the MCP catalogue search) answers from the catalogued
// tables with a table, a chart and a map. A map answer opens in the portal's map window
// (satellite imagery, a short flight to the features). Hidden when VITE_ENABLE_CHAT is not "true".
export default function ChatWidget() {
  const [map, setMap] = useState<any>(null)
  if (!CHAT_ENABLED) return null
  return (
    <>
      <AskData ask={askTheData} models={askModels} loadHistory={askHistory} rate={askRate} portal="public"
               suggestions={SUGGESTIONS} subtitle="GPT-4o and MCP catalogue search"
               onMap={(geojson: any, title: string) => setMap({
                 fqn: `chat-${Date.now()}`, title: title || 'Map from the GeoHub AI Assistant',
                 theme: 'Other', color: '#22D3EE', geojson, total: geojson?.numberMatched, fromChat: true })} />
      {map && <MapModal dataset={map} onClose={() => setMap(null)} />}
    </>
  )
}
