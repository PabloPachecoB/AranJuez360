import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter } from 'react-router-dom'
import './index.css'
import App from './App.tsx'
import PantallaMantenimiento from './components/PantallaMantenimiento'

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <BrowserRouter>
      <App />
      <PantallaMantenimiento />
    </BrowserRouter>
  </StrictMode>,
)
