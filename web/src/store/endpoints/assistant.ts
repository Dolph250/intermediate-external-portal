// "Ask the data" (assistant_api.py)
import { api } from '../api'

import { assistantReq } from '../requests'
import type { Args } from '../../types/api'

export const assistantApi = api.injectEndpoints({
  endpoints: (b) => ({
    // question: {q, model: 'auto'|'gpt'|'llama'|'mcp', image?: data URL, history?: [{q, sql, answer}]}
    askTheData: b.mutation<any, Args>({ query: ([question]) =>
      assistantReq('/ask', { method: 'POST', body: typeof question === 'string' ? { q: question } : question }) }),
    askHistory: b.query<any, Args>({ query: ([session]) =>
      assistantReq(`/history?session=${encodeURIComponent(session)}&portal=public`, { ignoreDetail: true, strictJson: true }) }),
    askRate: b.mutation<any, Args>({ query: ([id, value]) => assistantReq('/feedback', { method: 'POST', body: { id, value } }) }),
    askModels: b.query<any, Args>({ query: () => assistantReq('/models?portal=public', { ignoreDetail: true, strictJson: true }) }),
  }),
})
