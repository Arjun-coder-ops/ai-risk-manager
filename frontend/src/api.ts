export class ApiError extends Error {
  constructor(message: string, readonly status: number) { super(message); }
}

export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`${import.meta.env.VITE_API_BASE || ''}${path}`, init);
  } catch (error) {
    if (init.signal?.aborted) throw error;
    throw new Error('Unable to reach the API. Check your connection and try again.');
  }
  let body: unknown;
  try {
    body = await response.json();
  } catch {
    throw new ApiError('The API returned an unexpected response. Please try again.', response.ok ? 502 : response.status);
  }
  if (!response.ok) {
    const reason = body && typeof body === 'object' && 'reason' in body && typeof body.reason === 'string' ? body.reason : 'The request could not be completed.';
    throw new ApiError(reason, response.status);
  }
  return body as T;
}
