import { useState } from 'react'
import { copyText } from '../services/format'
import Icon from './Icon'
import { countShare } from '../services/api'

// Share a dataset page. Every share is counted (Shares figure on the page).
export default function ShareButtons({ fqn, title, onShared }) {
  const [copied, setCopied] = useState(false)
  const url = window.location.href
  const text = `${title} - Rwanda Space Agency Geospatial Data Portal`
  const links = {
    linkedin: `https://www.linkedin.com/sharing/share-offsite/?url=${encodeURIComponent(url)}`,
    x: `https://twitter.com/intent/tweet?url=${encodeURIComponent(url)}&text=${encodeURIComponent(text)}`,
    facebook: `https://www.facebook.com/sharer/sharer.php?u=${encodeURIComponent(url)}`,
    whatsapp: `https://wa.me/?text=${encodeURIComponent(`${text} ${url}`)}`,
    email: `mailto:?subject=${encodeURIComponent(text)}&body=${encodeURIComponent(url)}`,
  }
  const track = (platform) => countShare(fqn, platform).then((r) => onShared?.(r.shares)).catch(() => {})
  const copy = () => {
    copyText(url); setCopied(true); track('copy'); setTimeout(() => setCopied(false), 1800)
  }
  return (
    <div className="share">
      <span className="share-label"><Icon name="share" size={15} /> Share</span>
      <a className="share-btn linkedin" href={links.linkedin} target="_blank" rel="noreferrer" onClick={() => track('linkedin')} aria-label="Share on LinkedIn"><Icon name="linkedin" size={18} /></a>
      <a className="share-btn x" href={links.x} target="_blank" rel="noreferrer" onClick={() => track('x')} aria-label="Share on X"><Icon name="x" size={18} /></a>
      <a className="share-btn facebook" href={links.facebook} target="_blank" rel="noreferrer" onClick={() => track('facebook')} aria-label="Share on Facebook"><Icon name="facebook" size={18} /></a>
      <a className="share-btn whatsapp" href={links.whatsapp} target="_blank" rel="noreferrer" onClick={() => track('whatsapp')} aria-label="Share on WhatsApp"><Icon name="whatsapp" size={18} /></a>
      <a className="share-btn email" href={links.email} onClick={() => track('email')} aria-label="Share by email"><Icon name="mail" size={15} /></a>
      <button type="button" className="share-btn copy" onClick={copy} aria-label="Copy link">
        <Icon name={copied ? 'check' : 'copy'} size={15} /></button>
    </div>
  )
}
