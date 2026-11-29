import { afterEach, expect, it, vi } from 'vitest';
import { api, ApiError } from './api';

afterEach(() => vi.unstubAllGlobals());

it('reports a clear message if the API cannot be reached', async () => {
  vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('Network error')));
  await expect(api('/api/v1/merchants')).rejects.toThrow('Unable to reach the API.');
});

it('rejects an HTML success response rather than treating it as API data', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response('<html>proxy error</html>', { status: 200 })));
  await expect(api('/api/v1/merchants')).rejects.toMatchObject({ status: 502, message: 'The API returned an unexpected response. Please try again.' });
});

it('preserves the status of a non-JSON error response', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response('Unauthorized', { status: 401 })));
  const result = api('/api/v1/merchants');
  await expect(result).rejects.toBeInstanceOf(ApiError);
  await expect(result).rejects.toMatchObject({ status: 401 });
});

it('preserves aborted requests', async () => {
  const controller = new AbortController();
  controller.abort();
  const aborted = new DOMException('Aborted', 'AbortError');
  vi.stubGlobal('fetch', vi.fn().mockRejectedValue(aborted));
  await expect(api('/api/v1/merchants', { signal: controller.signal })).rejects.toBe(aborted);
});
