import { API_URL, apiFetch, readError } from '@/lib/http';

export interface User {
  id: string;
  email: string;
  name: string | null;
  picture: string | null;
  /** IANA time zone of the person's calendar days; null until chosen. */
  timezone: string | null;
  created_at: string;
  updated_at: string;
}

export const authApi = {
  /**
   * The signed-in user, or null when nobody is signed in (401). Throws when
   * the server could not be reached or failed: that says nothing about the
   * session, and must not send the user to the login page.
   */
  getMe: async (): Promise<User | null> => {
    const response = await apiFetch('/auth/me');
    if (response.status === 401) {
      return null;
    }
    if (!response.ok) {
      throw await readError(response);
    }
    return response.json();
  },

  /** Change the time zone of one's calendar days (an IANA name). */
  setTimeZone: async (timezone: string): Promise<User> => {
    const response = await apiFetch('/auth/me', { method: 'PATCH', body: JSON.stringify({ timezone }) });
    if (!response.ok) {
      throw await readError(response);
    }
    return response.json();
  },

  getGoogleAuthUrl: () => `${API_URL}/auth/google`,

  logout: async (): Promise<void> => {
    window.location.href = `${API_URL}/auth/logout`;
  },

  /** Sign out on every device: every session of the account stops working. */
  logoutEverywhere: async (): Promise<void> => {
    const response = await apiFetch('/auth/logout-all', { method: 'POST' });
    // 401: the session has ended already, which is what was asked for
    if (!response.ok && response.status !== 401) {
      throw await readError(response);
    }
    window.location.href = '/login';
  },
};
