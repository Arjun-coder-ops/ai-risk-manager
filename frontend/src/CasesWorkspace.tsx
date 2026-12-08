import { useEffect, useState, type FormEvent } from 'react';
import { api, ApiError } from './api';
import { AssessmentEvidence } from './AssessmentEvidence';
import { FeedbackPanel } from './FeedbackPanel';

type Case = { id: string; merchant_id: string; risk_assessment_id: string; risk_score: number; risk_level: string; model_version: string; policy_version: string; status: string; version: number; priority: string; assigned_user_id: string | null; final_decision: string | null; created_at: string };
type Event = { id: string; event_type: string; actor_user_id: string | null; payload: Record<string, unknown>; created_at: string };
type Member = { user_id: string; email: string; role: string; is_active: boolean };
type CasePage = { cases: Case[]; pagination: { page: number; total: number; total_pages: number } };
const transitions: Record<string, string[]> = { OPEN: ['IN_REVIEW', 'ESCALATED', 'RESOLVED', 'FALSE_POSITIVE'], IN_REVIEW: ['ESCALATED', 'RESOLVED', 'FALSE_POSITIVE'], ESCALATED: ['IN_REVIEW', 'RESOLVED', 'FALSE_POSITIVE'] };
const label = (value: string) => value.toLowerCase().replaceAll('_', ' ');
const date = (value: string) => { const parsed = new Date(value); return Number.isNaN(parsed.getTime()) ? value : parsed.toLocaleString(); };

export function CasesWorkspace({ token, role, userId, onExpired, initialCaseId = null }: { token: string; role: string; userId: string; onExpired: () => void; initialCaseId?: string | null }) {
  const [page, setPage] = useState(1);
  const [list, setList] = useState<CasePage | null>(null);
  const [listError, setListError] = useState('');
  const [listLoading, setListLoading] = useState(true);
  const [listRefresh, setListRefresh] = useState(0);
  const [selected, setSelected] = useState<string | null>(initialCaseId);
  const [detail, setDetail] = useState<Case | null>(null);
  const [events, setEvents] = useState<Event[]>([]);
  const [detailError, setDetailError] = useState('');
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailRefresh, setDetailRefresh] = useState(0);
  const [note, setNote] = useState('');
  const [nextStatus, setNextStatus] = useState('');
  const [decision, setDecision] = useState('');
  const [transitionNote, setTransitionNote] = useState('');
  const [actionError, setActionError] = useState('');
  const [notice, setNotice] = useState('');
  const [busy, setBusy] = useState(false);
  const [conflict, setConflict] = useState(false);
  const [members, setMembers] = useState<Member[] | null>(null);
  const [membersError, setMembersError] = useState('');
  const [membersReload, setMembersReload] = useState(0);
  const [assignee, setAssignee] = useState('');
  const canEdit = ['admin', 'analyst', 'investigator'].includes(role);
  const headers = { Authorization: `Bearer ${token}` };

  useEffect(() => {
    const controller = new AbortController();
    setListLoading(true); setListError(''); setList(null);
    api<CasePage>(`/api/v1/cases?page=${page}&limit=25`, { headers: { Authorization: `Bearer ${token}` }, signal: controller.signal })
      .then(setList).catch((err: unknown) => {
        if (controller.signal.aborted) return;
        if (err instanceof ApiError && err.status === 401) { onExpired(); return; }
        setListError(err instanceof Error ? err.message : 'Cases could not be loaded.');
      }).finally(() => { if (!controller.signal.aborted) setListLoading(false); });
    return () => controller.abort();
  }, [token, page, listRefresh, onExpired]);

  useEffect(() => {
    if (!selected) return;
    const controller = new AbortController();
    const options = { headers: { Authorization: `Bearer ${token}` }, signal: controller.signal };
    setDetailLoading(true); setDetailError(''); setDetail(null); setEvents([]);
    Promise.all([api<Case>(`/api/v1/cases/${encodeURIComponent(selected)}`, options), api<{ events: Event[] }>(`/api/v1/cases/${encodeURIComponent(selected)}/events`, options)])
      .then(([item, history]) => { setDetail(item); setAssignee(item.assigned_user_id || ''); setEvents(history.events); setConflict(false); })
      .catch((err: unknown) => {
        if (controller.signal.aborted) return;
        if (err instanceof ApiError && err.status === 401) { onExpired(); return; }
        setDetailError(err instanceof Error ? err.message : 'Case details could not be loaded.');
      }).finally(() => { if (!controller.signal.aborted) setDetailLoading(false); });
    return () => controller.abort();
  }, [selected, token, detailRefresh, onExpired]);

  useEffect(() => {
    if (role !== 'admin' || !selected) return;
    const controller = new AbortController();
    setMembers(null); setMembersError('');
    api<{ members: Member[] }>('/api/v1/members', { headers: { Authorization: `Bearer ${token}` }, signal: controller.signal })
      .then(result => { if (!controller.signal.aborted) setMembers(result.members.filter(member => member.is_active)); })
      .catch((err: unknown) => {
        if (controller.signal.aborted) return;
        if (err instanceof ApiError && err.status === 401) { onExpired(); return; }
        setMembersError(err instanceof Error ? err.message : 'Members could not be loaded.');
      });
    return () => controller.abort();
  }, [selected, token, role, onExpired, membersReload]);

  function selectCase(id: string) { setSelected(id); setNote(''); setNextStatus(''); setDecision(''); setTransitionNote(''); setActionError(''); setNotice(''); setConflict(false); }
  function refresh() { setDetailRefresh(n => n + 1); setListRefresh(n => n + 1); }
  async function submit(event: FormEvent, kind: 'comment' | 'transition' | 'assignment') {
    event.preventDefault();
    if (!detail || busy || conflict) return;
    const terminal = nextStatus === 'RESOLVED' || nextStatus === 'FALSE_POSITIVE';
    const body = kind === 'comment' ? { note: note.trim() } : kind === 'assignment' ? { assigned_user_id: assignee || null, expected_version: detail.version } : { status: nextStatus, expected_version: detail.version, ...(transitionNote.trim() ? { note: transitionNote.trim() } : {}), ...(terminal ? { final_decision: decision.trim() } : {}) };
    if ((kind === 'comment' && !note.trim()) || (kind === 'transition' && (!nextStatus || (terminal && (!decision.trim() || !transitionNote.trim()))))) { setActionError('Complete the required fields.'); return; }
    setBusy(true); setActionError(''); setNotice('');
    try {
      await api(`/api/v1/cases/${encodeURIComponent(detail.id)}/${kind === 'comment' ? 'comments' : kind === 'assignment' ? 'assignment' : 'transitions'}`, { method: 'POST', headers: { ...headers, 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
      setNote(''); setNextStatus(''); setDecision(''); setTransitionNote('');
      setNotice(kind === 'comment' ? 'Comment added.' : kind === 'assignment' ? 'Assignment updated.' : 'Case status updated.'); refresh();
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) { onExpired(); return; }
      if (err instanceof ApiError && err.status === 409) { setConflict(true); setActionError('This case changed. Refresh its details before making another update.'); }
      else if (!(err instanceof ApiError) || err.status >= 500) { setConflict(true); setActionError('The outcome is unknown. Refresh the case before trying again.'); }
      else setActionError(err.message);
    } finally { setBusy(false); }
  }

  return <main className="main-content" id="investigations"><div className="heading"><div><p className="eyebrow">YOUR ORGANIZATION</p><h1>Investigations<span className="period">.</span></h1><p className="muted">Review cases, record context, and track decisions.</p></div></div>
    <div className="case-layout"><section className="directory" aria-labelledby="cases-title"><div className="section-head"><div><h2 id="cases-title">Case queue</h2><p className="muted">Organization-scoped cases</p></div>{list && <span className="count">{list.pagination.total} {list.pagination.total === 1 ? 'case' : 'cases'}</span>}</div>
      {listLoading && <div className="state" role="status">Loading cases…</div>}{listError && <div className="state" role="alert"><strong>Unable to load cases</strong><p>{listError}</p><button className="secondary" onClick={() => setListRefresh(n => n + 1)}>Try again</button></div>}
      {list && list.cases.length === 0 && <div className="state"><strong>{page > 1 ? 'No cases on this page' : 'No cases yet'}</strong><p>Cases appear here when investigations are created.</p>{page > 1 && <button className="secondary" onClick={() => setPage(page - 1)}>Previous page</button>}</div>}
      {list && list.cases.length > 0 && <><ul className="case-list">{list.cases.map(item => <li key={item.id}><button disabled={busy} className={selected === item.id ? 'case-choice selected' : 'case-choice'} onClick={() => selectCase(item.id)} aria-pressed={selected === item.id}><span><strong>{item.merchant_id}</strong><small>Opened {date(item.created_at)}</small></span><span className="case-meta"><span className="case-status">{label(item.status)}</span><small>{label(item.risk_level)} risk</small></span></button></li>)}</ul><div className="pagination"><span>Page {list.pagination.page} of {list.pagination.total_pages}</span><div><button className="secondary" disabled={busy || page <= 1} onClick={() => setPage(page - 1)}>Previous</button><button className="secondary" disabled={busy || page >= list.pagination.total_pages} onClick={() => setPage(page + 1)}>Next</button></div></div></>}
    </section><section className="directory case-detail" aria-labelledby="case-detail-title"><div className="section-head"><div><h2 id="case-detail-title">Case details</h2><p className="muted">Risk summary and investigation history</p></div></div>
      {!selected && <div className="state">Select a case to review its details.</div>}{detailLoading && <div className="state" role="status">Loading case details…</div>}{detailError && <div className="state" role="alert"><strong>Unable to load case</strong><p>{detailError}</p><button className="secondary" onClick={() => setDetailRefresh(n => n + 1)}>Try again</button></div>}
      {detail && <div className="case-body"><div className="case-heading"><div><p className="eyebrow">MERCHANT</p><h3>{detail.merchant_id}</h3><p className="mono">Case {detail.id}</p></div><span className="case-status">{label(detail.status)}</span></div><dl className="case-facts"><div><dt>Risk level</dt><dd>{label(detail.risk_level)}</dd></div><div><dt>Model score</dt><dd>{detail.risk_score}</dd></div><div><dt>Model version</dt><dd>{detail.model_version}</dd></div><div><dt>Policy version</dt><dd>{detail.policy_version}</dd></div>{detail.final_decision && <div><dt>Final decision</dt><dd>{detail.final_decision}</dd></div>}</dl>
        <div className="assignment-summary"><strong>Assigned to:</strong> {detail.assigned_user_id ? members?.find(member => member.user_id === detail.assigned_user_id)?.email || detail.assigned_user_id : 'Unassigned'}</div>
        {canEdit && <form className="case-form" onSubmit={e => submit(e, 'assignment')}><h3>Case assignment</h3>
          {role === 'admin' && membersError ? <div className="error" role="alert">{membersError} <button type="button" className="secondary" onClick={() => setMembersReload(n => n + 1)}>Retry members</button></div> : <><label htmlFor="assignee">Assign case to</label><select id="assignee" value={assignee} onChange={e => setAssignee(e.target.value)} disabled={busy || conflict || (role === 'admin' && !members)}><option value="">Unassigned</option>{role === 'admin' ? members?.map(member => <option key={member.user_id} value={member.user_id}>{member.email} ({member.role})</option>) : <option value={userId}>Myself</option>}{assignee && assignee !== userId && !members?.some(member => member.user_id === assignee) && <option value={assignee} disabled>Current assignee ({assignee})</option>}</select>{role === 'admin' && !members && <p className="muted" role="status">Loading members…</p>}<button className="secondary" type="submit" disabled={busy || conflict || (role === 'admin' && !members) || assignee === (detail.assigned_user_id || '')}>Update assignment</button></>}
        </form>}
        <AssessmentEvidence id={detail.risk_assessment_id} token={token} onExpired={onExpired} /><FeedbackPanel id={detail.risk_assessment_id} token={token} role={role} onExpired={onExpired} />
        <h3>Activity</h3>{events.length === 0 ? <p className="muted">No activity recorded yet.</p> : <ol className="timeline">{events.map(item => <li key={item.id}><strong>{label(item.event_type.replace('case.', ''))}</strong><time>{date(item.created_at)}</time>{typeof item.payload.note === 'string' && item.payload.note && <p>{item.payload.note}</p>}{typeof item.payload.status === 'string' && <p>Status: {label(item.payload.status)}</p>}{typeof item.payload.final_decision === 'string' && <p>Decision: {item.payload.final_decision}</p>}{item.event_type === 'case.assignment_changed' && <p>Assigned to: {typeof item.payload.assigned_user_id === 'string' ? members?.find(member => member.user_id === item.payload.assigned_user_id)?.email || item.payload.assigned_user_id : 'Unassigned'}</p>}<small>Actor: {item.actor_user_id || 'System'}</small></li>)}</ol>}
        {notice && <p className="success" role="status">{notice}</p>}{actionError && <div className="error" role="alert">{actionError}{conflict && <p><button className="secondary" onClick={refresh}>Refresh case</button></p>}</div>}
        {!canEdit ? <p className="muted">Your role has read-only access to this case.</p> : <><form className="case-form" onSubmit={e => submit(e, 'comment')}><h3>Add a comment</h3><label htmlFor="case-note">Comment</label><textarea id="case-note" maxLength={2000} required value={note} onChange={e => setNote(e.target.value)} /><button className="secondary" type="submit" disabled={busy || conflict}>Add comment</button></form>
        {(transitions[detail.status] || []).length > 0 && <form className="case-form" onSubmit={e => submit(e, 'transition')}><h3>Change status</h3><label htmlFor="next-status">New status</label><select id="next-status" required value={nextStatus} onChange={e => setNextStatus(e.target.value)}><option value="">Select a status</option>{transitions[detail.status].map(status => <option key={status} value={status}>{label(status)}</option>)}</select>{(nextStatus === 'RESOLVED' || nextStatus === 'FALSE_POSITIVE') && <><label htmlFor="decision">Final decision</label><input id="decision" maxLength={64} required value={decision} onChange={e => setDecision(e.target.value)} /></>}<label htmlFor="transition-note">Decision note {(nextStatus === 'RESOLVED' || nextStatus === 'FALSE_POSITIVE') ? '(required)' : '(optional)'}</label><textarea id="transition-note" maxLength={2000} required={nextStatus === 'RESOLVED' || nextStatus === 'FALSE_POSITIVE'} value={transitionNote} onChange={e => setTransitionNote(e.target.value)} /><button className="secondary" type="submit" disabled={busy || conflict}>Update status</button></form>}</>}
      </div>}
    </section></div></main>;
}
