import { Navigate, useLocation } from 'react-router-dom'
import { useAuth } from '../context/AuthContext'
import { SkelLines } from './Skeleton'

export default function ProtectedRoute({ children }: { children?: any }) {
  const { user, ready } = useAuth()
  const location = useLocation()
  if (!ready) return <div className="container page"><SkelLines n={6} /></div>
  if (!user) return <Navigate to={`/signin?next=${encodeURIComponent(location.pathname + location.search)}`} replace />
  return children
}
