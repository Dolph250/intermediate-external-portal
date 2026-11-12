import { useEffect } from 'react'

// Scroll animations for the landing page (in the spirit of luxury editorial sites): every element
// with data-reveal fades and rises into place the first time it scrolls into view; data-reveal="zoom"
// lets a photo settle from a slight zoom. The hero photo drifts slower than the page (parallax).
// Nothing moves for visitors who ask for reduced motion.
export default function useReveal(deps: any[] = []) {
  useEffect(() => {
    const still = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
    const els = Array.from(document.querySelectorAll<HTMLElement>('[data-reveal]:not(.is-in)'))
    if (still || !('IntersectionObserver' in window)) { els.forEach((e) => e.classList.add('is-in')); return }
    const io = new IntersectionObserver((entries) => {
      entries.forEach((en) => {
        if (en.isIntersecting) { en.target.classList.add('is-in'); io.unobserve(en.target) }
      })
    }, { rootMargin: '0px 0px -8% 0px', threshold: 0.12 })
    els.forEach((e) => io.observe(e))

    let raf = 0
    const para = () => {
      raf = 0
      const y = window.scrollY
      document.querySelectorAll<HTMLElement>('[data-parallax]').forEach((e) => {
        const k = Number(e.dataset.parallax) || 0.3
        e.style.transform = `translate3d(0, ${Math.round(y * k)}px, 0)`
      })
    }
    const onScroll = () => { if (!raf) raf = requestAnimationFrame(para) }
    window.addEventListener('scroll', onScroll, { passive: true })
    para()
    return () => { io.disconnect(); window.removeEventListener('scroll', onScroll); cancelAnimationFrame(raf) }
  }, deps) // eslint-disable-line react-hooks/exhaustive-deps
}
