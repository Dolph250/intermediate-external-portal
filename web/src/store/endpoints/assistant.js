// "Ask the data" (assistant_api.py)
import { api } from '../api'
import { assistantReq } from '../requests'

export const assistantApi = api.injectEndpoints({
  endpoints: (b) => ({
    // question: {q, model: 'auto'|'gpt'|'llama', image?: data URL, history?: [{q, sql, answer}]}
    askTheData: b.mutation({ query: ([question]) =>
      assistantReq('/ask', { method: 'POST', body: typeof question === 'string' ? { q: question } : question }) }),
    askHistory: b.query({ query: ([session]) =>
      assistantReq(`/history?session=${encodeURIComponent(session)}`, { ignoreDetail: true, strictJson: true }) }),
    askRate: b.mutation({ query: ([id, value]) => assistantReq('/feedback', { method: 'POST', body: { id, value } }) }),
    askModels: b.query({ query: () => assistantReq('/models', { ignoreDetail: true, strictJson: true }) }),
  }),
})
