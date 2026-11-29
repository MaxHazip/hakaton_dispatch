import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter } from 'react-router-dom'
import { MockApp } from './App'
import { App } from './IntegratedApp'
import './styles.css'

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <BrowserRouter>
      {import.meta.env.VITE_DEMO_MOCK === '1' ? <MockApp /> : <App />}
    </BrowserRouter>
  </StrictMode>,
)
