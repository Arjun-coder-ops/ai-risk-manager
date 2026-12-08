import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { FeedbackPanel } from './FeedbackPanel';

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });
const json = (value: unknown, status = 200) => new Response(JSON.stringify(value), { status });
const pending = { id: 'feedback-1', risk_assessment_id: 'assessment-1', label: 'FALSE_POSITIVE', notes: 'Reviewed device history.', submitted_by_user_id: 'analyst-1', verified: false, verified_by_user_id: null, verified_at: null, created_at: '2026-01-01T00:00:00Z' };

it('records feedback and refreshes the list for case-work roles', async () => {
  const mock = vi.fn().mockResolvedValueOnce(json({ feedback: [] })).mockResolvedValueOnce(json(pending, 201));
  vi.stubGlobal('fetch', mock);
  render(<FeedbackPanel id="assessment-1" token="token" role="analyst" onExpired={() => {}} />);
  await screen.findByText('No human feedback has been recorded.');
  fireEvent.change(screen.getByLabelText('Notes'), { target: { value: 'Reviewed device history.' } });
  fireEvent.click(screen.getByRole('button', { name: 'Record feedback' }));
  expect(await screen.findByText('Reviewed device history.')).toBeTruthy();
  expect(JSON.parse(mock.mock.calls[1][1].body)).toEqual({ label: 'INCONCLUSIVE', notes: 'Reviewed device history.' });
});

it('lets an administrator verify pending feedback', async () => {
  const verified = { ...pending, verified: true, verified_by_user_id: 'admin-1', verified_at: '2026-01-02T00:00:00Z' };
  const mock = vi.fn().mockResolvedValueOnce(json({ feedback: [pending] })).mockResolvedValueOnce(json(verified));
  vi.stubGlobal('fetch', mock);
  render(<FeedbackPanel id="assessment-1" token="token" role="admin" onExpired={() => {}} />);
  fireEvent.click(await screen.findByRole('button', { name: 'Verify feedback' }));
  await waitFor(() => expect(screen.getByText('Verified')).toBeTruthy());
  expect(mock.mock.calls[1][0]).toContain('/api/v1/feedback/feedback-1/verify');
});

it('keeps read-only roles from submitting feedback', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(json({ feedback: [pending] })));
  render(<FeedbackPanel id="assessment-1" token="token" role="viewer" onExpired={() => {}} />);
  expect(await screen.findByText('Reviewed device history.')).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Record feedback' })).toBeNull();
  expect(screen.getByText(/cannot submit or verify/)).toBeTruthy();
});
