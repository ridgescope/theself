'use client';

import { createContext, useCallback, useContext, useEffect, useState, ReactNode } from 'react';
import { toast } from 'sonner';
import { User, authApi } from '@/lib/auth-api';
import { browserTimeZone, setTimeZone } from '@/lib/dates';

interface AuthContextType {
  user: User | null;
  isLoading: boolean;
  isAuthenticated: boolean;
  /** Set when the session could not be checked (no connection, server error): not the same as signed out. */
  error: string | null;
  /** Check the session again after an error. */
  retry: () => void;
  logout: () => void;
  /** Sign out on every device. */
  logoutEverywhere: () => void;
  /** Change the time zone of the person's calendar days. */
  changeTimeZone: (timezone: string) => Promise<void>;
}

const AuthContext = createContext<AuthContextType | undefined>(undefined);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const check = useCallback(() => {
    authApi
      .getMe()
      .then((user) => {
        if (user?.timezone) {
          setTimeZone(user.timezone);
        } else if (user) {
          // The first sign-in (or one from before time zones): the browser's is the person's
          const zone = browserTimeZone();
          setTimeZone(zone);
          authApi.setTimeZone(zone).then(setUser).catch(() => undefined);
        }
        setUser(user);
        setError(null);
      })
      .catch((failure: unknown) => setError(failure instanceof Error ? failure.message : 'Could not check the session.'))
      .finally(() => setIsLoading(false));
  }, []);

  useEffect(check, [check]);

  const retry = useCallback(() => {
    setIsLoading(true);
    check();
  }, [check]);

  const changeTimeZone = useCallback(async (timezone: string) => {
    const updated = await authApi.setTimeZone(timezone);
    setTimeZone(updated.timezone ?? timezone);
    setUser(updated);
  }, []);

  const logout = () => {
    authApi.logout();
  };

  const logoutEverywhere = () => {
    authApi.logoutEverywhere().catch((failure: unknown) =>
      toast.error("Couldn't log out everywhere", {
        description: failure instanceof Error ? failure.message : undefined,
      })
    );
  };

  return (
    <AuthContext.Provider
      value={{
        user,
        isLoading,
        isAuthenticated: !!user,
        error,
        retry,
        logout,
        logoutEverywhere,
        changeTimeZone,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  const context = useContext(AuthContext);
  if (context === undefined) {
    throw new Error('useAuth must be used within an AuthProvider');
  }
  return context;
}
