import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { ModelLab } from './ModelLab';

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });
const json = (value: unknown, status = 200) => new Response(JSON.stringify(value), { status });
const model = { id: 'model-1', version: 'fraud-spike-v3', artifact_checksum: 'a'.repeat(64), feature_schema_version: 'merchant-day-eod-v3', stage: 'candidate', evaluation_metrics: null, created_at: '2026-01-01T00:00:00Z' as const };

it('lets administrators register and promote a release', async () => {
  const mock = vi.fn().mockResolvedValueOnce(json({ model_versions: [], pagination: { page: 1, total: 0, total_pages: 0 } })).mockResolvedValueOnce(json(model, 201)).mockResolvedValueOnce(json({ model_versions: [model], pagination: { page: 1, total: 1, total_pages: 1 } })).mockResolvedValueOnce(json({ ...model, stage: 'validated' })).mockResolvedValueOnce(json({ model_versions: [{ ...model, stage: 'validated' }], pagination: { page: 1, total: 1, total_pages: 1 } }));
  vi.stubGlobal('fetch', mock);
  render(<ModelLab token="token" role="admin" onExpired={() => {}} />);
  fireEvent.change(screen.getByLabelText('Release version'), { target: { value: 'fraud-spike-v3' } });
  fireEvent.click(screen.getByRole('button', { name: 'Register candidate' }));
  expect(await screen.findByText('Candidate release registered.')).toBeTruthy();
  await waitFor(() => expect(mock.mock.calls.length).toBeGreaterThanOrEqual(3));
  expect(await screen.findByText('fraud-spike-v3')).toBeTruthy();
  fireEvent.change(screen.getByLabelText('Validation PR-AUC'), { target: { value: '0.931' } });
  fireEvent.change(screen.getByLabelText('High-risk precision'), { target: { value: '0.952' } });
  fireEvent.click(screen.getByLabelText('Artifact verified'));
  fireEvent.click(await screen.findByRole('button', { name: 'validated' }));
  expect(await screen.findByText('fraud-spike-v3 moved to validated.')).toBeTruthy();
});

it('keeps viewers read-only', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(json({ model_versions: [model], pagination: { page: 1, total: 1, total_pages: 1 } })));
  render(<ModelLab token="token" role="viewer" onExpired={() => {}} />);
  expect(await screen.findByText('fraud-spike-v3')).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Register candidate' })).toBeNull();
  expect(screen.getByText('Read only')).toBeTruthy();
});

it('lets viewers inspect monitoring alerts for a release', async () => {
  const mock = vi.fn()
    .mockResolvedValueOnce(json({ model_versions: [model], pagination: { page: 1, total: 1, total_pages: 1 } }))
    .mockResolvedValueOnce(json({ model_version: model.version, metrics: [{ id: 'snapshot-1', model_version: model.version, metric_name: 'drift.psi', metric_value: 0.21, dimensions: {}, observed_at: '2026-12-10T00:00:00Z', status: 'critical', reason: 'drift.psi is critical', thresholds: { direction: 'max', warning: 0.1, critical: 0.2 } }], alerts: [{ id: 'snapshot-1', model_version: model.version, metric_name: 'drift.psi', metric_value: 0.21, dimensions: {}, observed_at: '2026-12-10T00:00:00Z', status: 'critical', reason: 'drift.psi is critical', thresholds: { direction: 'max', warning: 0.1, critical: 0.2 } }] }))
    .mockResolvedValueOnce(json({ counts: { pending: 1, delivered: 2, failed: 0 }, latest_failure: null, latest_delivery_at: '2026-12-10T00:00:00Z' }));
  vi.stubGlobal('fetch', mock);
  render(<ModelLab token="token" role="viewer" onExpired={() => {}} />);
  fireEvent.click(await screen.findByRole('button', { name: 'View monitoring' }));
  expect(await screen.findByText('1 active alert')).toBeTruthy();
  expect(screen.getByText('drift.psi: critical')).toBeTruthy();
  expect(screen.getByText('Notification delivery')).toBeTruthy();
  expect(screen.getByText('pending')).toBeTruthy();
});
