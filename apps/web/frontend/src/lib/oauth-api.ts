import { API_URL, apiFetch, readError } from '@/lib/http';

/** An application's request for access, as the consent screen shows it. */
export interface ConsentRequest {
  id: string;
  /** What the application calls itself. */
  client_name: string;
  /** The host the answer goes back to: not the application's own word. */
  client_host: string;
  user_email: string;
  spaces: { id: string; name: string; kind: 'personal' | 'organization' }[];
  expires_at: string;
  /** Sent back with the answer: it says which person this screen was shown to. */
  consent_token: string;
}

export interface ConsentChoice {
  /** null: every space of the person. */
  space_id: string | null;
  can_write: boolean;
  can_delete: boolean;
}

/** Nobody is signed in: the screen offers the sign-in instead of leaving for the login page. */
export class SignedOut extends Error {}

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await apiFetch(`/oauth/requests/${path}`, init);
  // Unlike the app's own client (`fetchApi`), a 401 here does not leave for /login: the consent
  // screen offers a sign-in that comes back to this request
  if (response.status === 401) throw new SignedOut();
  if (!response.ok) throw await readError(response);
  return response.json();
}

export const oauthApi = {
  get: (id: string) => call<ConsentRequest>(encodeURIComponent(id)),
  /** Both answers give the address to go to next: the application's, with a code or with the refusal. */
  approve: (request: ConsentRequest, choice: ConsentChoice) =>
    call<{ redirect_to: string }>(`${encodeURIComponent(request.id)}/approve`, {
      method: 'POST',
      body: JSON.stringify({ consent_token: request.consent_token, ...choice }),
    }),
  deny: (request: ConsentRequest) =>
    call<{ redirect_to: string }>(`${encodeURIComponent(request.id)}/deny`, {
      method: 'POST',
      body: JSON.stringify({ consent_token: request.consent_token }),
    }),
  /** Sign in with Google and come back to this request's screen. */
  signInUrl: (id: string) => `${API_URL}/auth/google?oauth_request=${encodeURIComponent(id)}`,
};
