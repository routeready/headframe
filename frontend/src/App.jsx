import { NavLink, Route, Routes } from 'react-router-dom'
import { useEffect, useState } from 'react'
import { api } from './api'
import Dashboard from './pages/Dashboard'
import Company from './pages/Company'
import Portfolio from './pages/Portfolio'
import Alerts from './pages/Alerts'
import Review from './pages/Review'
import System from './pages/System'

const NAV = [
  ['/', 'Dashboard'],
  ['/portfolio', 'Portfolio'],
  ['/alerts', 'Alerts'],
  ['/review', 'Review'],
  ['/system', 'System'],
]

export default function App() {
  const [nickelStale, setNickelStale] = useState(false)
  useEffect(() => {
    api
      .get('/api/system')
      .then((s) => setNickelStale(Boolean(s.metals?.nickel?.stale)))
      .catch(() => {})
  }, [])

  return (
    <div className="min-h-screen">
      {nickelStale && (
        <div className="bg-amber-flag/20 border-b border-amber-flag text-amber-flag text-sm px-4 py-1.5">
          ⚠ Nickel price is stale or missing — enter it manually on the System page.
          Stale nickel quietly corrupts CuEq math.
        </div>
      )}
      <header className="border-b border-bone/10 px-4 py-3 flex items-baseline gap-8 flex-wrap">
        <h1 className="font-display text-xl tracking-tight text-assay-gold">HEADFRAME</h1>
        <nav className="flex gap-4 text-sm">
          {NAV.map(([to, label]) => (
            <NavLink
              key={to}
              to={to}
              end={to === '/'}
              className={({ isActive }) =>
                isActive ? 'text-assay-gold' : 'text-bone/60 hover:text-bone'
              }
            >
              {label}
            </NavLink>
          ))}
        </nav>
      </header>
      <main className="p-4 max-w-7xl mx-auto">
        <Routes>
          <Route path="/" element={<Dashboard />} />
          <Route path="/c/:ticker" element={<Company />} />
          <Route path="/portfolio" element={<Portfolio />} />
          <Route path="/alerts" element={<Alerts />} />
          <Route path="/review" element={<Review />} />
          <Route path="/system" element={<System />} />
        </Routes>
      </main>
    </div>
  )
}
