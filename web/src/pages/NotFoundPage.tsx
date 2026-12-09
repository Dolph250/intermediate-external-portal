import { Link } from 'react-router-dom'
import { buttonClass } from '../components/ui/Button'
export default function NotFoundPage() {
  return (
    <div className="container page notfound">
      <h1>Page not found</h1>
      <p className="muted">The page you were looking for doesn't exist or has moved.</p>
      <Link to="/" className={buttonClass({ variant: 'primary' })}>Go to the home page</Link>
    </div>
  )
}
