// reading font, bundled with the site (no call to Google Fonts)
import '@fontsource-variable/source-serif-4/opsz.css'
import '@fontsource-variable/source-serif-4/opsz-italic.css'
import React from 'react'
import ReactDOM from 'react-dom/client'
import { BrowserRouter } from 'react-router-dom'
import { Provider } from 'react-redux'
import App from './App'
import { store } from './store'
import { ThemeProvider } from './context/ThemeContext'
import { AuthProvider } from './context/AuthContext'
import { CatalogueProvider } from './context/CatalogueContext'
import './styles/tailwind.css'
import './styles/base.css'
import './styles/layout.css'
import './styles/components.css'
import './styles/pages.css'
import './styles/home.css'

ReactDOM.createRoot(document.getElementById('root')).render(
  <React.StrictMode>
    <Provider store={store}>
    <BrowserRouter basename={import.meta.env.BASE_URL.replace(/\/$/, '')}
                   future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
      <ThemeProvider>
        <AuthProvider>
          <CatalogueProvider>
            <App />
          </CatalogueProvider>
        </AuthProvider>
      </ThemeProvider>
    </BrowserRouter>
    </Provider>
  </React.StrictMode>
)

