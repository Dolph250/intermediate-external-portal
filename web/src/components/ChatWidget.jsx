import { useEffect, useRef, useState } from 'react'
import Icon from './Icon'
import { askTheData, CHAT_ENABLED } from '../services/api'

const SUGGESTIONS = ['How many towers per operator?', 'Total length of MV lines in Nyarugenge in km',
  'How many schools are in Gasabo?', 'Show bus stops in Kicukiro']

// "Ask the data": the local language model answers from the catalogued tables.
// Hidden when VITE_ENABLE_CHAT is not "true" (e.g. once published, until the model has a server).
export default function ChatWidget() {
  const [open, setOpen] = useState(false)
  const [q, setQ] = useState('')
  const [msgs, setMsgs] = useState([])
  const [busy, setBusy] = useState(false)
  const end = useRef(null)
  useEffect(() => end.current?.scrollIntoView({ behavior: 'smooth' }), [msgs, busy])
  if (!CHAT_ENABLED) return null

  const ask = async (text) => {
    const question = (text ?? q).trim()
    if (!question || busy) return
    setQ(''); setMsgs((m) => [...m, { me: true, text: question }]); setBusy(true)
    try {
      const r = await askTheData(question)
      const answer = r.error || r.answer || r.summary || r.explanation || r.text ||
        (r.rows ? `Found ${r.rows.length} row${r.rows.length === 1 ? '' : 's'}.` : 'Done.')
      setMsgs((m) => [...m, { text: answer, rows: r.rows, columns: r.columns, sql: r.sql }])
    } catch (e) {
      setMsgs((m) => [...m, { text: `The assistant is not available right now (${e.message}).`, error: true }])
    } finally { setBusy(false) }
  }

  return (
    <>
      <button className="chat-fab" onClick={() => setOpen((o) => !o)} aria-label="Ask the data">
        <Icon name={open ? 'close' : 'chat'} size={24} /></button>
      {open && (
        <section className="chat" aria-label="Ask the data">
          <header><div><b>Ask the data</b><span>Questions answered from the catalogued tables</span></div>
            <button onClick={() => setOpen(false)} aria-label="Close"><Icon name="close" size={18} /></button></header>
          <div className="chat-body">
            {msgs.length === 0 && (
              <>
                <p className="muted">Ask about power, fibre, towers, bus stops, water, schools or health.</p>
                <div className="chat-suggest">{SUGGESTIONS.map((s) => <button key={s} onClick={() => ask(s)}>{s}</button>)}</div>
              </>
            )}
            {msgs.map((m, i) => (
              <div key={i} className={`msg ${m.me ? 'me' : ''} ${m.error ? 'err' : ''}`}>
                <p>{m.text}</p>
                {Array.isArray(m.rows) && m.rows.length > 0 && Array.isArray(m.columns) && (
                  <div className="msg-table"><table>
                    <thead><tr>{m.columns.map((c) => <th key={c}>{c}</th>)}</tr></thead>
                    <tbody>{m.rows.slice(0, 12).map((r, k) => (
                      <tr key={k}>{(Array.isArray(r) ? r : m.columns.map((c) => r[c])).map((v, j) => <td key={j}>{String(v ?? '')}</td>)}</tr>
                    ))}</tbody>
                  </table></div>
                )}
                {m.sql && <details><summary>SQL</summary><code>{m.sql}</code></details>}
              </div>
            ))}
            {busy && <div className="msg typing"><span /><span /><span /></div>}
            <div ref={end} />
          </div>
          <form className="chat-input" onSubmit={(e) => { e.preventDefault(); ask() }}>
            <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Ask about Rwanda infrastructure…" />
            <button type="submit" disabled={busy || !q.trim()} aria-label="Send"><Icon name="send" size={18} /></button>
          </form>
        </section>
      )}
    </>
  )
}
