import { useEffect, useState } from 'react'
import { api, type Document, type DocumentStatus } from '../lib/api'
import { StatusBadge } from '../lib/StatusBadge'

const STATUSES: DocumentStatus[] = ['downloaded', 'extracted', 'loaded', 'error']

export function DocumentsPage() {
  const [docs, setDocs] = useState<Document[]>([])
  const [statusFilter, setStatusFilter] = useState<DocumentStatus | ''>('')
  const [loading, setLoading] = useState(false)
  const [reprocessingId, setReprocessingId] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)

  async function load() {
    setLoading(true)
    setError(null)
    try {
      const result = await api.listDocuments(statusFilter ? { status: statusFilter } : {})
      setDocs(result)
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    load()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [statusFilter])

  async function reprocess(id: string) {
    setReprocessingId(id)
    try {
      const updated = await api.reprocessDocument(id)
      setDocs((prev) => prev.map((d) => (d.id === id ? updated : d)))
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setReprocessingId(null)
    }
  }

  return (
    <section>
      <h2>Documents</h2>
      <form className="inline" onSubmit={(e) => e.preventDefault()}>
        <label>
          Status
          <select value={statusFilter} onChange={(e) => setStatusFilter(e.target.value as DocumentStatus | '')}>
            <option value="">all</option>
            {STATUSES.map((s) => (
              <option key={s} value={s}>
                {s}
              </option>
            ))}
          </select>
        </label>
        <button type="button" className="secondary" onClick={load} disabled={loading}>
          {loading ? 'refreshing…' : 'refresh'}
        </button>
      </form>

      {error && <p className="error-text">{error}</p>}

      <table>
        <thead>
          <tr>
            <th>Business date</th>
            <th>Source</th>
            <th>File</th>
            <th>Status</th>
            <th>Error</th>
            <th></th>
          </tr>
        </thead>
        <tbody>
          {docs.map((d) => (
            <tr key={d.id}>
              <td>{d.business_date ?? <span className="muted">—</span>}</td>
              <td>{d.source}</td>
              <td>{d.file_path.split('/').pop()}</td>
              <td>
                <StatusBadge status={d.status} />
              </td>
              <td className="error-text">{d.error_detail ?? ''}</td>
              <td>
                <button className="secondary" disabled={reprocessingId === d.id} onClick={() => reprocess(d.id)}>
                  {reprocessingId === d.id ? 'reprocessing…' : 'reprocess'}
                </button>
              </td>
            </tr>
          ))}
          {docs.length === 0 && !loading && (
            <tr>
              <td colSpan={6} className="muted">
                no documents
              </td>
            </tr>
          )}
        </tbody>
      </table>
    </section>
  )
}
