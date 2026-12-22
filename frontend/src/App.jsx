import React, { useEffect, useState } from 'react';
import { BrowserRouter, Routes, Route, Link, useLocation, Navigate } from 'react-router-dom';
import Sidebar from './components/Sidebar';
import Topbar from './components/Topbar';
import { getCompanies, seedDemo } from './services/api';
import Overview from './pages/Overview';
import Shipments from './pages/Shipments';
import Demand from './pages/Demand';
import Inventory from './pages/Inventory';
import Products from './pages/Products';
import Replenishment from './pages/Replenishment';
import Suppliers from './pages/Suppliers';
import Anomalies from './pages/Anomalies';
import Simulator from './pages/Simulator';
import WhatIfLab from './pages/WhatIfLab';
import Recommendations from './pages/Recommendations';
import Insights from './pages/Insights';
import Models from './pages/Models';
import Data from './pages/Data';
import TransporterPortal from './pages/TransporterPortal';
import Login from './pages/Login';
import Register from './pages/Register';
import ProtectedRoute from './components/ProtectedRoute';
import { AuthProvider, useAuth } from './auth/AuthContext';

/* ── Brand Logo SVG Mark ─────────────────────────────────────── */
function BrandMark() {
  return (
    <div className="brand-logo" style={{ width: 40, height: 40, borderRadius: 10, margin: '0 auto 16px' }}>
      <svg style={{ position: 'relative', zIndex: 1, width: 20, height: 20 }} viewBox="0 0 14 14" fill="none">
        <path d="M7 1L12 4v6l-5 3L2 10V4l5-3z" stroke="#040810" strokeWidth="1.5" strokeLinejoin="round" fill="none"/>
        <path d="M7 5l3 1.75v3.5L7 12l-3-1.75V6.75L7 5z" fill="#040810" opacity="0.6"/>
      </svg>
    </div>
  );
}

function MainApp() {
  const { user, isAuthenticated } = useAuth();
  const location = useLocation();
  const [companies, setCompanies] = useState([]);
  const [id, setId] = useState(Number(localStorage.getItem('supplyiq_company') || 0));
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState('');

  const isAuthPage = location.pathname === '/login' || location.pathname === '/register';

  const load = () => {
    // Only load companies if user is authenticated; clear stale tenant state on logout
    if (!isAuthenticated) {
      setCompanies([]);
      setId(0);
      setErr('');
      setLoading(false);
      return;
    }

    // Transporter users do not need or belong to global company lists
    if (user?.role === 'transporter' || user?.participant_role === 'transporter') {
      setLoading(false);
      return;
    }

    getCompanies()
      .then(x => {
        setCompanies(x);

        // Use user's company_id as preference if available, else fallback to local storage / first company
        let defaultCompanyId = user?.company_id || id;
        if (!defaultCompanyId && x[0]) defaultCompanyId = x[0].id;

        // Enforce the user's company_id if they are not superuser
        if (user && !user.is_superuser && user.company_id) {
          defaultCompanyId = user.company_id;
        }

        setId(defaultCompanyId);
        localStorage.setItem('supplyiq_company', defaultCompanyId);
      })
      .catch(e => setErr(e.response?.data?.detail || e.message))
      .finally(() => setLoading(false));
  };

  useEffect(() => {
    load();
  }, [isAuthenticated, user]);

  const seed = () => {
    setLoading(true);
    seedDemo()
      .then(load)
      .catch(e => {
        setErr(e.response?.data?.detail || e.message);
        setLoading(false);
      });
  };

  const changeCompany = async x => {
    // Prevent changing company if not superuser
    if (user && !user.is_superuser && user.company_id !== x) {
      return;
    }
    setId(x);
    localStorage.setItem('supplyiq_company', x);
    // If the company isn't in our list (e.g. newly created from CSV), reload companies
    if (!companies.find(c => c.id === x)) {
      try {
        const updated = await getCompanies();
        setCompanies(updated);
      } catch(e) {}
    }
  };

  if (loading) return (
    <div className="boot">
      <BrandMark />
      <h2>SupplyIQ</h2>
      <p>Starting intelligence layer…</p>
      <div className="spinner" style={{ marginTop: 8 }} aria-hidden="true" />
    </div>
  );

  if (isAuthenticated && !companies.length && user?.role !== 'transporter') return (
    <div className="boot">
      <BrandMark />
      <h2>No company data yet</h2>
      <p>Seed the realistic demo companies to start.</p>
      <button className="primary" onClick={seed}>Seed demo data</button>
      {err && <p className="error" style={{ maxWidth: 360 }}>{err}</p>}
    </div>
  );

  const company = companies.find(x => x.id === id) || (id ? { id, name: 'Loading...' } : companies[0]);

  // Role differentiation
  const isTransporter = user?.role === 'transporter' || user?.participant_role === 'transporter';
  const isSender = user?.participant_role === 'sender' || user?.role === 'sender';
  const showSidebar = isAuthenticated && !isAuthPage && !isTransporter;
  const showTopbar = isAuthenticated && !isAuthPage && !isTransporter;

  return (
    <div className="app">
      {showSidebar && <Sidebar />}
      <main
        className="main"
        style={{
          width: showSidebar ? `calc(100% - var(--sidebar-w))` : '100%',
          marginLeft: showSidebar ? 'var(--sidebar-w)' : '0'
        }}
      >
        {showTopbar && (
          <Topbar
            company={company}
            companies={companies}
            onCompany={changeCompany}
          />
        )}
        <Routes>
          <Route path="/login" element={<Login />} />
          <Route path="/register" element={<Register />} />
          <Route element={<ProtectedRoute />}>
            <Route path="/" element={isTransporter ? <TransporterPortal company={company} /> : <Overview company={company} />} />
            <Route path="/transporter" element={(isTransporter || user?.is_superuser) ? <TransporterPortal company={company} /> : <Navigate to="/" replace />} />
            <Route path="/inventory" element={isTransporter ? <Navigate to="/transporter" replace /> : (isSender ? <Navigate to="/" replace /> : <Inventory company={company} />)} />
            <Route path="/products" element={isTransporter ? <Navigate to="/transporter" replace /> : (isSender ? <Navigate to="/" replace /> : <Products company={company} />)} />
            <Route path="/demand" element={isTransporter ? <Navigate to="/transporter" replace /> : (isSender ? <Navigate to="/" replace /> : <Demand company={company} />)} />
            <Route path="/replenishment" element={isTransporter ? <Navigate to="/transporter" replace /> : (isSender ? <Navigate to="/" replace /> : <Replenishment company={company} />)} />
            <Route path="/delay-simulator" element={isTransporter ? <Navigate to="/transporter" replace /> : (isSender ? <Navigate to="/" replace /> : <Simulator company={company} />)} />
            <Route path="/simulator" element={isTransporter ? <Navigate to="/transporter" replace /> : (isSender ? <Navigate to="/" replace /> : <Simulator company={company} />)} />
            <Route path="/what-if" element={isTransporter ? <Navigate to="/transporter" replace /> : (isSender ? <Navigate to="/" replace /> : <WhatIfLab company={company} />)} />
            <Route path="/recommendations" element={isTransporter ? <Navigate to="/transporter" replace /> : (isSender ? <Navigate to="/" replace /> : <Recommendations company={company} />)} />
            <Route path="/insights" element={isTransporter ? <Navigate to="/transporter" replace /> : (isSender ? <Navigate to="/" replace /> : <Insights company={company} />)} />
            <Route path="/data" element={isTransporter ? <Navigate to="/transporter" replace /> : <Data company={company} onCompanyChange={changeCompany} />} />
            <Route path="/models" element={isTransporter ? <Navigate to="/transporter" replace /> : <Models company={company} />} />
            <Route path="/shipments" element={isTransporter ? <Navigate to="/transporter" replace /> : <Shipments company={company} />} />
            <Route path="/suppliers" element={isTransporter ? <Navigate to="/transporter" replace /> : (isSender ? <Navigate to="/" replace /> : <Suppliers company={company} />)} />
            <Route path="/anomalies" element={isTransporter ? <Navigate to="/transporter" replace /> : (isSender ? <Navigate to="/" replace /> : <Anomalies company={company} />)} />
            <Route path="*" element={
              <div className="page animate-fade" style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center', textAlign: 'center', minHeight: '60vh' }}>
                <h1 style={{ fontSize: '48px', fontWeight: 700, color: 'var(--text-primary)', marginBottom: '16px' }}>404</h1>
                <h2 style={{ fontSize: '24px', fontWeight: 600, color: 'var(--text-secondary)', marginBottom: '24px' }}>Page Not Found</h2>
                <p style={{ color: 'var(--text-tertiary)', marginBottom: '32px' }}>The page you are looking for does not exist or has been moved.</p>
                <Link to="/" className="btn-primary">Return to Dashboard</Link>
              </div>
            } />
          </Route>
        </Routes>
      </main>
    </div>
  );
}

export default function App() {
  return (
    <BrowserRouter>
      <AuthProvider>
        <MainApp />
      </AuthProvider>
    </BrowserRouter>
  );
}
