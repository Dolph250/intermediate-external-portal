import { Route, Routes, useLocation } from 'react-router-dom'
import { Suspense, lazy, useEffect } from 'react'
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

export default function App() {
  const { themeCounts } = useCatalogue()
  const { pathname } = useLocation()
  const bare = ['/signin', '/signup', '/forgot-password', '/reset-password'].includes(pathname)
  useEffect(() => { if (!pathname.startsWith('/datasets/')) window.scrollTo(0, 0) }, [pathname])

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
