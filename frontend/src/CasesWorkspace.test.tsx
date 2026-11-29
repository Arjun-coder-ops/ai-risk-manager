import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { CasesWorkspace } from './CasesWorkspace';

const item = { id: 'case-1', merchant_id: 'merchant-1', risk_assessment_id: 'assessment-1', risk_score: 0.8, risk_level: 'HIGH', model_version: 'v1', policy_version: 'p1', status: 'OPEN', version: 3, priority: 'HIGH', assigned_user_id: null, final_decision: null, created_at: '2026-01-01T00:00:00Z' };
const response = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

function mockApi(mutation?: (path: string, init: RequestInit) => Response) {
  return vi.fn(async (path: string, init: RequestInit = {}) => {
    if (init.method === 'POST' && mutation) return mutation(path, init);
    if (path.includes('/members')) return response({ members: [{ user_id: 'user-1', email: 'analyst@example.test', role: 'analyst', is_active: true }, { user_id: 'inactive', email: 'inactive@example.test', role: 'analyst', is_active: false }] });
    if (path.includes('/risk-assessments/')) return response({ evidence: [{ feature_label: 'Device activity', observed_value_direction: 'below_historical_baseline', attribution_direction: 'increases_model_estimated_risk', explanation_provenance: { method: 'tree_shap' } }, { feature: 'volume', observed_value_direction: 'above_historical_baseline', explanation_provenance: { method: 'heuristic_deviation_fallback' } }], policy_decision: { action_description: 'Review this case.' } });
    if (path.includes('/events')) return response({ events: [{ id: 'e1', event_type: 'case.comment_added', actor_user_id: 'user-1', payload: { note: 'Review the evidence' }, created_at: item.created_at }] });
    if (path.includes('/cases/case-1')) return response(item);
    return response({ cases: [item], pagination: { page: 1, total: 1, total_pages: 1 } });
  });
}
async function openCase(role = 'analyst', mock = mockApi()) {
  vi.stubGlobal('fetch', mock);
  render(<CasesWorkspace token="token" role={role} userId="user-1" onExpired={() => {}} />);
  fireEvent.click(await screen.findByRole('button', { name: /merchant-1/i }));
  await screen.findByText('Review the evidence');
  return mock;
}

it('shows the history while restricting a viewer to read-only access', async () => {
  await openCase('viewer');
  expect(screen.getByText('Your role has read-only access to this case.')).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Add comment' })).toBeNull();
  expect(screen.queryByRole('button', { name: 'Update status' })).toBeNull();
  expect(screen.queryByRole('button', { name: 'Update assignment' })).toBeNull();
});

it('allows an analyst to self-assign with the displayed version', async () => {
  const mock = mockApi(() => response(item));
  await openCase('analyst', mock);
  fireEvent.change(screen.getByLabelText('Assign case to'), { target: { value: 'user-1' } });
  fireEvent.click(screen.getByRole('button', { name: 'Update assignment' }));
  await waitFor(() => expect(mock.mock.calls.some(([path]) => path.endsWith('/assignment'))).toBe(true));
  const post = mock.mock.calls.find(([path]) => path.endsWith('/assignment'));
  expect(JSON.parse(String(post?.[1]?.body))).toEqual({ assigned_user_id: 'user-1', expected_version: 3 });
  expect(mock.mock.calls.some(([path]) => path.includes('/members'))).toBe(false);
});

it('offers administrators active organization members only', async () => {
  await openCase('admin');
  expect(await screen.findByRole('option', { name: 'analyst@example.test (analyst)' })).toBeTruthy();
  expect(screen.queryByRole('option', { name: /inactive@example.test/ })).toBeNull();
});

it('blocks assignment after a stale-version conflict', async () => {
  await openCase('analyst', mockApi(() => response({ reason: 'Stale version' }, 409)));
  fireEvent.change(screen.getByLabelText('Assign case to'), { target: { value: 'user-1' } });
  fireEvent.click(screen.getByRole('button', { name: 'Update assignment' }));
  expect((await screen.findByRole('alert')).textContent).toContain('case changed');
  expect((screen.getByRole('button', { name: 'Update assignment' }) as HTMLButtonElement).disabled).toBe(true);
});

it('keeps observed change, attribution and heuristic evidence distinct', async () => {
  await openCase();
  expect(await screen.findByText('Observed value: below historical baseline')).toBeTruthy();
  expect(screen.getByText('Model attribution: increases model estimated risk')).toBeTruthy();
  expect(screen.getByText('Heuristic deviation; not a model attribution.')).toBeTruthy();
  expect(screen.getByText('Review this case.')).toBeTruthy();
});

it('keeps case actions available when evidence fails and supports retry', async () => {
  let attempts = 0;
  const base = mockApi();
  const mock = vi.fn(async (path: string, init: RequestInit = {}) => {
    if (path.includes('/risk-assessments/') && attempts++ === 0) return response({ reason: 'Evidence unavailable.' }, 503);
    return base(path, init);
  });
  await openCase('analyst', mock);
  expect((await screen.findByRole('alert')).textContent).toContain('Evidence unavailable.');
  expect(screen.getByRole('button', { name: 'Add comment' })).toBeTruthy();
  fireEvent.click(screen.getByRole('button', { name: 'Retry evidence' }));
  expect(await screen.findByText('Observed value: below historical baseline')).toBeTruthy();
});

it('sends a comment and refreshes the activity', async () => {
  const mock = mockApi(() => response({}, 201));
  await openCase('analyst', mock);
  fireEvent.change(screen.getByLabelText('Comment'), { target: { value: '  Investigating  ' } });
  fireEvent.click(screen.getByRole('button', { name: 'Add comment' }));
  expect(await screen.findByRole('status')).toBeTruthy();
  await waitFor(() => expect(mock.mock.calls.filter(([path]) => path.includes('/events')).length).toBeGreaterThan(1));
  const post = mock.mock.calls.find(([, init]) => init?.method === 'POST');
  expect(JSON.parse(String(post?.[1]?.body))).toEqual({ note: 'Investigating' });
});

it('requires a decision and note for resolution and sends the expected version', async () => {
  const mock = mockApi(() => response(item));
  await openCase('analyst', mock);
  fireEvent.change(screen.getByLabelText('New status'), { target: { value: 'RESOLVED' } });
  expect((screen.getByLabelText('Final decision') as HTMLInputElement).required).toBe(true);
  expect((screen.getByLabelText('Decision note (required)') as HTMLTextAreaElement).required).toBe(true);
  fireEvent.change(screen.getByLabelText('Final decision'), { target: { value: 'cleared' } });
  fireEvent.change(screen.getByLabelText('Decision note (required)'), { target: { value: 'Reviewed' } });
  fireEvent.click(screen.getByRole('button', { name: 'Update status' }));
  await waitFor(() => expect(mock.mock.calls.some(([, init]) => init?.method === 'POST')).toBe(true));
  const post = mock.mock.calls.find(([, init]) => init?.method === 'POST');
  expect(JSON.parse(String(post?.[1]?.body))).toEqual({ status: 'RESOLVED', expected_version: 3, final_decision: 'cleared', note: 'Reviewed' });
});

it('blocks updates after a conflict until the case is refreshed', async () => {
  await openCase('analyst', mockApi(() => response({ reason: 'Stale version' }, 409)));
  fireEvent.change(screen.getByLabelText('New status'), { target: { value: 'IN_REVIEW' } });
  fireEvent.click(screen.getByRole('button', { name: 'Update status' }));
  const alert = await screen.findByRole('alert');
  expect(alert.textContent).toContain('case changed');
  expect((screen.getByRole('button', { name: 'Update status' }) as HTMLButtonElement).disabled).toBe(true);
  fireEvent.click(within(alert).getByRole('button', { name: 'Refresh case' }));
  await waitFor(() => expect((screen.getByRole('button', { name: 'Update status' }) as HTMLButtonElement).disabled).toBe(false));
});
