# Model lifecycle

The tenant API now keeps a small, auditable release registry in PostgreSQL.
It is intentionally lighter than MLflow: the repository already has a frozen
serving artifact and evaluation reports, so the first operational boundary is
to make release identity, artifact integrity, and promotion state explicit.

## Release record

`ModelVersion` records are organization-scoped and contain the release version,
an optional SHA-256 artifact checksum, the feature-schema version, the
lifecycle stage, promotion evidence, and the creation timestamp. Administrators
register releases as `candidate`; registration does not change the model loaded
by serving.

## Controlled promotion

```text
candidate -> validated -> production -> archived
candidate -------------------------> archived
validated -------------------------> archived
```

Only administrators can promote a release. Promotion is fail-closed and stores
the evidence with the release:

- `validated` requires `validation_pr_auc >= 0.90`, `high_precision >= 0.95`,
  and `artifact_verified: true`.
- `production` requires the same checks plus `p95_latency_ms <= 100`.

These are acceptance thresholds, not claims about live performance. Promoting a
release to `production` archives the previous production release in the same
organization. Every registration and stage change writes a tenant audit event.

Endpoints:

- `GET /api/v1/model-versions`
- `POST /api/v1/model-versions`
- `POST /api/v1/model-versions/{id}/evaluation` (record generated evidence)
- `POST /api/v1/model-versions/{id}/stage`
- `POST /api/v1/model-versions/{id}/rollback` (archived release + fresh production evidence)
- `POST /api/v1/model-versions/{id}/monitoring` (record drift/quality snapshot)
- `GET /api/v1/model-versions/{id}/monitoring` and `/monitoring/summary`
- `POST /api/v1/model-versions/{id}/monitoring/retention` (dry-run by default; explicit execution required)
- `GET /api/v1/monitoring-notifications` (tenant-scoped outbox state)
- `GET /api/v1/monitoring-notifications/summary` (delivery counts and latest failure)

The monitoring summary classifies configured metrics as `ok`, `warning`, or
`critical`. Current policies flag PSI drift at `0.10`/`0.20` and quality
regression when high-tier precision falls to `0.95`/`0.90` or PR-AUC falls to
`0.90`/`0.85`. Unknown metrics are returned as `unconfigured` so they cannot
silently appear healthy.

Generate the report from the frozen artifact and chronological validation split
with:

```bash
python evaluation/promotion_report.py --output evaluation/promotion_evidence.json
```

The resulting `promotion-evidence-v1` document includes the artifact digest,
validation PR-AUC, high-tier precision, and measured p95 inference latency.
Administrators record that document against the matching registered release;
stage transitions can then consume the stored evidence without manually
retyping metrics.

The source-controlled OpenAPI document is the contract for request and
response shapes.

## Current boundary

The API now records and checks promotion evidence, provides a controlled,
audited rollback intent, stores tenant-scoped drift/quality observations, and
classifies alert states. It does not execute training or switch a live artifact
automatically. Retention is tenant-scoped and safe by default: requests return
a match count unless `execute: true` is explicitly supplied, and executed
deletions are audited. Remaining MLOps work is notification delivery and
production dashboard integration.

Warning and critical snapshots enqueue a durable notification outbox record.
`backend.monitoring_notifications` delivers pending records to the optional
`MONITORING_ALERT_WEBHOOK_URL` with bounded retries; Compose runs it as a
separate worker. Set `MONITORING_ALERT_WEBHOOK_PROVIDER` to `generic`, `slack`,
or `teams` to select the payload template. If the URL is unset, alerts remain
pending rather than being silently discarded. Delivery counts, attempt counts,
and latest errors are exposed through the notification summary endpoint.
