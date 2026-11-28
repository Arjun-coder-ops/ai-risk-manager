export class ApiError extends Error {
  constructor(message: string, readonly status: number) { super(message); }
}

export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const response = await fetch(`${import.meta.env.VITE_API_BASE || ''}${path}`, init);
  const body = await response.json().catch(() => ({}));
  if (!response.ok) throw new ApiError(typeof body.reason === 'string' ? body.reason : 'The request could not be completed.', response.status);
  return body as T;
}
