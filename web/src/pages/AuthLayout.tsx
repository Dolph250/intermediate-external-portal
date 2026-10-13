import { useEffect, useRef } from 'react'
import BrandMark from '../components/BrandMark'
import Icon from '../components/Icon'

// RSA "Rwanda's Geo-Hub" video shown behind the blue panel, muted and looping.
// Only the clips below are played, back to back; everything in between is skipped.
// Times are in seconds: [start, end]. Edit this list to change the cut.
const VIDEO_ID = 'pX1auHolr2s'
const CLIPS = [
  [0, 28], [32, 48], [52, 54], [60, 66], [70, 73], [91, 95], [100, 108], [115, 142],
]

// Load the YouTube IFrame API once for the whole app.
let ytApi
function loadYouTubeApi() {
  if (window.YT?.Player) return Promise.resolve(window.YT)
  if (!ytApi) {
    ytApi = new Promise((resolve) => {
      const prev = window.onYouTubeIframeAPIReady
      window.onYouTubeIframeAPIReady = () => { prev?.(); resolve(window.YT) }
      const s = document.createElement('script')
      s.src = 'https://www.youtube.com/iframe_api'
      document.head.appendChild(s)
    })
  }
  return ytApi
}

// Where the player should be at time t: stay if inside a clip, otherwise jump
// to the next clip's start (or back to the first clip after the last one).
function nextPosition(t) {
  for (const [start, end] of CLIPS) {
    if (t < start - 0.3) return start
    if (t < end) return null
  }
  return CLIPS[0][0]
}

function ClipPlayer() {
  const host = useRef(null)
  useEffect(() => {
    let player, timer, gone = false
    loadYouTubeApi().then((YT) => {
      if (gone || !host.current) return
      player = new YT.Player(host.current, {
        videoId: VIDEO_ID,
        host: 'https://www.youtube-nocookie.com',
        playerVars: { autoplay: 1, mute: 1, controls: 0, disablekb: 1, modestbranding: 1, rel: 0,
          playsinline: 1, iv_load_policy: 3, fs: 0, cc_load_policy: 0, start: CLIPS[0][0] },
        events: {
          onReady: (e) => {
            e.target.mute(); e.target.playVideo()
            timer = setInterval(() => {
              const t = player.getCurrentTime?.()
              if (t == null) return
              const to = nextPosition(t)
              if (to != null) player.seekTo(to, true)
            }, 200)
          },
          onStateChange: (e) => { if (e.data === YT.PlayerState.ENDED) { player.seekTo(CLIPS[0][0], true); player.playVideo() } },
        },
      })
    })
    return () => { gone = true; clearInterval(timer); player?.destroy?.() }
  }, [])
  return <div ref={host} />
}

// Two-column sign-in / sign-up layout (blue RSA panel over a video + form card).
export default function AuthLayout({ title, subtitle, children }: { title?: any; subtitle?: any; children?: any }) {
  return (
    <div className="auth-page">
      <aside className="auth-side">
        <div className="auth-video" aria-hidden="true">
          <ClipPlayer />
        </div>
        <div className="auth-side-inner">
          <BrandMark light />
          <div className="auth-glass">
            <span className="auth-kicker">Explore · Connect · Understand</span>
            <h2>Trusted geospatial data for Rwanda</h2>
            <p className="auth-lead">Infrastructure, boundaries, transport, water and services, documented by the
              Rwanda Space Agency and ready for your research, planning or product.</p>
            <ul className="auth-points">
              <li><span><Icon name="search" size={16} /></span>Search and preview every published dataset</li>
              <li><span><Icon name="check" size={16} /></span>Request access in a minute; get an email when approved</li>
              <li><span><Icon name="download" size={16} /></span>Use your token from Python, R, Jupyter or Excel</li>
            </ul>
          </div>
          <p className="auth-foot">© Rwanda Space Agency · GeoHub</p>
        </div>
      </aside>
      <section className="auth-main">
        <div className="auth-card">
          <h1>{title}</h1>
          {subtitle && <p className="muted">{subtitle}</p>}
          {children}
        </div>
      </section>
    </div>
  )
}
