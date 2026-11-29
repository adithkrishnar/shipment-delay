import React from 'react';
import { RefreshCw, Wifi, WifiOff } from 'lucide-react';

export default function SyncStatusBar({ connectionStatus, lastSyncTime, isSyncing, onRefresh, compact = false }) {
  const isConnected = connectionStatus === 'CONNECTED';
  const isReconnecting = connectionStatus === 'RECONNECTING';
  const isOffline = connectionStatus === 'OFFLINE';

  const badgeColor = isConnected ? '#2DD4A7' : isReconnecting ? '#F5B942' : '#FF4D5F';
  const badgeBg = isConnected ? 'rgba(45, 212, 167, 0.12)' : isReconnecting ? 'rgba(245, 185, 66, 0.12)' : 'rgba(255, 77, 95, 0.15)';
  const badgeBorder = isConnected ? 'rgba(45, 212, 167, 0.3)' : isReconnecting ? 'rgba(245, 185, 66, 0.3)' : 'rgba(255, 77, 95, 0.3)';

  return (
    <div
      style={{
        display: 'inline-flex',
        alignItems: 'center',
        gap: '8px',
        padding: compact ? '4px 8px' : '5px 12px',
        borderRadius: '20px',
        background: 'var(--bg-surface-2, #18222E)',
        border: '1px solid var(--border-subtle, #26313D)',
        fontSize: '11px',
        color: 'var(--text-secondary, #A8B3C2)',
      }}
    >
      <div
        style={{
          display: 'inline-flex',
          alignItems: 'center',
          gap: '5px',
          padding: '2px 7px',
          borderRadius: '12px',
          background: badgeBg,
          border: `1px solid ${badgeBorder}`,
          color: badgeColor,
          fontWeight: 600,
        }}
      >
        <span
          style={{
            width: '6px',
            height: '6px',
            borderRadius: '50%',
            backgroundColor: badgeColor,
            boxShadow: isConnected ? '0 0 6px #2DD4A7' : 'none',
          }}
        />
        <span>{isConnected ? 'Connected' : isReconnecting ? 'Reconnecting...' : 'Offline'}</span>
      </div>

      {lastSyncTime && (
        <span style={{ color: 'var(--text-tertiary, #6F7C8C)', fontSize: '10px' }}>
          Synced: <strong style={{ color: 'var(--text-secondary, #A8B3C2)' }}>{lastSyncTime}</strong>
        </span>
      )}

      {onRefresh && (
        <button
          onClick={onRefresh}
          disabled={isSyncing}
          title="Manual authoritative refresh"
          style={{
            background: 'none',
            border: 'none',
            color: isSyncing ? 'var(--text-tertiary, #6F7C8C)' : 'var(--text-secondary, #A8B3C2)',
            cursor: isSyncing ? 'not-allowed' : 'pointer',
            padding: '2px',
            display: 'inline-flex',
            alignItems: 'center',
            justifyContent: 'center',
            transition: 'color 0.15s ease',
          }}
        >
          <RefreshCw size={12} className={isSyncing ? 'spin-icon' : ''} style={{ animation: isSyncing ? 'spin 1s linear infinite' : 'none' }} />
        </button>
      )}
    </div>
  );
}
