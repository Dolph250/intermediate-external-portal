import { Route, Routes, useLocation, useNavigationType } from 'react-router-dom'
import { Suspense, lazy, useEffect, useRef } from 'react'
import { SkelDetail, SkelPage } from './components/Skeleton'
import Header from './components/Header'
import Footer from './components/Footer'
import ProtectedRoute from './components/ProtectedRoute'
import { useCatalogue } from './context/CatalogueContext'
import HomePage from './pages/HomePage'
// the assistant (with its map and charts) loads after the page, in its own file
const ChatWidget = lazy(() => import('./components/ChatWidget'))
const DatasetsPage = lazy(() => import('./pages/DatasetsPage'))
const DatasetDetailPage = lazy(() => import('./pages/DatasetDetailPage'))
const AboutPage = lazy(() => import('./pages/AboutPage'))
const SignInPage = lazy(() => import('./pages/SignInPage'))
const SignUpPage = lazy(() => import('./pages/SignUpPage'))
const ProfilePage = lazy(() => import('./pages/ProfilePage'))
const NotFoundPage = lazy(() => import('./pages/NotFoundPage'))
const NotebookPage = lazy(() => import('./pages/NotebookPage'))
const ForgotPasswordPage = lazy(() => import('./pages/ForgotPasswordPage'))
const ResetPasswordPage = lazy(() => import('./pages/ResetPasswordPage'))

// Where each page was scrolled to, per history entry: Back (browser or the page's own button) returns
// to the same place, e.g. the "View the whole catalogue" section of the home page, not to the top.
// A new page opens at the top (or at its #anchor); filter changes on the same page keep the position.
const SCROLL_KEY = 'gdp.scroll'
const readScroll = (): Record<string, number> => { try { return JSON.parse(sessionStorage.getItem(SCROLL_KEY) || '{}') } catch { return {} } }
function useScrollMemory(key: string, pathname: string, hash: string, navType: string) {
  const prevPath = useRef(pathname)
  useEffect(() => { try { window.history.scrollRestoration = 'manual' } catch { /* old browser */ } }, [])
  useEffect(() => {                                    // remember this entry's position while it is shown
    let last = window.scrollY
    let t: any
    const write = () => {
      const all = readScroll(); all[key] = last
      const keys = Object.keys(all); if (keys.length > 60) delete all[keys[0]]
      try { sessionStorage.setItem(SCROLL_KEY, JSON.stringify(all)) } catch { /* private window */ }
    }
    const onScroll = () => { last = window.scrollY; clearTimeout(t); t = setTimeout(write, 150) }
    window.addEventListener('scroll', onScroll, { passive: true })
    // leaving this entry: keep the last position seen on it (the next page has not scrolled it yet)
    return () => { clearTimeout(t); write(); window.removeEventListener('scroll', onScroll) }
  }, [key])
  useEffect(() => {
    const samePage = prevPath.current === pathname
    prevPath.current = pathname
    const y = readScroll()[key]
    if (navType === 'POP' && y != null) {              // Back / Forward: wait until the page is tall enough
      let tries = 0
      const go = () => {
        if (document.documentElement.scrollHeight - window.innerHeight >= y - 4 || tries > 60) window.scrollTo(0, y)
        else { tries += 1; setTimeout(go, 50) }
      }
      go()
      return
    }
    if (hash) {                                        // a link to a section: #about-portal, #terms...
      setTimeout(() => document.getElementById(hash.slice(1))?.scrollIntoView({ behavior: 'smooth' }), 120)
      return
    }
    if (!samePage) window.scrollTo(0, 0)
  }, [key]) // eslint-disable-line react-hooks/exhaustive-deps
}

export default function App() {
  const { themeCounts } = useCatalogue()
  const loc = useLocation()
  const { pathname } = loc
  const navType = useNavigationType()
  const bare = ['/signin', '/signup', '/forgot-password', '/reset-password'].includes(pathname)
  useScrollMemory(loc.key, pathname, loc.hash, navType)

  return (
    <>
      {!bare && <Header themeCounts={themeCounts} />}
      <main className={bare ? '' : 'site-main'}>
        <Suspense fallback={pathname.startsWith('/datasets/') ? <SkelDetail /> : <SkelPage />}>
        <Routes>
          <Route path="/" element={<HomePage />} />
          <Route path="/datasets" element={<DatasetsPage />} />
          <Route path="/datasets/:fqn" element={<DatasetDetailPage />} />
          <Route path="/about" element={<AboutPage />} />
          <Route path="/signin" element={<SignInPage />} />
          <Route path="/signup" element={<SignUpPage />} />
          <Route path="/forgot-password" element={<ForgotPasswordPage />} />
          <Route path="/reset-password" element={<ResetPasswordPage />} />
          <Route path="/profile" element={<ProtectedRoute><ProfilePage /></ProtectedRoute>} />
          <Route path="/datasets/:fqn/notebook" element={<NotebookPage />} />
          <Route path="*" element={<NotFoundPage />} />
        </Routes>
        </Suspense>
      </main>
      {!bare && <Footer />}
      {!bare && <Suspense fallback={null}><ChatWidget /></Suspense>}
    </>
  )
}
