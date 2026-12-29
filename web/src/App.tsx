import { useEffect, useState } from 'react'
import { onBusyChange } from './lib/api'
import { AfpAgregadaPage } from './pages/AfpAgregadaPage'
import { AfpConsolidatePage } from './pages/AfpConsolidatePage'
import { AfpAgregadaQueryPage } from './pages/AfpAgregadaQueryPage'
import { AfpRankingPage } from './pages/AfpRankingPage'
import { AfpRentabilidadPage } from './pages/AfpRentabilidadPage'
import { AfpRentDiariaPage } from './pages/AfpRentDiariaPage'
import { AfpQueryPage } from './pages/AfpQueryPage'
import { AnalysisPage } from './pages/AnalysisPage'
import { DividendsPage } from './pages/DividendsPage'
import { DocumentsPage } from './pages/DocumentsPage'
import { EodhdPage } from './pages/EodhdPage'
import { EodhdDownloadPage } from './pages/EodhdDownloadPage'
import { EodhdBulkPage } from './pages/EodhdBulkPage'
import { EodhdFundPage } from './pages/EodhdFundPage'
import { EodhdMercadoPage } from './pages/EodhdMercadoPage'
import { AnalisisMontoPage } from './pages/AnalisisMontoPage'
import { AnalisisSemanalPage } from './pages/AnalisisSemanalPage'
import { AutomatizacionPage } from './pages/AutomatizacionPage'
import { OpcionesPage } from './pages/OpcionesPage'
import { OpcionesRadarPage } from './pages/OpcionesRadarPage'
import { OpcionesIntradiaPage } from './pages/OpcionesIntradiaPage'
import { MercadoVerPage } from './pages/MercadoVerPage'
import { EodhdFundDownloadPage } from './pages/EodhdFundDownloadPage'
import { EodhdFundUpdatesPage } from './pages/EodhdFundUpdatesPage'
import { IntradayCoveragePage } from './pages/IntradayCoveragePage'
import { IntradayQualityPage } from './pages/IntradayQualityPage'
import { IntradayDownloadPage } from './pages/IntradayDownloadPage'
import { IntradayViewPage } from './pages/IntradayViewPage'
import { InvestmentEvolutionPage } from './pages/InvestmentEvolutionPage'
import { ManualEntryPage } from './pages/ManualEntryPage'
import { JobsPage } from './pages/JobsPage'
import { AdjustedPricesPage } from './pages/AdjustedPricesPage'
import { AliasesPage } from './pages/AliasesPage'
import { EndDatesPage } from './pages/EndDatesPage'
import { PriceSourcesPage } from './pages/PriceSourcesPage'
import { ReturnsPage } from './pages/ReturnsPage'
import { PriceOverridesPage } from './pages/PriceOverridesPage'
import { QualityPage } from './pages/QualityPage'
import { PricesPage } from './pages/PricesPage'
import { SafpPage } from './pages/SafpPage'
import { RunPage } from './pages/RunPage'
import { StockPage } from './pages/StockPage'

type Tab = 'run' | 'documents' | 'jobs' | 'analysis' | 'dividends' | 'stocks' | 'evolucion_inversion' | 'carga_manual' | 'safp' | 'prices' | 'prices_adj' | 'quality' | 'aliases' | 'end_dates' | 'returns' | 'price_sources' | 'price_overrides' | 'eodhd' | 'eodhd_descarga' | 'eodhd_dividendos' | 'eodhd_bulk' | 'eodhd_fund_descarga' | 'eodhd_fund_nuevos' | 'eodhd_fund' | 'eodhd_mercado' | 'afp_consolidar' | 'afp_agregada' | 'afp_consultar' | 'afp_agregada_consultar' | 'afp_ranking' | 'afp_rentabilidad' | 'afp_rent_diaria' | 'afp_rent_cierre' | 'afp_rent_diaria_cierre' | 'analisis_monto' | 'analisis_semanal' | 'mercado_ver' | 'intraday_descarga' | 'intraday_cobertura' | 'intraday_ver' | 'intraday_calidad' | 'opc_resumen' | 'opc_cadena' | 'opc_prob' | 'opc_radar' | 'opc_intra' | 'config'

// Cinco filas: dividendos y acciones corporativas; precios SAFP y retornos; datos de EODHD; carteras AFP; análisis.
const TAB_ROWS: { title: string; tabs: { id: Tab; label: string }[] }[] = [
  {
    title: 'Dividendos',
    tabs: [
      { id: 'run', label: 'Run' },
      { id: 'documents', label: 'Documents' },
      { id: 'jobs', label: 'Jobs' },
      { id: 'analysis', label: 'Analysis' },
      { id: 'dividends', label: 'Dividends' },
      { id: 'stocks', label: 'By stock' },
      { id: 'evolucion_inversion', label: 'Evolución inversión' },
      { id: 'carga_manual', label: 'Carga manual' },
    ],
  },
  {
    title: 'Precios',
    tabs: [
      { id: 'safp', label: 'Precios SAFP' },
      { id: 'prices', label: 'Price' },
      { id: 'prices_adj', label: 'Price + CA' },
      { id: 'quality', label: 'Calidad precios' },
      { id: 'price_overrides', label: 'Precios corregidos' },
      { id: 'aliases', label: 'Renombres' },
      { id: 'end_dates', label: 'Términos' },
      { id: 'returns', label: 'Retornos' },
      { id: 'price_sources', label: 'Fuentes de precio' },
    ],
  },
  {
    title: 'EODHD',
    tabs: [
      { id: 'eodhd', label: 'Listas' },
      { id: 'eodhd_descarga', label: 'Descarga precios' },
      { id: 'eodhd_dividendos', label: 'Descarga dividendos' },
      { id: 'eodhd_bulk', label: 'Descarga bulk (por día)' },
      { id: 'eodhd_fund_descarga', label: 'Descarga fundamentales' },
      { id: 'eodhd_fund_nuevos', label: 'Estados nuevos' },
      { id: 'eodhd_fund', label: 'Ver fundamentales' },
    ],
  },
  {
    title: 'Intradía',
    tabs: [
      { id: 'intraday_descarga', label: 'Descarga' },
      { id: 'intraday_cobertura', label: 'Cobertura' },
      { id: 'intraday_ver', label: 'Ver' },
      { id: 'intraday_calidad', label: 'Calidad datos' },
    ],
  },
  {
    title: 'Opciones',
    tabs: [
      { id: 'opc_resumen', label: 'Resumen' },
      { id: 'opc_cadena', label: 'Cadena' },
      { id: 'opc_prob', label: 'Probabilidad' },
      { id: 'opc_radar', label: 'Radar' },
      { id: 'opc_intra', label: 'Intradía' },
    ],
  },
  {
    title: 'Monedas e índices',
    tabs: [
      { id: 'eodhd_mercado', label: 'EODHD' },
      { id: 'mercado_ver', label: 'Visualización' },
    ],
  },
  {
    title: 'AFP',
    tabs: [
      { id: 'afp_consolidar', label: 'CarterasAFP' },
      { id: 'afp_agregada', label: 'ConsolidaAfp' },
      { id: 'afp_consultar', label: 'Consultar' },
      { id: 'afp_agregada_consultar', label: 'Consultar agregada' },
      { id: 'afp_ranking', label: 'Ranking acciones' },
      { id: 'afp_rentabilidad', label: 'Rentabilidad (SAFP)' },
      { id: 'afp_rent_diaria', label: 'Rent. diaria (SAFP)' },
      { id: 'afp_rent_cierre', label: 'Rentabilidad (cierre)' },
      { id: 'afp_rent_diaria_cierre', label: 'Rent. diaria (cierre)' },
    ],
  },
  {
    title: 'Análisis',
    tabs: [
      { id: 'analisis_monto', label: 'Monto transado por sector' },
      { id: 'analisis_semanal', label: 'Señal semanal por sector' },
    ],
  },
]

/** true si hay peticiones al backend en curso hace más de 250 ms (evita parpadeo en respuestas rápidas). */
function useBusy(): boolean {
  const [busy, setBusy] = useState(false)
  useEffect(() => {
    let timer: ReturnType<typeof setTimeout> | undefined
    const off = onBusyChange((n) => {
      clearTimeout(timer)
      if (n > 0) timer = setTimeout(() => setBusy(true), 250)
      else setBusy(false)
    })
    return () => { off(); clearTimeout(timer) }
  }, [])
  useEffect(() => {
    document.body.classList.toggle('busy', busy)
  }, [busy])
  return busy
}

function App() {
  const busy = useBusy()
  const [tab, setTab] = useState<Tab>('run')
  const [focusNemo, setFocusNemo] = useState<string | undefined>()
  const [intradayView, setIntradayView] = useState<{ code: string; interval: string } | null>(null)

  const [optSymbol, setOptSymbol] = useState('SPY')

  return (
    <>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline' }}>
        <h1>mdhub</h1>
        <button className={tab === 'config' ? 'active' : ''} onClick={() => setTab('config')}
          title="Descargas automáticas de EODHD">⚙ Configuración</button>
      </div>
      {busy && <div className="busy-indicator" title="Esperando respuesta del servidor"><span className="spinner" /> cargando…</div>}
      <nav className="tabs">
        {TAB_ROWS.map((row) => (
          <div key={row.title} className="tab-row">
            <span className="tab-row-title">{row.title}</span>
            {row.tabs.map((t) => (
              <button key={t.id} className={tab === t.id ? 'active' : ''} onClick={() => setTab(t.id)}>
                {t.label}
              </button>
            ))}
          </div>
        ))}
      </nav>

      {tab === 'run' && <RunPage />}
      {tab === 'config' && <AutomatizacionPage />}
      {(tab === 'opc_resumen' || tab === 'opc_cadena' || tab === 'opc_prob') && (
        <OpcionesPage view={tab === 'opc_resumen' ? 'resumen' : tab === 'opc_cadena' ? 'cadena' : 'prob'} symbol={optSymbol}
          onOpen={(s) => { setOptSymbol(s); setTab('opc_cadena') }} />
      )}
      {tab === 'opc_radar' && <OpcionesRadarPage />}
      {tab === 'opc_intra' && <OpcionesIntradiaPage />}
      {tab === 'eodhd' && <EodhdPage />}
      {tab === 'eodhd_descarga' && <EodhdDownloadPage key="eod" kind="eod" />}
      {tab === 'eodhd_dividendos' && <EodhdDownloadPage key="div" kind="div" />}
      {tab === 'eodhd_bulk' && <EodhdBulkPage />}
      {tab === 'eodhd_fund_descarga' && <EodhdFundDownloadPage />}
      {tab === 'eodhd_fund_nuevos' && <EodhdFundUpdatesPage />}
      {tab === 'intraday_descarga' && <IntradayDownloadPage />}
      {tab === 'intraday_cobertura' && <IntradayCoveragePage onView={(code, iv) => { setIntradayView({ code, interval: iv }); setTab('intraday_ver') }} />}
      {tab === 'intraday_ver' && <IntradayViewPage initial={intradayView} />}
      {tab === 'intraday_calidad' && <IntradayQualityPage onView={(code, iv) => { setIntradayView({ code, interval: iv }); setTab('intraday_ver') }} />}
      {tab === 'eodhd_fund' && <EodhdFundPage />}
      {tab === 'eodhd_mercado' && <EodhdMercadoPage onVer={(k) => { localStorage.setItem('mdhub.mercado.ver', k); setTab('mercado_ver') }} />}
      {tab === 'mercado_ver' && <MercadoVerPage />}
      {tab === 'analisis_monto' && <AnalisisMontoPage />}
      {tab === 'analisis_semanal' && <AnalisisSemanalPage />}
      {tab === 'documents' && <DocumentsPage />}
      {tab === 'jobs' && <JobsPage />}
      {tab === 'afp_consolidar' && <AfpConsolidatePage />}
      {tab === 'afp_agregada' && <AfpAgregadaPage />}
      {tab === 'afp_consultar' && <AfpQueryPage />}
      {tab === 'afp_agregada_consultar' && <AfpAgregadaQueryPage />}
      {tab === 'afp_ranking' && <AfpRankingPage />}
      {tab === 'afp_rentabilidad' && <AfpRentabilidadPage key="safp" fuente="safp" />}
      {tab === 'afp_rent_diaria' && <AfpRentDiariaPage key="safp" fuente="safp" />}
      {tab === 'afp_rent_cierre' && <AfpRentabilidadPage key="cierre" fuente="cierre" />}
      {tab === 'afp_rent_diaria_cierre' && <AfpRentDiariaPage key="cierre" fuente="cierre" />}
      {tab === 'analysis' && <AnalysisPage />}
      {tab === 'dividends' && <DividendsPage />}
      {tab === 'stocks' && <StockPage />}
      {tab === 'evolucion_inversion' && <InvestmentEvolutionPage />}
      {tab === 'carga_manual' && <ManualEntryPage />}
      {tab === 'safp' && <SafpPage />}
      {tab === 'prices' && <PricesPage />}
      {tab === 'prices_adj' && <AdjustedPricesPage key={focusNemo} nemo={focusNemo} />}
      {tab === 'quality' && (
        <QualityPage
          onOpen={(n) => {
            setFocusNemo(n)
            setTab('prices_adj')
          }}
        />
      )}
      {tab === 'aliases' && (
        <AliasesPage
          onOpen={(n) => {
            setFocusNemo(n)
            setTab('prices_adj')
          }}
        />
      )}
      {tab === 'price_overrides' && (
        <PriceOverridesPage
          onOpen={(n) => {
            setFocusNemo(n)
            setTab('prices_adj')
          }}
        />
      )}
      {tab === 'price_sources' && <PriceSourcesPage />}
      {tab === 'returns' && (
        <ReturnsPage
          onOpen={(n) => {
            setFocusNemo(n)
            setTab('prices_adj')
          }}
        />
      )}
      {tab === 'end_dates' && (
        <EndDatesPage
          onOpen={(n) => {
            setFocusNemo(n)
            setTab('prices_adj')
          }}
        />
      )}
    </>
  )
}

export default App
