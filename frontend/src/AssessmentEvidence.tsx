import { useEffect, useState } from 'react';
import { api, ApiError } from './api';

type Signal = {
  feature?: string; feature_label?: string; observed_value_direction?: string;
  attribution_direction?: string | null; description?: string;
  explanation_provenance?: { method?: string };
};
type Assessment = { evidence: Signal[]; policy_decision: { action_description?: string; action_code?: string } };
const readable = (value: string) => value.replaceAll('_', ' ');

export function AssessmentEvidence({ id, token, onExpired }: { id: string; token: string; onExpired: () => void }) {
  const [data, setData] = useState<Assessment | null>(null);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(true);
  const [reload, setReload] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    setData(null); setError(''); setLoading(true);
    api<Assessment>(`/api/v1/risk-assessments/${encodeURIComponent(id)}`, { headers: { Authorization: `Bearer ${token}` }, signal: controller.signal })
      .then(result => { if (!controller.signal.aborted) setData(result); })
      .catch((err: unknown) => {
        if (controller.signal.aborted) return;
        if (err instanceof ApiError && err.status === 401) { onExpired(); return; }
        setError(err instanceof Error ? err.message : 'Assessment evidence could not be loaded.');
      }).finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [id, token, onExpired, reload]);

  const signals = Array.isArray(data?.evidence) ? data.evidence.filter(signal => signal && typeof signal === 'object') : [];
  return <section className="assessment-evidence" aria-labelledby="assessment-title"><h3 id="assessment-title">Assessment evidence</h3>
    {loading && <p className="muted" role="status">Loading assessment evidence…</p>}
    {error && <div className="error" role="alert"><strong>Assessment evidence unavailable.</strong><p>{error}</p><button className="secondary" onClick={() => setReload(n => n + 1)}>Retry evidence</button></div>}
    {data && <><p className="muted">Signals describe the model assessment, not proof of fraud or causation. The model score is not a calibrated probability.</p>
      {data.policy_decision?.action_description && <p><strong>Policy recommendation:</strong> {data.policy_decision.action_description}</p>}
      {signals.length === 0 ? <p className="muted">No assessment signals were recorded.</p> : <ul className="signal-list">{signals.map((signal, index) => <li key={index}>
        <strong>{signal.feature_label || (signal.feature ? readable(signal.feature) : 'Unnamed signal')}</strong>
        {signal.observed_value_direction && <p>Observed value: {readable(signal.observed_value_direction)}</p>}
        {signal.attribution_direction && <p>Model attribution: {readable(signal.attribution_direction)}</p>}
        {signal.explanation_provenance?.method === 'heuristic_deviation_fallback' && <p>Heuristic deviation; not a model attribution.</p>}
        {signal.explanation_provenance?.method === 'tree_shap' && <p>Method: Tree SHAP.</p>}
        {!signal.observed_value_direction && !signal.attribution_direction && signal.description && <p>{signal.description}</p>}
      </li>)}</ul>}</>}
  </section>;
}
