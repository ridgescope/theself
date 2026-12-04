/**
 * What every client of the backend shares (`api.ts`, `auth-api.ts`,
 * `oauth-api.ts`): where it is, how a request is sent, and how an error
 * answer is read. What an answer of 401 means differs between them, so each
 * decides that itself.
 */

export const API_URL = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:20001/api/v1';

/** Error thrown for any failed API call; `message` is safe to show to the user. */
export class ApiError extends Error {
  /** `detail`: the `detail` of the error response when it is an object (a conflict carries the current task there). */
  constructor(message: string, readonly status: number, readonly detail?: Record<string, unknown>) {
    super(message);
    this.name = 'ApiError';
  }
}

/**
 * Turn an error response into an ApiError. FastAPI's `detail` is a string, a
 * list of validation errors, or an object with a `message` and more.
 */
export async function readError(response: Response): Promise<ApiError> {
  const fallback = `The server answered with an error (${response.status}).`;
  try {
    const body: unknown = await response.json();
    const detail = (body as { detail?: unknown } | null)?.detail;
    if (typeof detail === 'string' && detail) return new ApiError(detail, response.status);
    if (Array.isArray(detail)) {
      const messages = detail
        .map((item) => (typeof item?.msg === 'string' ? item.msg : null))
        .filter((msg): msg is string => !!msg);
      if (messages.length > 0) return new ApiError(messages.join('; '), response.status);
    } else if (detail && typeof detail === 'object') {
      const fields = detail as Record<string, unknown>;
      const message = typeof fields.message === 'string' && fields.message ? fields.message : fallback;
      return new ApiError(message, response.status, fields);
    }
  } catch {
    // Body is empty or not JSON: fall through to the status-only message.
  }
  return new ApiError(fallback, response.status);
}

/**
 * Send a request to the backend with the session cookie, as JSON. The answer
 * is returned whatever its status; only a request that got no answer throws
 * (an ApiError with status 0).
 */
export async function apiFetch(path: string, init?: RequestInit): Promise<Response> {
  // A caller's own headers add to these (or replace one of them), never drop them
  const headers = new Headers({ 'Content-Type': 'application/json' });
  new Headers(init?.headers).forEach((value, name) => headers.set(name, value));
  try {
    return await fetch(`${API_URL}${path}`, { credentials: 'include', ...init, headers });
  } catch {
    throw new ApiError('Could not reach the server. Check your connection.', 0);
  }
}
