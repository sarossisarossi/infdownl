import { useState } from 'react'
import { AnalysisPage } from './pages/AnalysisPage'
import { DividendsPage } from './pages/DividendsPage'
import { DocumentsPage } from './pages/DocumentsPage'
import { JobsPage } from './pages/JobsPage'
import { RunPage } from './pages/RunPage'

type Tab = 'run' | 'documents' | 'jobs' | 'analysis' | 'dividends'

const TABS: { id: Tab; label: string }[] = [
  { id: 'run', label: 'Run' },
  { id: 'documents', label: 'Documents' },
  { id: 'jobs', label: 'Jobs' },
  { id: 'analysis', label: 'Analysis' },
  { id: 'dividends', label: 'Dividends' },
]

function App() {
  const [tab, setTab] = useState<Tab>('run')

  return (
    <>
      <h1>mdhub</h1>
      <nav className="tabs">
        {TABS.map((t) => (
          <button key={t.id} className={tab === t.id ? 'active' : ''} onClick={() => setTab(t.id)}>
            {t.label}
          </button>
        ))}
      </nav>

      {tab === 'run' && <RunPage />}
      {tab === 'documents' && <DocumentsPage />}
      {tab === 'jobs' && <JobsPage />}
      {tab === 'analysis' && <AnalysisPage />}
      {tab === 'dividends' && <DividendsPage />}
    </>
  )
}

export default App
