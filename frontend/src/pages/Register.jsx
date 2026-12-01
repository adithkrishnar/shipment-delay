import React, { useState } from 'react';
import { useNavigate, Link } from 'react-router-dom';
import { useAuth } from '../auth/AuthContext';
import { Factory, Truck, Warehouse, CheckCircle2 } from 'lucide-react';

const STAKEHOLDER_ROLES = [
  {
    id: 'sender',
    title: 'Manufacturer / Consignor',
    badge: 'Outbound & Production',
    description: 'Manages products, demand forecasts, inventory, and outgoing shipments.',
    placeholderCompany: 'e.g. Bengaluru Manufacturing Ltd',
    icon: Factory,
    accent: '#5E6BFF',
    accentBg: 'rgba(94, 107, 255, 0.12)',
    accentBorder: 'rgba(94, 107, 255, 0.55)',
  },
  {
    id: 'transporter',
    title: 'Transporter / 3PL Carrier',
    badge: 'Fleet & Linehaul',
    description: 'Manages assigned shipments, shipment progress, and reports transportation disruptions.',
    placeholderCompany: 'e.g. Karnataka Express Logistics',
    icon: Truck,
    accent: '#FF9F43',
    accentBg: 'rgba(255, 159, 67, 0.12)',
    accentBorder: 'rgba(255, 159, 67, 0.55)',
  },
  {
    id: 'receiver',
    title: 'Warehouse / Receiver',
    badge: 'Inbound & Planning',
    description: 'Monitors incoming shipments, manages warehouse inventory, and accesses demand forecasting and inventory planning features.',
    placeholderCompany: 'e.g. Chennai Central Distribution',
    icon: Warehouse,
    accent: '#38E5A3',
    accentBg: 'rgba(56, 229, 163, 0.12)',
    accentBorder: 'rgba(56, 229, 163, 0.55)',
  },
];

export default function Register() {
  const [selectedRole, setSelectedRole] = useState('');
  const [companyName, setCompanyName] = useState('');
  const [fullName, setFullName] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [error, setError] = useState('');
  const [isRegistering, setIsRegistering] = useState(false);
  const { register } = useAuth();
  const navigate = useNavigate();

  const activeRoleMeta = STAKEHOLDER_ROLES.find(r => r.id === selectedRole);

  const handleSubmit = async (e) => {
    e.preventDefault();
    setError('');

    if (!selectedRole) {
      setError('Please select your stakeholder role before creating an account.');
      return;
    }

    const trimmedCompany = companyName.trim();
    const trimmedName = fullName.trim();
    const trimmedEmail = email.trim();

    if (trimmedCompany.length < 2) {
      setError('Please enter a valid company or organization name (at least 2 characters).');
      return;
    }

    if (!trimmedName) {
      setError('Please enter your full name.');
      return;
    }

    if (!trimmedEmail || !trimmedEmail.includes('@') || !trimmedEmail.split('@')[1]?.includes('.')) {
      setError('Please enter a valid email address.');
      return;
    }

    if (password.length < 6) {
      setError('Password must be at least 6 characters long.');
      return;
    }

    if (password !== confirmPassword) {
      setError('Passwords do not match. Please verify both password fields.');
      return;
    }

    setIsRegistering(true);
    const result = await register({
      email: trimmedEmail,
      password,
      companyName: trimmedCompany,
      fullName: trimmedName,
      role: selectedRole,
    });
    setIsRegistering(false);

    if (result.success) {
      const userRole = result.user?.role;
      const partRole = result.user?.participant_role;
      if (userRole === 'transporter' || partRole === 'transporter') {
        navigate('/transporter');
      } else {
        navigate('/');
      }
    } else {
      setError(result.error);
    }
  };

  return (
    <div className="auth-split-shell">
      <style>{`
        .auth-split-shell {
          display: flex;
          min-height: 100vh;
          background: #070708;
          position: relative;
        }
        .auth-brand-pane {
          flex: 0.95;
          display: flex;
          flex-direction: column;
          justify-content: space-between;
          padding: 48px 6%;
          background: #0D0E10;
          border-right: 1px solid #1E2024;
          position: relative;
          overflow: hidden;
        }
        .auth-form-pane {
          flex: 1.25;
          display: flex;
          flex-direction: column;
          justify-content: center;
          align-items: center;
          padding: 32px 24px;
          background: #070708;
          overflow-y: auto;
        }
        .role-card-grid {
          display: grid;
          grid-template-columns: repeat(3, minmax(0, 1fr));
          gap: 10px;
        }
        .form-two-col {
          display: grid;
          grid-template-columns: repeat(2, minmax(0, 1fr));
          gap: 12px;
        }
        @media (max-width: 960px) {
          .auth-split-shell {
            flex-direction: column;
          }
          .auth-brand-pane {
            flex: none;
            padding: 32px 24px;
            border-right: none;
            border-bottom: 1px solid #1E2024;
          }
          .auth-form-pane {
            flex: none;
            padding: 28px 16px 40px;
          }
        }
        @media (max-width: 640px) {
          .role-card-grid {
            grid-template-columns: 1fr;
          }
          .form-two-col {
            grid-template-columns: 1fr;
          }
        }
      `}</style>

      {/* LEFT: Multi-Stakeholder Branding Panel */}
      <div className="auth-brand-pane">
        <div style={{
          position: 'absolute',
          inset: 0,
          backgroundImage: 'linear-gradient(to right, rgba(255,255,255,0.015) 1px, transparent 1px), linear-gradient(to bottom, rgba(255,255,255,0.015) 1px, transparent 1px)',
          backgroundSize: '40px 40px',
          pointerEvents: 'none'
        }} />

        <div style={{ position: 'relative', zIndex: 10 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: '12px', marginBottom: '8px' }}>
            <div style={{
              width: 32,
              height: 32,
              borderRadius: 6,
              background: '#5E6BFF',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              boxShadow: '0 0 16px rgba(94, 107, 255, 0.45)'
            }}>
              <svg width="16" height="16" viewBox="0 0 14 14" fill="none">
                <path d="M7 1L12 4v6l-5 3L2 10V4l5-3z" stroke="#FFFFFF" strokeWidth="1.5" strokeLinejoin="round" fill="none" />
              </svg>
            </div>
            <span style={{ fontFamily: 'Manrope', fontSize: '18px', fontWeight: 700, color: '#F0F1F2', letterSpacing: '0.05em' }}>SUPPLYIQ</span>
          </div>
          <span style={{ fontSize: '11px', fontFamily: 'JetBrains Mono', color: '#50D8E9', letterSpacing: '0.1em', textTransform: 'uppercase' }}>
            TRIPARTITE NETWORK // ONBOARDING
          </span>
        </div>

        <div style={{ position: 'relative', zIndex: 10, maxWidth: '480px', margin: '36px 0' }}>
          <h1 style={{ fontFamily: 'Manrope', fontSize: '34px', fontWeight: 600, color: '#F0F1F2', lineHeight: 1.15, letterSpacing: '-0.04em', marginBottom: '16px' }}>
            Multi-stakeholder supply chain intelligence network.
          </h1>
          <p style={{ fontSize: '14px', color: '#9A9DA3', lineHeight: 1.6, marginBottom: '24px' }}>
            Connect manufacturers, 3PL transport carriers, and receiving warehouses on a unified platform to predict delays, simulate stockout exposure, and coordinate mitigation in real time.
          </p>

          <div style={{ display: 'flex', flexDirection: 'column', gap: '10px', marginBottom: '24px' }}>
            {STAKEHOLDER_ROLES.map((r) => {
              const Icon = r.icon;
              return (
                <div key={r.id} style={{
                  display: 'flex',
                  alignItems: 'center',
                  gap: '10px',
                  padding: '8px 12px',
                  background: '#121316',
                  border: '1px solid #1E2024',
                  borderRadius: '6px'
                }}>
                  <Icon size={15} color={r.accent} style={{ flexShrink: 0 }} />
                  <span style={{ fontSize: '12px', fontWeight: 600, color: '#F0F1F2' }}>{r.title}</span>
                  <span style={{ fontSize: '11px', color: '#63666E', marginLeft: 'auto', fontFamily: 'JetBrains Mono' }}>{r.badge}</span>
                </div>
              );
            })}
          </div>

          <div style={{ display: 'inline-flex', alignItems: 'center', gap: '10px', padding: '6px 12px', background: '#141518', border: '1px solid #232426', borderRadius: 4 }}>
            <div style={{ width: 6, height: 6, borderRadius: '50%', background: '#38E5A3', boxShadow: '0 0 8px #38E5A3' }} />
            <span style={{ fontSize: '11px', fontFamily: 'JetBrains Mono', color: '#9A9DA3' }}>ROLE-SCOPED TENANT ISOLATION ACTIVE</span>
          </div>
        </div>

        <div style={{ position: 'relative', zIndex: 10, display: 'flex', gap: '16px', flexWrap: 'wrap', fontSize: '12px', color: '#63666E' }}>
          <span>© 2026 SupplyIQ Platform</span>
          <span>•</span>
          <span>Tripartite Decision Support</span>
          <span>•</span>
          <span>Multi-Tenant Architecture</span>
        </div>
      </div>

      {/* RIGHT: Multi-Role Registration Card */}
      <div className="auth-form-pane">
        <div style={{
          width: '100%',
          maxWidth: '620px',
          background: '#101112',
          padding: '32px',
          borderRadius: '8px',
          border: '1px solid #232426',
          boxShadow: '0 8px 32px rgba(0,0,0,0.6)'
        }}>
          <div style={{ marginBottom: '24px' }}>
            <h2 style={{ fontFamily: 'Manrope', fontSize: '21px', fontWeight: 600, color: '#F0F1F2', marginBottom: '6px', letterSpacing: '-0.03em' }}>
              Join the SupplyIQ Network
            </h2>
            <p style={{ fontSize: '13px', color: '#9A9DA3', margin: 0 }}>
              Select your stakeholder role and configure your isolated workspace
            </p>
          </div>

          <form onSubmit={handleSubmit} style={{ display: 'flex', flexDirection: 'column', gap: '16px' }} noValidate>
            {/* Role Selection Cards */}
            <div>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '10px' }}>
                <label style={{ fontSize: '12px', fontWeight: 600, color: '#D0D3D9', textTransform: 'uppercase', letterSpacing: '0.06em' }}>
                  Select Your Role *
                </label>
                {activeRoleMeta && (
                  <span style={{ fontSize: '11px', fontFamily: 'JetBrains Mono', color: activeRoleMeta.accent }}>
                    Selected: {activeRoleMeta.title}
                  </span>
                )}
              </div>

              <div className="role-card-grid" role="radiogroup" aria-label="Select Your Role">
                {STAKEHOLDER_ROLES.map((roleOpt) => {
                  const Icon = roleOpt.icon;
                  const isSelected = selectedRole === roleOpt.id;
                  return (
                    <button
                      key={roleOpt.id}
                      type="button"
                      role="radio"
                      aria-checked={isSelected}
                      data-testid={`role-card-${roleOpt.id}`}
                      onClick={() => {
                        setSelectedRole(roleOpt.id);
                        if (error) setError('');
                      }}
                      style={{
                        textAlign: 'left',
                        padding: '12px',
                        borderRadius: '6px',
                        background: isSelected ? roleOpt.accentBg : '#0A0B0D',
                        border: isSelected ? `1.5px solid ${roleOpt.accentBorder}` : '1px solid #1E2024',
                        cursor: 'pointer',
                        display: 'flex',
                        flexDirection: 'column',
                        gap: '8px',
                        transition: 'all 0.15s ease',
                        position: 'relative',
                        outline: 'none'
                      }}
                    >
                      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', width: '100%' }}>
                        <div style={{
                          width: 28,
                          height: 28,
                          borderRadius: '5px',
                          background: isSelected ? roleOpt.accent : '#141518',
                          color: isSelected ? '#070708' : roleOpt.accent,
                          display: 'flex',
                          alignItems: 'center',
                          justifyContent: 'center',
                          border: isSelected ? 'none' : '1px solid #232426'
                        }}>
                          <Icon size={15} />
                        </div>
                        {isSelected && <CheckCircle2 size={15} color={roleOpt.accent} />}
                      </div>

                      <div>
                        <div style={{ fontSize: '13px', fontWeight: 600, color: '#F0F1F2', lineHeight: 1.25, marginBottom: '4px' }}>
                          {roleOpt.title}
                        </div>
                        <div style={{ fontSize: '11px', color: '#9A9DA3', lineHeight: 1.4 }}>
                          {roleOpt.description}
                        </div>
                      </div>
                    </button>
                  );
                })}
              </div>
            </div>

            {/* Company Name & Full Name */}
            <div className="form-two-col">
              <div>
                <label htmlFor="reg-company" style={{ display: 'block', fontSize: '12px', fontWeight: 500, color: '#9A9DA3', marginBottom: '6px' }}>
                  Company Name *
                </label>
                <input
                  id="reg-company"
                  type="text"
                  placeholder={activeRoleMeta ? activeRoleMeta.placeholderCompany : 'Organization or company name'}
                  value={companyName}
                  onChange={(e) => setCompanyName(e.target.value)}
                  required
                  autoComplete="organization"
                  style={{ width: '100%', padding: '9px 12px', background: '#0A0A0B', border: '1px solid #1E2024', borderRadius: '4px', color: '#F0F1F2', fontSize: '13px' }}
                />
              </div>

              <div>
                <label htmlFor="reg-fullname" style={{ display: 'block', fontSize: '12px', fontWeight: 500, color: '#9A9DA3', marginBottom: '6px' }}>
                  Full Name *
                </label>
                <input
                  id="reg-fullname"
                  type="text"
                  placeholder="e.g. Adith Krishna"
                  value={fullName}
                  onChange={(e) => setFullName(e.target.value)}
                  required
                  autoComplete="name"
                  style={{ width: '100%', padding: '9px 12px', background: '#0A0A0B', border: '1px solid #1E2024', borderRadius: '4px', color: '#F0F1F2', fontSize: '13px' }}
                />
              </div>
            </div>

            {/* Email Address */}
            <div>
              <label htmlFor="reg-email" style={{ display: 'block', fontSize: '12px', fontWeight: 500, color: '#9A9DA3', marginBottom: '6px' }}>
                Email Address *
              </label>
              <input
                id="reg-email"
                type="email"
                placeholder="operator@organization.com"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                required
                autoComplete="email"
                style={{ width: '100%', padding: '9px 12px', background: '#0A0A0B', border: '1px solid #1E2024', borderRadius: '4px', color: '#F0F1F2', fontSize: '13px' }}
              />
            </div>

            {/* Password & Confirm Password */}
            <div className="form-two-col">
              <div>
                <label htmlFor="reg-password" style={{ display: 'block', fontSize: '12px', fontWeight: 500, color: '#9A9DA3', marginBottom: '6px' }}>
                  Password *
                </label>
                <input
                  id="reg-password"
                  type="password"
                  placeholder="Min. 6 characters"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  required
                  autoComplete="new-password"
                  style={{ width: '100%', padding: '9px 12px', background: '#0A0A0B', border: '1px solid #1E2024', borderRadius: '4px', color: '#F0F1F2', fontSize: '13px' }}
                />
              </div>

              <div>
                <label htmlFor="reg-confirm-password" style={{ display: 'block', fontSize: '12px', fontWeight: 500, color: '#9A9DA3', marginBottom: '6px' }}>
                  Confirm Password *
                </label>
                <input
                  id="reg-confirm-password"
                  type="password"
                  placeholder="Re-enter password"
                  value={confirmPassword}
                  onChange={(e) => setConfirmPassword(e.target.value)}
                  required
                  autoComplete="new-password"
                  style={{ width: '100%', padding: '9px 12px', background: '#0A0A0B', border: '1px solid #1E2024', borderRadius: '4px', color: '#F0F1F2', fontSize: '13px' }}
                />
              </div>
            </div>

            {error && (
              <div role="alert" style={{ padding: '10px 12px', background: 'rgba(255,90,107,0.08)', color: '#FF5A6B', border: '1px solid rgba(255,90,107,0.2)', borderRadius: '4px', fontSize: '12.5px' }}>
                {error}
              </div>
            )}

            <button
              type="submit"
              disabled={isRegistering}
              className="btn-primary"
              style={{ width: '100%', padding: '11px', fontSize: '13.5px', marginTop: '4px' }}
            >
              {isRegistering ? 'Creating Stakeholder Workspace...' : 'Create Account'}
            </button>
          </form>

          <div style={{ marginTop: '20px', textAlign: 'center', fontSize: '12.5px', color: '#9A9DA3' }}>
            Already have an account? <Link to="/login" style={{ color: '#5E6BFF', fontWeight: 500 }}>Sign in to console</Link>
          </div>
        </div>
      </div>
    </div>
  );
}
