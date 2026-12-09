# Model lifecycle

The tenant API now keeps a small, auditable release registry in PostgreSQL.
It is intentionally lighter than MLflow: the repository already has a frozen
serving artifact and evaluation reports, so the first operational boundary is
to make release identity, artifact integrity, and promotion state explicit.

## Release record

`ModelVersion` records are organization-scoped and contain the release version,
an optional SHA-256 artifact checksum, the feature-schema version, the
lifecycle stage, and the creation timestamp. Administrators register releases
as `candidate`; registration does not change the model loaded by serving.

## Controlled promotion

```text
candidate -> validated -> production -> archived
candidate -------------------------> archived
validated -------------------------> archived
```

Only administrators can promote a release. Promoting a release to
`production` archives the previous production release in the same
organization. Every registration and stage change writes a tenant audit event.

Endpoints:

- `GET /api/v1/model-versions`
- `POST /api/v1/model-versions`
- `POST /api/v1/model-versions/{id}/stage`

The source-controlled OpenAPI document is the contract for request and
response shapes.

## Current boundary

This registry is not yet a complete automated promotion gate. It does not
execute training, compare evaluation reports, measure serving latency, or
switch a live artifact automatically. The next MLOps milestone should attach
reproducible evaluation and monitoring evidence to a candidate before an
administrator promotes it, then add rollback and drift/quality snapshots.
