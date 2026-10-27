import { Route, Routes, useLocation } from 'react-router-dom'
import { useEffect } from 'react'
import Header from './components/Header'
import Footer from './components/Footer'
import ChatWidget from './components/ChatWidget'
import ProtectedRoute from './components/ProtectedRoute'
import { useCatalogue } from './context/CatalogueContext'
import HomePage from './pages/HomePage'
import DatasetsPage from './pages/DatasetsPage'
import DatasetDetailPage from './pages/DatasetDetailPage'
import AboutPage from './pages/AboutPage'
import SignInPage from './pages/SignInPage'
import SignUpPage from './pages/SignUpPage'
import ProfilePage from './pages/ProfilePage'
import NotFoundPage from './pages/NotFoundPage'
import NotebookPage from './pages/NotebookPage'
import ForgotPasswordPage from './pages/ForgotPasswordPage'
import ResetPasswordPage from './pages/ResetPasswordPage'

export default function App() {
  const { themeCounts } = useCatalogue()
  const { pathname } = useLocation()
  const bare = ['/signin', '/signup', '/forgot-password', '/reset-password'].includes(pathname)
  useEffect(() => { if (!pathname.startsWith('/datasets/')) window.scrollTo(0, 0) }, [pathname])

  return (
    <>
      {!bare && <Header themeCounts={themeCounts} />}
      <main className={bare ? '' : 'site-main'}>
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
      </main>
      {!bare && <Footer />}
      <ChatWidget />
    </>
  )
}
