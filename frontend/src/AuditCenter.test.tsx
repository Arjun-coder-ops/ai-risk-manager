import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { AuditCenter } from './AuditCenter';

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });
const json = (value: unknown, status = 200) => new Response(JSON.stringify(value), { status });
const event = { id: 'audit-1', actor_user_id: 'user-1', action: 'case.comment_added', entity_type: 'case_event', entity_id: 'event-1', payload: { event_id: 'event-1' }, created_at: '2026-01-01T12:00:00Z' };

it('renders tenant-scoped events and paginates', async () => {
  const mock = vi.fn().mockResolvedValueOnce(json({ events: [event], pagination: { page: 1, limit: 25, total: 26, total_pages: 2 } })).mockResolvedValueOnce(json({ events: [], pagination: { page: 2, limit: 25, total: 26, total_pages: 2 } }));
  vi.stubGlobal('fetch', mock);
  render(<AuditCenter token="token" onExpired={() => {}} />);
  expect(await screen.findByText('case.comment_added')).toBeTruthy();
  fireEvent.click(screen.getByRole('button', { name: 'Next' }));
  expect(await screen.findByText('No audit events yet')).toBeTruthy();
  expect(mock.mock.calls[1][0]).toContain('page=2');
});

it('shows a retry state when the audit API fails', async () => {
  const mock = vi.fn().mockResolvedValueOnce(json({ reason: 'temporarily unavailable' }, 503)).mockResolvedValueOnce(json({ events: [], pagination: { page: 1, limit: 25, total: 0, total_pages: 0 } }));
  vi.stubGlobal('fetch', mock);
  render(<AuditCenter token="token" onExpired={() => {}} />);
  expect(await screen.findByRole('alert')).toBeTruthy();
  fireEvent.click(screen.getByRole('button', { name: 'Try again' }));
  expect(await screen.findByText('No audit events yet')).toBeTruthy();
});
