import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { App } from './main';

const session = { access_token: 'test-token', organization: { name: 'Test Organization' }, user: { id: 'user-1', email: 'analyst@example.test', role: 'analyst' } };
const response = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

function submitLogin() {
  fireEvent.change(screen.getByLabelText('Organization slug'), { target: { value: 'test-org' } });
  fireEvent.change(screen.getByLabelText('Email address'), { target: { value: 'analyst@example.test' } });
  fireEvent.change(screen.getByLabelText('Password'), { target: { value: 'test-password' } });
  fireEvent.click(screen.getByRole('button', { name: /sign in/i }));
}

describe('merchant workspace', () => {
  it('signs in, displays the tenant data and signs out', async () => {
    const fetchMock = vi.fn().mockResolvedValueOnce(response(session)).mockResolvedValueOnce(response({ merchants: [{ id: '1', merchant_id: 'M-1', display_name: 'Example' }], pagination: { page: 1, total: 1, total_pages: 1 } }));
    vi.stubGlobal('fetch', fetchMock); render(<App />); submitLogin();
    expect(await screen.findByText('Example')).toBeTruthy();
    expect(screen.getByText('M-1')).toBeTruthy();
    expect(fetchMock.mock.calls[1][1].headers.Authorization).toBe('Bearer test-token');
    fireEvent.click(screen.getByRole('button', { name: 'Sign out' }));
    expect(screen.getByRole('heading', { name: 'Sign in to your workspace' })).toBeTruthy();
    expect((screen.getByLabelText('Password') as HTMLInputElement).value).toBe('');
  });
  it('reports rejected credentials without showing the workspace', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(response({ reason: 'Invalid credentials.' }, 401)));
    render(<App />); submitLogin();
    expect((await screen.findByRole('alert')).textContent).toContain('Invalid credentials.');
    expect(screen.queryByRole('heading', { name: /merchant explorer/i })).toBeNull();
  });
  it('returns to sign-in when a membership is revoked', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValueOnce(response(session)).mockResolvedValueOnce(response({ reason: 'Access denied.' }, 401)));
    render(<App />); submitLogin();
    await waitFor(() => expect(screen.getByRole('alert').textContent).toContain('session is no longer active'));
    expect(screen.queryByRole('heading', { name: /merchant explorer/i })).toBeNull();
  });
  it('uses server pagination and fetches the requested page', async () => {
    const page = (number: number) => response({ merchants: [{ id: String(number), merchant_id: `M-${number}`, display_name: null }], pagination: { page: number, total: 26, total_pages: 2 } });
    const fetchMock = vi.fn().mockResolvedValueOnce(response(session)).mockResolvedValueOnce(page(1)).mockResolvedValueOnce(page(2));
    vi.stubGlobal('fetch', fetchMock); render(<App />); submitLogin();
    expect(await screen.findByText('M-1')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Next' }));
    expect(await screen.findByText('M-2')).toBeTruthy();
    expect(fetchMock.mock.calls[2][0]).toContain('page=2');
  });
  it('shows an empty directory and allows retrying a failed request', async () => {
    const fetchMock = vi.fn().mockResolvedValueOnce(response(session)).mockResolvedValueOnce(response({ reason: 'Database unavailable.' }, 503)).mockResolvedValueOnce(response({ merchants: [], pagination: { page: 1, total: 0, total_pages: 0 } }));
    vi.stubGlobal('fetch', fetchMock); render(<App />); submitLogin();
    expect((await screen.findByRole('alert')).textContent).toContain('Database unavailable.');
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }));
    expect(await screen.findByText('No merchants yet')).toBeTruthy();
  });
  it('opens the investigation workspace from navigation', async () => {
    const fetchMock = vi.fn().mockResolvedValueOnce(response(session)).mockResolvedValueOnce(response({ merchants: [], pagination: { page: 1, total: 0, total_pages: 0 } })).mockResolvedValueOnce(response({ cases: [], pagination: { page: 1, total: 0, total_pages: 0 } }));
    vi.stubGlobal('fetch', fetchMock); render(<App />); submitLogin();
    await screen.findByText('No merchants yet');
    fireEvent.click(screen.getByRole('button', { name: 'Investigations' }));
    expect(await screen.findByText('No cases yet')).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Investigations' }).getAttribute('aria-current')).toBe('page');
  });
});
