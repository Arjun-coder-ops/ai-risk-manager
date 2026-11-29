import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { AssessmentWorkspace } from './AssessmentWorkspace';

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });
const json = (value: unknown, status = 200) => new Response(JSON.stringify(value), { status });
const assessment = { id: 'assessment-1', merchant_id: 'M1', date: '2026-01-01', status: 'ok', risk_score: 0.9, risk_level: 'HIGH', model_version: 'v1', policy_version: 'p1', case_id: 'case-1', idempotent_replay: false };
function fillForm() {
  fireEvent.change(screen.getByLabelText('Merchant ID'), { target: { value: ' M1 ' } });
  fireEvent.change(screen.getByLabelText('Observation date'), { target: { value: '2026-01-01' } });
  fireEvent.click(screen.getByRole('button', { name: 'Create assessment' }));
}

it('creates an assessment and opens its case', async () => {
  const mock = vi.fn().mockResolvedValueOnce(json(assessment, 201)).mockResolvedValueOnce(json({ evidence: [], policy_decision: {} }));
  vi.stubGlobal('fetch', mock); const openCase = vi.fn();
  render(<AssessmentWorkspace token="token" role="analyst" onExpired={() => {}} onOpenCase={openCase} />);
  fillForm();
  fireEvent.click(await screen.findByRole('button', { name: 'Open investigation' }));
  expect(openCase).toHaveBeenCalledWith('case-1');
  expect(JSON.parse(mock.mock.calls[0][1].body)).toEqual({ merchant_id: 'M1', date: '2026-01-01' });
});

it('shows insufficient-data results without inventing a score or case', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValueOnce(json({ ...assessment, status: 'insufficient_data', risk_score: null, risk_level: null, case_id: null })).mockResolvedValueOnce(json({ evidence: [], policy_decision: {} })));
  render(<AssessmentWorkspace token="token" role="admin" onExpired={() => {}} onOpenCase={() => {}} />);
  fillForm();
  expect(await screen.findByText('No investigation was created for this assessment.')).toBeTruthy();
  expect(screen.getAllByText('Unavailable')).toHaveLength(2);
});

it.each(['viewer', 'investigator'])('prevents %s from creating an assessment', role => {
  render(<AssessmentWorkspace token="token" role={role} onExpired={() => {}} onOpenCase={() => {}} />);
  expect(screen.queryByRole('button', { name: 'Create assessment' })).toBeNull();
});

it('does not claim an uncertain request failed safely', async () => {
  vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('network')));
  render(<AssessmentWorkspace token="token" role="admin" onExpired={() => {}} onOpenCase={() => {}} />);
  fillForm();
  await waitFor(() => expect(screen.getByRole('alert').textContent).toContain('outcome is unknown'));
});
