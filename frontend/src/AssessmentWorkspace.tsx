import { useState, type FormEvent } from 'react';
import { api, ApiError } from './api';
import { AssessmentEvidence } from './AssessmentEvidence';
import { FeedbackPanel } from './FeedbackPanel';

type Assessment = { id: string; merchant_id: string; date: string; status: string; risk_score: number | null; risk_level: string | null; model_version: string; policy_version: string; case_id: string | null; idempotent_replay: boolean; reason?: string | null };

export function AssessmentWorkspace({ token, role, onExpired, onOpenCase, initialMerchant = '', initialDate = '' }: { token: string; role: string; onExpired: () => void; onOpenCase: (id: string) => void; initialMerchant?: string; initialDate?: string }) {
  const [merchantId, setMerchantId] = useState(initialMerchant);
  const [date, setDate] = useState(initialDate);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [result, setResult] = useState<Assessment | null>(null);
  const canAssess = role === 'admin' || role === 'analyst';

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (busy || !merchantId.trim() || !date) return;
    setBusy(true); setError(''); setResult(null);
    try {
      const assessment = await api<Assessment>('/api/v1/risk-assessments', { method: 'POST', headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' }, body: JSON.stringify({ merchant_id: merchantId.trim(), date }) });
      setResult(assessment);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) { onExpired(); return; }
      if (!(err instanceof ApiError) || err.status >= 500) setError('The assessment outcome is unknown. Check the investigation queue before trying again.');
      else setError(err.message);
    } finally { setBusy(false); }
  }

  return <main id="assessments" className="main-content"><div className="heading"><div><p className="eyebrow">YOUR ORGANIZATION</p><h1>Risk assessment<span className="period">.</span></h1><p className="muted">Assess a stored merchant-day observation.</p></div></div>
    <section className="directory" aria-labelledby="assess-title"><div className="section-head"><div><h2 id="assess-title">Assess a merchant day</h2><p className="muted">Uses your organization's stored observations.</p></div></div><div className="case-body">
      {!canAssess ? <p>Your role has read-only access. Ask an administrator or analyst to create an assessment.</p> : <form className="case-form" onSubmit={submit}><label htmlFor="assessment-merchant">Merchant ID</label><input id="assessment-merchant" required maxLength={128} value={merchantId} onChange={e => setMerchantId(e.target.value)} /><label htmlFor="assessment-date">Observation date</label><input id="assessment-date" type="date" required value={date} onChange={e => setDate(e.target.value)} /><p className="muted">The selected date must have a stored observation. Limited history can produce an insufficient-data result.</p>{error && <p className="error" role="alert">{error}</p>}<button type="submit" className="secondary" disabled={busy}>{busy ? 'Assessing…' : 'Create assessment'}</button></form>}
      {result && <section aria-labelledby="assessment-result-title" className="assessment-result"><h3 id="assessment-result-title">Assessment result</h3><p role="status">Status: {result.status.replaceAll('_', ' ')}</p><dl className="case-facts"><div><dt>Merchant</dt><dd>{result.merchant_id}</dd></div><div><dt>Observation date</dt><dd>{result.date}</dd></div><div><dt>Risk level</dt><dd>{result.risk_level || 'Unavailable'}</dd></div><div><dt>Model score</dt><dd>{result.risk_score ?? 'Unavailable'}</dd></div><div><dt>Model version</dt><dd>{result.model_version}</dd></div><div><dt>Policy version</dt><dd>{result.policy_version}</dd></div></dl>{result.reason && <p>{result.reason}</p>}{result.idempotent_replay && <p className="muted">An existing assessment was returned.</p>}<AssessmentEvidence id={result.id} token={token} onExpired={onExpired} /><FeedbackPanel id={result.id} token={token} role={role} onExpired={onExpired} />{result.case_id ? <button className="secondary" onClick={() => onOpenCase(result.case_id!)}>Open investigation</button> : <p className="muted">No investigation was created for this assessment.</p>}</section>}
    </div></section></main>;
}
