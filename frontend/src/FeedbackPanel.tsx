import { useEffect, useState, type FormEvent } from 'react';
import { api, ApiError } from './api';

type Feedback = {
  id: string;
  risk_assessment_id: string;
  label: string;
  notes: string;
  submitted_by_user_id: string;
  verified: boolean;
  verified_by_user_id: string | null;
  verified_at: string | null;
  created_at: string;
};

const canSubmit = (role: string) => ['admin', 'analyst', 'investigator'].includes(role);
const readable = (value: string) => value.toLowerCase().replaceAll('_', ' ');

export function FeedbackPanel({ id, token, role, onExpired }: { id: string; token: string; role: string; onExpired: () => void }) {
  const [feedback, setFeedback] = useState<Feedback[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [reload, setReload] = useState(0);
  const [label, setLabel] = useState('INCONCLUSIVE');
  const [notes, setNotes] = useState('');
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState('');

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true); setError('');
    api<{ feedback: Feedback[] }>(`/api/v1/risk-assessments/${encodeURIComponent(id)}/feedback`, { headers: { Authorization: `Bearer ${token}` }, signal: controller.signal })
      .then(result => { if (!controller.signal.aborted) setFeedback(Array.isArray(result.feedback) ? result.feedback : []); })
      .catch((err: unknown) => {
        if (controller.signal.aborted) return;
        if (err instanceof ApiError && err.status === 401) { onExpired(); return; }
        setError(err instanceof Error ? err.message : 'Human feedback could not be loaded.');
      }).finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [id, token, onExpired, reload]);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (busy || !notes.trim()) return;
    setBusy(true); setError(''); setNotice('');
    try {
      const result = await api<Feedback>(`/api/v1/risk-assessments/${encodeURIComponent(id)}/feedback`, {
        method: 'POST', headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
        body: JSON.stringify({ label, notes: notes.trim() }),
      });
      setFeedback(items => [result, ...items.filter(item => item.id !== result.id)]);
      setNotes(''); setNotice(result.verified ? 'Feedback recorded and verified.' : 'Feedback recorded for administrator verification.');
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) { onExpired(); return; }
      setError(err instanceof Error ? err.message : 'Feedback could not be saved.');
    } finally { setBusy(false); }
  }

  async function verify(item: Feedback) {
    if (busy) return;
    setBusy(true); setError(''); setNotice('');
    try {
      const result = await api<Feedback>(`/api/v1/feedback/${encodeURIComponent(item.id)}/verify`, { method: 'POST', headers: { Authorization: `Bearer ${token}` } });
      setFeedback(items => items.map(current => current.id === result.id ? result : current));
      setNotice('Feedback verified.');
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) { onExpired(); return; }
      setError(err instanceof Error ? err.message : 'Feedback could not be verified.');
    } finally { setBusy(false); }
  }

  return <section className="feedback-panel" aria-labelledby={`feedback-title-${id}`}>
    <div className="section-head"><div><h3 id={`feedback-title-${id}`}>Human feedback</h3><p className="muted">Record the investigation outcome separately from the model assessment.</p></div></div>
    {loading && <p className="muted" role="status">Loading feedback…</p>}
    {error && <div className="error" role="alert"><strong>Feedback unavailable.</strong><p>{error}</p><button className="secondary" onClick={() => setReload(value => value + 1)}>Retry feedback</button></div>}
    {!loading && !error && feedback.length === 0 && <p className="muted">No human feedback has been recorded.</p>}
    {feedback.length > 0 && <ul className="feedback-list">{feedback.map(item => <li key={item.id} className="feedback-card"><div><strong>{readable(item.label)}</strong><span className={item.verified ? 'feedback-status verified' : 'feedback-status'}>{item.verified ? 'Verified' : 'Pending verification'}</span></div><p>{item.notes}</p><small>Submitted by {item.submitted_by_user_id}</small>{role === 'admin' && !item.verified && <button className="secondary" type="button" disabled={busy} onClick={() => verify(item)}>Verify feedback</button>}</li>)}</ul>}
    {canSubmit(role) && <form className="feedback-form" onSubmit={submit}><label htmlFor={`feedback-label-${id}`}>Outcome</label><select id={`feedback-label-${id}`} value={label} onChange={event => setLabel(event.target.value)} disabled={busy}><option value="CONFIRMED_FRAUD">Confirmed fraud</option><option value="FALSE_POSITIVE">False positive</option><option value="INCONCLUSIVE">Inconclusive</option></select><label htmlFor={`feedback-notes-${id}`}>Notes</label><textarea id={`feedback-notes-${id}`} required minLength={1} maxLength={2000} value={notes} onChange={event => setNotes(event.target.value)} disabled={busy} /><button className="secondary" type="submit" disabled={busy || !notes.trim()}>{busy ? 'Saving…' : 'Record feedback'}</button></form>}
    {!canSubmit(role) && <p className="muted">Your role can view feedback but cannot submit or verify it.</p>}
    {notice && <p className="success" role="status">{notice}</p>}
  </section>;
}
