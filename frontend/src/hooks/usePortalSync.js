import { useState, useEffect, useRef, useCallback } from 'react';

/**
 * usePortalSync
 * Production-grade resilient polling and synchronization hook for SupplyIQ portals.
 * - Prevents overlapping requests using inFlight ref
 * - Cancels outstanding requests on unmount via AbortController
 * - Prevents race conditions using sequential request ID tracking
 * - Detects tab visibility changes (immediate fetch on refocus)
 * - Tracks network online/offline state
 * - Exposes connectionStatus ('CONNECTED' | 'RECONNECTING' | 'OFFLINE') and lastSyncTime
 * - Exposes triggerSync() for immediate post-mutation refreshes
 */
export function usePortalSync(fetchFn, intervalMs = 3000, enabled = true) {
  const [connectionStatus, setConnectionStatus] = useState('CONNECTED');
  const [lastSyncTime, setLastSyncTime] = useState(null);
  const [isSyncing, setIsSyncing] = useState(false);
  const [syncError, setSyncError] = useState(null);

  const inFlightRef = useRef(false);
  const abortControllerRef = useRef(null);
  const requestIdRef = useRef(0);
  const fetchFnRef = useRef(fetchFn);
  fetchFnRef.current = fetchFn;

  const performSync = useCallback(async (isManual = false) => {
    if (!enabled) return;
    if (inFlightRef.current && !isManual) return; // avoid overlapping periodic polls

    // Abort previous in-flight request if this is a manual trigger
    if (isManual && abortControllerRef.current) {
      abortControllerRef.current.abort();
    }

    const controller = new AbortController();
    abortControllerRef.current = controller;
    const currentReqId = ++requestIdRef.current;

    inFlightRef.current = true;
    setIsSyncing(true);

    try {
      if (typeof navigator !== 'undefined' && !navigator.onLine) {
        setConnectionStatus('OFFLINE');
        inFlightRef.current = false;
        setIsSyncing(false);
        return;
      }

      await fetchFnRef.current(controller.signal);

      // Only apply state if this is still the most recent request
      if (currentReqId === requestIdRef.current) {
        setConnectionStatus('CONNECTED');
        const now = new Date();
        const timeStr = now.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' });
        setLastSyncTime(timeStr);
        setSyncError(null);
      }
    } catch (err) {
      if (err.name === 'CanceledError' || err.name === 'AbortError') {
        // Ignored aborted request
        return;
      }
      if (currentReqId === requestIdRef.current) {
        console.warn('[PortalSync] Background sync exception:', err);
        setConnectionStatus(navigator?.onLine ? 'RECONNECTING' : 'OFFLINE');
        setSyncError(err.message || 'Synchronization lag');
      }
    } finally {
      if (currentReqId === requestIdRef.current) {
        inFlightRef.current = false;
        setIsSyncing(false);
      }
    }
  }, [enabled]);

  useEffect(() => {
    if (!enabled) return;

    // 1. Initial fetch
    performSync(true);

    // 2. Periodic poll interval
    const intervalId = setInterval(() => {
      performSync(false);
    }, intervalMs);

    // 3. Tab visibility change handler: fetch immediately on tab refocus
    const handleVisibilityChange = () => {
      if (document.visibilityState === 'visible') {
        performSync(true);
      }
    };
    document.addEventListener('visibilitychange', handleVisibilityChange);

    // 4. Online/offline window listeners
    const handleOnline = () => {
      setConnectionStatus('RECONNECTING');
      performSync(true);
    };
    const handleOffline = () => {
      setConnectionStatus('OFFLINE');
    };
    window.addEventListener('online', handleOnline);
    window.addEventListener('offline', handleOffline);

    return () => {
      clearInterval(intervalId);
      document.removeEventListener('visibilitychange', handleVisibilityChange);
      window.removeEventListener('online', handleOnline);
      window.removeEventListener('offline', handleOffline);
      if (abortControllerRef.current) {
        abortControllerRef.current.abort();
      }
    };
  }, [performSync, intervalMs, enabled]);

  return {
    connectionStatus,
    lastSyncTime,
    isSyncing,
    syncError,
    triggerSync: () => performSync(true),
  };
}
