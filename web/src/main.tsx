import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'
import App from './App.tsx'
import MacroApp from './macro/MacroApp.tsx'

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    {location.pathname.startsWith('/macro') ? <MacroApp /> : <App />}
  </StrictMode>,
)
