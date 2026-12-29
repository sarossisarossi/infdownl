import { useState } from 'react'
import './macro.css'
import MacroDashboard from './MacroDashboard'
import MacroResearch from './MacroResearch'

type MTab = 'dash' | 'research'

export default function MacroApp() {
  const [tab, setTab] = useState<MTab>('dash')
  const [focus, setFocus] = useState<string | undefined>()
  return (
    <div className="mc-root">
      <div className="mc-head">
        <h1>MACROECONOMIC INTELLIGENCE</h1>
        <a href="/">← mdhub</a>
      </div>
      <nav className="tabs">
        <div className="tab-row">
          <button className={tab === 'dash' ? 'active' : ''} onClick={() => setTab('dash')}>Macro dashboard</button>
          <button className={tab === 'research' ? 'active' : ''} onClick={() => setTab('research')}>Research dashboard</button>
        </div>
      </nav>
      {tab === 'dash' && <MacroDashboard onOpen={(c) => { setFocus(c); setTab('research') }} />}
      {tab === 'research' && <MacroResearch initial={focus} />}
      <p className="mc-note">Fuente principal: FRED/ALFRED (St. Louis Fed); mercado: EODHD y Yahoo. Análisis descriptivo; no es una recomendación de inversión.</p>
    </div>
  )
}
