import { useEffect, useId, useRef, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import Icon from '../Icon'

// The portal's pop-up window: dark backdrop, blue header bar (icon, title, close), then the content.
// Closes on Esc, on the close button and on a click outside the window.
//   <Modal icon="send" title="Request data" sub="Short explanation" onClose={close}>…</Modal>
//   subtitle: a small line under the title, inside the header (e.g. "API token · valid until …")
//   sub:      an explanation paragraph under the header
//   lockScroll: stop the page behind from scrolling while it is open
export interface ModalProps {
  icon: string
  title: string
  onClose: () => void
  children?: ReactNode
  subtitle?: ReactNode
  sub?: ReactNode
  className?: string
  iconSize?: number
  lockScroll?: boolean
  /** show the full title on hover (for titles that may be cut with …) */
  titleTooltip?: boolean
}

export default function Modal({ icon, title, onClose, children, subtitle, sub, className = '', iconSize = 17,
  lockScroll = false, titleTooltip = false }: ModalProps) {
  const titleId = useId()
  // the latest onClose, so the Esc listener is added once and never calls an old one
  const close = useRef(onClose)
  close.current = onClose
  useEffect(() => {
    const esc = (e: KeyboardEvent) => { if (e.key === 'Escape') close.current() }
    document.addEventListener('keydown', esc)
    const prev = document.body.style.overflow
    if (lockScroll) document.body.style.overflow = 'hidden'
    return () => { document.removeEventListener('keydown', esc); if (lockScroll) document.body.style.overflow = prev }
  }, [lockScroll])

  const heading = <h2 id={titleId} title={titleTooltip ? title : undefined}>{title}</h2>
  return createPortal(
    <div className="modal-backdrop" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose() }}>
      <div className={`modal ${className}`.trim()} role="dialog" aria-modal="true" aria-labelledby={titleId}>
        <header className="modal-head">
          <span className="modal-icon"><Icon name={icon} size={iconSize} /></span>
          {subtitle ? <div>{heading}<p className="muted">{subtitle}</p></div> : heading}
          <button type="button" className="modal-close" onClick={onClose} aria-label="Close"><Icon name="close" size={18} /></button>
        </header>
        {sub && <p className="modal-sub muted">{sub}</p>}
        {children}
      </div>
    </div>,
    document.body,
  )
}
