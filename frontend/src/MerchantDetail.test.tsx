import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { MerchantDetail } from './MerchantDetail';

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });
const json = (value: unknown, status = 200) => new Response(JSON.stringify(value), { status });
const merchant = { id: 'merchant-internal', merchant_id: 'M1', display_name: 'Example' };
const pagination = { page: 1, total: 1, total_pages: 1 };

it('shows stored history and passes the chosen day to assessment', async () => {
  const mock = vi.fn(async (path: string) => path.includes('/observations') ? json({ observations: [{ date: '2026-01-01', n_transactions: 10, n_failed: 1, avg_amount: 20 }], pagination }) : json({ assessments: [{ id: 'a1', date: '2026-01-01', status: 'ok', risk_score: 0.8, risk_level: 'HIGH', case_id: 'case-1' }], pagination }));
  vi.stubGlobal('fetch', mock); const assess = vi.fn(); const openCase = vi.fn();
  render(<MerchantDetail merchant={merchant} token="token" role="analyst" onExpired={() => {}} onBack={() => {}} onAssess={assess} onOpenCase={openCase} />);
  fireEvent.click(await screen.findByRole('button', { name: 'Assess 2026-01-01' }));
  expect(assess).toHaveBeenCalledWith('M1', '2026-01-01');
  fireEvent.click(await screen.findByRole('button', { name: 'Open investigation' }));
  expect(openCase).toHaveBeenCalledWith('case-1');
  expect(mock.mock.calls.every(([path]) => path.includes('/merchants/merchant-internal/'))).toBe(true);
});

it('keeps assessment history available if observations fail and allows retry', async () => {
  let attempts = 0;
  vi.stubGlobal('fetch', vi.fn(async (path: string) => {
    if (path.includes('/assessments')) return json({ assessments: [], pagination });
    return attempts++ === 0 ? json({ reason: 'Unavailable' }, 503) : json({ observations: [], pagination });
  }));
  render(<MerchantDetail merchant={merchant} token="token" role="viewer" onExpired={() => {}} onBack={() => {}} onAssess={() => {}} onOpenCase={() => {}} />);
  expect((await screen.findByRole('alert')).textContent).toContain('Unable to load observations');
  expect(await screen.findByText('No assessments on this page.')).toBeTruthy();
  fireEvent.click(screen.getByRole('button', { name: 'Retry observations' }));
  await waitFor(() => expect(screen.getByText('No observations on this page.')).toBeTruthy());
  expect(screen.queryByRole('button', { name: /Assess 2026/ })).toBeNull();
});
