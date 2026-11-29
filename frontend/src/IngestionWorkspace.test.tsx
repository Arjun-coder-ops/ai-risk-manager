import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { IngestionWorkspace } from './IngestionWorkspace';

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

it.each(['viewer', 'investigator'])('shows read-only access for %s', role => {
  render(<IngestionWorkspace token="test" role={role} onExpired={() => {}} />);
  expect(screen.getByText(/read-only access/)).toBeTruthy();
  expect(screen.queryByLabelText('CSV file')).toBeNull();
});

it('retries an interrupted upload with the same key and reports partial results', async () => {
  const mock = vi.fn().mockRejectedValueOnce(new TypeError('network')).mockResolvedValueOnce(new Response(JSON.stringify({ id: 'batch-1', status: 'PARTIAL', received_count: 2, accepted_count: 1, rejected_count: 1, idempotent_replay: true, error_summary: { reported_errors: [{ line: 3, reason: 'Invalid row' }], errors_truncated: false } }), { status: 200 }));
  vi.stubGlobal('fetch', mock);
  render(<IngestionWorkspace token="test-token" role="analyst" onExpired={() => {}} />);
  fireEvent.change(screen.getByLabelText('CSV file'), { target: { files: [new File(['test'], 'input.csv', { type: 'text/csv' })] } });
  fireEvent.click(screen.getByRole('button', { name: 'Upload CSV' }));
  expect((await screen.findByRole('alert')).textContent).toContain('outcome is unknown');
  fireEvent.click(screen.getByRole('button', { name: 'Upload CSV' }));
  await waitFor(() => expect(screen.getByText(/Received: 2/)).toBeTruthy());
  expect(screen.getByText('Line 3: Invalid row')).toBeTruthy();
  expect(screen.getByText('This is the result of the earlier request.')).toBeTruthy();
  const first = mock.mock.calls[0][1] as RequestInit;
  const second = mock.mock.calls[1][1] as RequestInit;
  expect((first.headers as Record<string, string>)['Idempotency-Key']).toBe((second.headers as Record<string, string>)['Idempotency-Key']);
  expect((second.headers as Record<string, string>).Authorization).toBe('Bearer test-token');
  expect((second.headers as Record<string, string>)['Content-Type']).toBeUndefined();
  expect((screen.getByRole('button', { name: 'Upload CSV' }) as HTMLButtonElement).disabled).toBe(true);
});

it('returns to authentication if the session expires', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify({ reason: 'Expired' }), { status: 401 })));
  const expired = vi.fn();
  render(<IngestionWorkspace token="test" role="admin" onExpired={expired} />);
  fireEvent.change(screen.getByLabelText('CSV file'), { target: { files: [new File(['test'], 'input.csv')] } });
  fireEvent.click(screen.getByRole('button', { name: 'Upload CSV' }));
  await waitFor(() => expect(expired).toHaveBeenCalledOnce());
});
