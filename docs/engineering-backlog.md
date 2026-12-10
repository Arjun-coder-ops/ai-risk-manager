# Engineering backlog

This is a working status, not a claim that the platform is production-ready or
that any master-prompt phase is fully complete. Update it when a milestone is
verified. The current evaluation data is synthetic.

## In place, with further work required

- Merchant-day validation, keyed feature processing, chronological splits,
  synthetic-data provenance, and reproducible baseline evidence.
- Classical and deep-learning experiments, synthetic out-of-distribution and
  robustness reports, calibration comparisons, explanations, and policy
  analysis. These do not establish real-world fraud performance.
- Tenant-scoped persistence, migrations, authentication and roles, batch
  ingestion, risk assessments, cases, feedback, and audit events. The FastAPI
  migration is incremental; remaining routes still run through Flask.
- Case assignment and status updates use optimistic versions, with optional
  client-supplied `expected_version`; clients must send it to detect stale edits
  made before their request begins.
- Model SHA-256 verification before serving and frozen-model evaluation. A
  trusted digest is not a model signature or a full release registry.
- Tenant-scoped model release registry with checksum/schema metadata, controlled
  promotion stages, single-production enforcement, reproducible evidence
  reports, evidence gates, audit events, drift/quality snapshots, deterministic
  alert classification, audited retention previews/execution, and a durable
  webhook notification outbox with retry tracking, provider templates, and
  delivery summary observability.
- GitHub Actions checks for API regressions, selected data-integrity and
  evaluation boundaries, PostgreSQL membership concurrency, and the production
  container build. A manual workflow dispatch can also run the hosted smoke
  validator when repository deployment variables are configured. This does not
  establish production scale.
- A dependency-free hosted deployment validator checks public liveness,
  readiness, the versioned OpenAPI document, and API security headers. It is a
  repeatable check, but it still requires a live deployment run to produce
  deployment evidence.

## Priority work

1. **Correctness and security:** case transitions in the React investigation
   workspace now submit the case version; review remaining concurrency paths and each migrated route's
   authorization and data isolation. Make audit
   retention and tamper-evidence explicit and verifiable.
2. **Backend workflow:** continue moving remaining ingestion, assessment,
   case, and feedback routes to FastAPI with contract and isolation tests.
   Preserve the functional compatibility surface until replacements are tested.
3. **ML lifecycle:** connect provider templates to an approved production
   notification destination and add operational dashboards around delivery.
   Record real operational measurements rather than inventing them.
4. **Product frontend:** continue using ECC's local frontend design guidance
   for the requested information architecture and screens; implement
   accessible, responsive frontend workflows against real APIs or explicitly
   labeled demonstration data. Expand the investigation browser workflow beyond
   the synthetic, temporary-database case and complete accessibility checks.
5. **Quality gates:** broaden CI to formatting, linting, types, full tests,
   frontend build, security scanning, container build, and relevant ML smoke
   tests as those components become available.
6. **Deployment and observability:** validate a real deployment with durable
   storage, secrets, monitoring, backup, and recovery. Local Compose files and
   health checks alone are not evidence of a public deployment.
7. **External validation and presentation:** investigate a suitable licensed
   external dataset and evaluate it only if its labels and merchant-level
   semantics support the task. Otherwise retain and disclose the synthetic
   benchmark limitation. Complete the model/data cards, architecture and
   operations documentation, verified demo, and final evidence-backed review.

## Constraints

- A verified hosted deployment requires an accessible hosting account and
  appropriate configuration; no hosting provider or credentials are assumed.
- Real-world validation depends on suitable data and rights to use it; a
  synthetic benchmark cannot substitute for external evidence.
- The 9.5/10 target is aspirational until the critical acceptance criteria and
  weighted assessment in the master prompt are supported by evidence.
