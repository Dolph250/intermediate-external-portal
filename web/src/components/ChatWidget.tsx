import AskData from './AskData'
import { askTheData, askModels, askHistory, askRate, CHAT_ENABLED } from '../services/api'

const SUGGESTIONS = ['How many towers per operator?', 'Total length of MV lines in Nyarugenge in km',
  'Schools per district as a pie chart', 'Show bus stops in Kicukiro on a map']

// "Ask the data": GPT (or free Llama / Qwen when GPT is unavailable) answers from the catalogued
// tables with a table, a chart and a map. Hidden when VITE_ENABLE_CHAT is not "true".
export default function ChatWidget() {
  if (!CHAT_ENABLED) return null
  return <AskData ask={askTheData} models={askModels} loadHistory={askHistory} rate={askRate} portal="public"
                  suggestions={SUGGESTIONS}
                  subtitle="Questions answered from the catalogued tables" />
}
