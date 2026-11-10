import { useEffect, useRef, useState } from 'react'
import { fmtNumber } from '../services/format'

// A number that counts up once when it first scrolls into view (skipped for reduced motion).
export default function CountUp({ value, ms = 1100 }: { value: any; ms?: number }) {
  const target = Number(value)
  const [shown, setShown] = useState<number | null>(null)
  const el = useRef<HTMLSpanElement>(null)
  useEffect(() => {
    if (!Number.isFinite(target)) return
    const still = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
    if (still || !('IntersectionObserver' in window)) { setShown(target); return }
    let raf = 0
    const run = () => {
      const t0 = performance.now()
      const step = (t: number) => {
        const k = Math.min(1, (t - t0) / ms)
        setShown(Math.round(target * (1 - Math.pow(1 - k, 3))))
        if (k < 1) raf = requestAnimationFrame(step)
      }
      raf = requestAnimationFrame(step)
    }
    const io = new IntersectionObserver(([e]) => { if (e.isIntersecting) { io.disconnect(); run() } }, { threshold: .4 })
    if (el.current) io.observe(el.current)
    return () => { io.disconnect(); cancelAnimationFrame(raf) }
  }, [target, ms])
  return <span ref={el}>{Number.isFinite(target) ? fmtNumber(shown ?? 0) : fmtNumber(value)}</span>
}
