# Deployment validation

The repository includes [`scripts/validate_deployment.py`](../scripts/validate_deployment.py)
for a dependency-free public smoke check. It performs unauthenticated GET
requests only; it does not accept or print database, API, or account secrets.

## Latest observed run

Verified on **2026-12-10** against the configured deployments:

- API: `https://ai-risk-manager-4048.onrender.com`
- Frontend: `https://ai-risk-manager-iota.vercel.app`
- Result: **pass** with a 30-second request timeout.
- Checks: API `/health` (`200`, `ok`), `/ready` (`200`, `ready`),
  `/api/v1/openapi.json` (`200`, OpenAPI `3.1.0`), all five response-hardening
  headers, and frontend root (`200`).

Run it again after any deployment or provider configuration change:

```powershell
python scripts/validate_deployment.py `
  --api-url https://ai-risk-manager-4048.onrender.com `
  --frontend-url https://ai-risk-manager-iota.vercel.app `
  --timeout 30
```

This record is a point-in-time smoke result, not a capacity, backup, recovery,
or security audit. Render cold starts can exceed a shorter timeout, so the
production check uses 30 seconds.
