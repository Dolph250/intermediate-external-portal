import { useEffect } from 'react'
import Icon from './Icon'
import Button from './ui/Button'

// The version shown to users and stored with each request when they tick "I accept".
export const TERMS_VERSION = '2026-11'

// Terms of use and data disclaimer: the same text on the About page and in the pop-up of the
// download form, so what people accept is exactly what the About page says.
export function TermsContent() {
  return (
    <>
    <h3>Data ownership</h3>
    <ul>
      <li>Each dataset remains the property of the institution that produced it (the data owner named on the
          dataset page). The Rwanda Space Agency catalogues and shares it on the owner's behalf.</li>
      <li>Cite the data owner and “Rwanda Space Agency, Geospatial Data Portal” as the source in any product,
          publication or service that uses the data.</li>
    </ul>
    <h3>Access and use</h3>
    <ul>
      <li>Data is provided for the purpose stated in your request and under the licence or terms shown on the
          dataset page. Commercial use needs that use to be stated and approved.</li>
      <li>Restricted datasets are shared only with approved users. Do not redistribute them, and do not share
          your personal token: it works only for the datasets and the period it was issued for.</li>
      <li>Access may be suspended or revoked if the terms are not respected. Every download and API call is logged.</li>
      <li>Your name, email, phone and organisation are stored only to process and audit data requests.</li>
    </ul>
    <h3>Limitations of data and analyses</h3>
    <ul>
      <li>Datasets are provided “as is”. They reflect the source and date shown in their metadata and may be
          incomplete, out of date or contain errors; check the metadata before relying on them.</li>
      <li><b>Insights, statistics, maps and other analytical outputs produced from these datasets, on this portal or
          elsewhere, are not official figures</b> unless they have been validated against the latest authoritative
          data by the relevant data-owning institution.</li>
      <li>The Rwanda Space Agency and the data owners are not liable for decisions or losses resulting from the
          use of the data or of analyses derived from it.</li>
      <li>Found an error? Write to us on <a href="mailto:geospatialsupport@space.gov.rw">geospatialsupport@space.gov.rw</a> with the dataset name.</li>
    </ul>
    </>
  )
}

export function TermsModal({ onClose, onAccept }: { onClose: () => void; onAccept?: () => void }) {
  useEffect(() => {
    const esc = (e: KeyboardEvent) => e.key === 'Escape' && onClose()
    window.addEventListener('keydown', esc)
    return () => window.removeEventListener('keydown', esc)
  }, [onClose])
  return (
    <div className="terms-scrim" onClick={onClose}>
      <div className="terms-modal" role="dialog" aria-modal="true" aria-labelledby="terms-title" onClick={(e) => e.stopPropagation()}>
        <header className="terms-modal-head">
          <h2 id="terms-title"><Icon name="lock" size={20} /> Terms of use and data disclaimer</h2>
          <button type="button" className="terms-x" aria-label="Close" onClick={onClose}><Icon name="close" size={18} /></button>
        </header>
        <div className="terms terms-modal-body"><TermsContent /></div>
        <footer className="terms-modal-foot">
          <span className="muted small">Version {TERMS_VERSION} · also on the About page</span>
          <Button type="button" variant="outline" onClick={onClose}>Close</Button>
          {onAccept && <Button type="button" variant="primary" onClick={() => { onAccept(); onClose() }}>I accept</Button>}
        </footer>
      </div>
    </div>
  )
}
