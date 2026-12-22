import React, { createContext, useContext, useState, useEffect } from 'react';
import { login as apiLogin, register as apiRegister, getMe } from '../services/api';

const AuthContext = createContext(null);

const getStoredToken = () => {
  try {
    return sessionStorage.getItem('token') || localStorage.getItem('token') || null;
  } catch (e) {
    return null;
  }
};

const formatAuthError = (error, fallbackMessage) => {
  if (!error.response) {
    return error.message
      ? `Unable to reach server (${error.message}). Verify the backend service is running.`
      : "Unable to reach server. Verify the backend service is running.";
  }
  const { status, data } = error.response;
  if (data?.detail) {
    if (Array.isArray(data.detail)) {
      return data.detail.map(d => d.msg).join(', ');
    }
    return String(data.detail);
  }
  if (status === 401) return "Incorrect email or password.";
  if (status === 403) return "Access forbidden. You do not have permission for this action.";
  if (status >= 500) return `Server error (HTTP ${status}). Please check backend logs.`;
  return `${fallbackMessage} (HTTP ${status})`;
};

export const AuthProvider = ({ children }) => {
  const [user, setUser] = useState(() => {
    try {
      const stored = sessionStorage.getItem('user') || localStorage.getItem('user');
      return stored ? JSON.parse(stored) : null;
    } catch {
      return null;
    }
  });
  const [token, setToken] = useState(getStoredToken());
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    const initAuth = async () => {
      const activeToken = getStoredToken();
      if (activeToken) {
        try {
          const userData = await getMe();
          setUser(userData);
          sessionStorage.setItem('user', JSON.stringify(userData));
          localStorage.setItem('user', JSON.stringify(userData));
        } catch (error) {
          console.error("Failed to restore session", error);
          setToken(null);
          sessionStorage.removeItem('token');
          sessionStorage.removeItem('user');
          localStorage.removeItem('token');
          localStorage.removeItem('user');
        }
      }
      setLoading(false);
    };
    initAuth();
  }, [token]);

  const login = async (email, password) => {
    try {
      const data = await apiLogin(email, password);
      setToken(data.access_token);
      sessionStorage.setItem('token', data.access_token);
      localStorage.setItem('token', data.access_token);
      
      const userData = await getMe();
      setUser(userData);
      sessionStorage.setItem('user', JSON.stringify(userData));
      localStorage.setItem('user', JSON.stringify(userData));
      return { success: true, user: userData };
    } catch (error) {
      return { success: false, error: formatAuthError(error, "Login failed") };
    }
  };

  const register = async (emailOrPayload, password, companyName, fullName, role) => {
    try {
      const payload = typeof emailOrPayload === 'object' && emailOrPayload !== null
        ? emailOrPayload
        : { email: emailOrPayload, password, companyName, fullName, role };

      const data = await apiRegister(
        payload.email,
        payload.password,
        payload.companyName,
        payload.fullName,
        payload.role
      );
      setToken(data.access_token);
      sessionStorage.setItem('token', data.access_token);
      localStorage.setItem('token', data.access_token);
      
      const userData = await getMe();
      setUser(userData);
      sessionStorage.setItem('user', JSON.stringify(userData));
      localStorage.setItem('user', JSON.stringify(userData));
      return { success: true, user: userData };
    } catch (error) {
      return { success: false, error: formatAuthError(error, "Registration failed") };
    }
  };

  const logout = () => {
    setToken(null);
    setUser(null);
    sessionStorage.removeItem('token');
    sessionStorage.removeItem('user');
    localStorage.removeItem('token');
    localStorage.removeItem('user');
    localStorage.removeItem('supplyiq_company');
  };

  const value = {
    user,
    token,
    isAuthenticated: !!user,
    loading,
    login,
    register,
    logout
  };

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
};

export const useAuth = () => useContext(AuthContext);
