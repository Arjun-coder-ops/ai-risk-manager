"""Compatibility tests for the incremental FastAPI/ASGI gateway."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import json
import logging

import httpx
import pytest
from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError
from werkzeug.security import generate_password_hash

from backend.asgi import app, legacy_app_module
from backend.auth import issue_access_token
from backend.database import configure_database, create_schema, get_session
from backend.models import AuditEvent, IngestionBatch, Membership, Merchant, Organization, User
from backend.schemas import ErrorResponse, HealthResponse, PrincipalResponse, ReadinessChecks, ReadinessResponse, TokenResponse


def asgi_request(
    path: str,
    *,
    method: str = "GET",
    headers: dict[str, str] | None = None,
    json: dict | None = None,
) -> httpx.Response:
    async def request() -> httpx.Response:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            return await client.request(method, path, headers=headers, json=json)

    return asyncio.run(request())


def asgi_get(path: str, *, headers: dict[str, str] | None = None) -> httpx.Response:
    return asgi_request(path, headers=headers)


@pytest.fixture
def native_principal(tmp_path):
    configure_database(f"sqlite:///{(tmp_path / 'native-auth.db').as_posix()}")
    create_schema()
    config_keys = ("JWT_SECRET", "AUTH_RATE_LIMIT_PER_MINUTE", "RATE_LIMIT_WINDOW_SECONDS", "ALLOW_BOOTSTRAP_REGISTRATION")
    previous_config = {key: legacy_app_module.app.config.get(key) for key in config_keys}
    legacy_app_module.app.config.update(
        JWT_SECRET="native-asgi-test-secret-that-is-longer-than-thirty-two-characters",
        AUTH_RATE_LIMIT_PER_MINUTE=30,
        RATE_LIMIT_WINDOW_SECONDS=60,
        ALLOW_BOOTSTRAP_REGISTRATION=True,
    )
    legacy_app_module.app.extensions["rate_limiter"].clear()
    session = get_session()
    try:
        organization = Organization(name="Native Test Organization", slug="native-test")
        user = User(email="native-admin@example.test", password_hash=generate_password_hash("test-password"))
        session.add_all([organization, user])
        session.flush()
        membership = Membership(organization_id=organization.id, user_id=user.id, role="admin")
        session.add(membership)
        session.commit()
        with legacy_app_module.app.app_context():
            token = issue_access_token(user, membership)
        yield {"token": token, "organization_id": organization.id, "user_id": user.id}
    finally:
        session.close()
        legacy_app_module.app.extensions["rate_limiter"].clear()
        legacy_app_module.app.config.update(previous_config)
        configure_database()


def test_fastapi_gateway_serves_swagger_for_the_existing_tenant_contract():
    docs = asgi_get("/api/v1/docs")
    assert docs.status_code == 200
    assert "/api/v1/openapi.json" in docs.text

    contract = asgi_get("/api/v1/openapi.json")
    assert contract.status_code == 200
    assert contract.json()["openapi"] == "3.1.0"


def test_fastapi_gateway_preserves_flask_liveness_route():
    async def request() -> httpx.Response:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            return await client.get("/health", headers={"X-Request-ID": "native-asgi-12345678"})

    response = asyncio.run(request())
    assert response.status_code in {200, 503}
    health = HealthResponse.model_validate(response.json())
    assert health.status in {"ok", "degraded"}
    if health.status == "degraded":
        assert "model_version" not in response.json()
    assert response.headers["X-Request-ID"] == "native-asgi-12345678"
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["X-Frame-Options"] == "DENY"
    assert response.headers["Referrer-Policy"] == "no-referrer"
    assert response.headers["Permissions-Policy"] == "camera=(), geolocation=(), microphone=()"
    assert response.headers["Cross-Origin-Resource-Policy"] == "same-site"


def test_native_fastapi_readiness_uses_the_strict_response_contract():
    response = asgi_get("/ready")
    assert response.status_code in {200, 503}
    validated = ReadinessResponse.model_validate(response.json())
    assert isinstance(validated.checks.risk_engine, bool)
    assert isinstance(validated.checks.database, bool)


def test_native_auth_me_revalidates_membership_and_uses_the_error_envelope(native_principal):
    anonymous = asgi_get("/api/v1/auth/me", headers={"X-Request-ID": "native-auth-request-1"})
    assert anonymous.status_code == 401
    assert ErrorResponse.model_validate(anonymous.json()).reason == "A Bearer access token is required."
    assert anonymous.headers["X-Request-ID"] == "native-auth-request-1"

    authenticated = asgi_get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {native_principal['token']}", "X-Request-ID": "native-auth-request-2"},
    )
    assert authenticated.status_code == 200
    principal = PrincipalResponse.model_validate(authenticated.json())
    assert principal.user_id == native_principal["user_id"]
    assert principal.organization_id == native_principal["organization_id"]
    assert principal.role == "admin"
    assert authenticated.headers["X-RateLimit-Remaining"] == "28"

    session = get_session()
    try:
        session.get(User, native_principal["user_id"]).is_active = False
        session.commit()
    finally:
        session.close()
    revoked = asgi_get("/api/v1/auth/me", headers={"Authorization": f"Bearer {native_principal['token']}"})
    assert revoked.status_code == 401
    assert ErrorResponse.model_validate(revoked.json()).reason == "Access token no longer has an active membership."


def test_native_registration_and_login_use_strict_typed_contracts(native_principal):
    payload = {
        "email": "new-admin@example.test",
        "password": "a-long-native-test-password",
        "organization_name": "New Native Organization",
        "organization_slug": "new-native-org",
    }
    created = asgi_request("/api/v1/auth/register", method="POST", json=payload)
    assert created.status_code == 201
    created_token = TokenResponse.model_validate(created.json())
    assert created_token.token_type == "Bearer"
    assert created_token.user.role == "admin"

    logged_in = asgi_request(
        "/api/v1/auth/login",
        method="POST",
        json={
            "email": payload["email"],
            "password": payload["password"],
            "organization_slug": payload["organization_slug"],
        },
    )
    assert logged_in.status_code == 200
    assert TokenResponse.model_validate(logged_in.json()).organization.slug == payload["organization_slug"]

    malformed = asgi_request(
        "/api/v1/auth/login",
        method="POST",
        json={"email": payload["email"], "password": payload["password"], "organization_slug": payload["organization_slug"], "extra": "no"},
    )
    assert malformed.status_code == 422
    assert ErrorResponse.model_validate(malformed.json()).reason == "Request validation failed."


def test_native_auth_cors_preflight_remains_allowlisted():
    allowed = asgi_request(
        "/api/v1/auth/me",
        method="OPTIONS",
        headers={"Origin": "http://localhost:3000", "Access-Control-Request-Method": "GET"},
    )
    assert allowed.status_code == 200
    assert allowed.headers["Access-Control-Allow-Origin"] == "http://localhost:3000"

    rejected = asgi_request(
        "/api/v1/auth/me",
        method="OPTIONS",
        headers={"Origin": "https://untrusted.example", "Access-Control-Request-Method": "GET"},
    )
    assert rejected.status_code == 400
    assert "Access-Control-Allow-Origin" not in rejected.headers


def test_native_auth_rate_limit_returns_a_controlled_error(native_principal, monkeypatch):
    monkeypatch.setitem(legacy_app_module.app.config, "AUTH_RATE_LIMIT_PER_MINUTE", 1)
    legacy_app_module.app.extensions["rate_limiter"].clear()

    first = asgi_get("/api/v1/auth/me")
    blocked = asgi_get("/api/v1/auth/me")

    assert first.status_code == 401
    assert blocked.status_code == 429
    assert ErrorResponse.model_validate(blocked.json()).reason == "Rate limit exceeded. Retry later."
    assert int(blocked.headers["Retry-After"]) >= 1
    assert blocked.headers["X-RateLimit-Remaining"] == "0"


def test_native_member_routes_enforce_tenant_roles_and_revoke_access(native_principal):
    admin_headers = {"Authorization": f"Bearer {native_principal['token']}"}
    candidate = asgi_request(
        "/api/v1/auth/register",
        method="POST",
        json={
            "email": "member@example.test",
            "password": "a-long-native-test-password",
            "organization_name": "Other Organization",
            "organization_slug": "other-organization",
        },
    )
    assert candidate.status_code == 201
    candidate_data = candidate.json()
    candidate_id = candidate_data["user"]["id"]
    other_headers = {"Authorization": f"Bearer {candidate_data['access_token']}"}

    assert asgi_get("/api/v1/members").status_code == 401
    assert asgi_request(
        f"/api/v1/members/{native_principal['user_id']}", method="PATCH",
        headers=other_headers, json={"role": "viewer"},
    ).status_code == 404
    assert asgi_request(
        f"/api/v1/members/{native_principal['user_id']}", method="PATCH",
        headers=admin_headers, json={"role": "viewer"},
    ).status_code == 409

    granted = asgi_request(
        "/api/v1/members", method="POST", headers=admin_headers,
        json={"email": " MEMBER@example.test ", "role": "analyst"},
    )
    assert granted.status_code == 201
    assert granted.json()["user_id"] == candidate_id
    assert asgi_request(
        "/api/v1/members", method="POST", headers=admin_headers,
        json={"email": "member@example.test", "role": "analyst"},
    ).status_code == 409
    assert len(asgi_get("/api/v1/members", headers=admin_headers).json()["members"]) == 2

    login = asgi_request(
        "/api/v1/auth/login", method="POST",
        json={"email": "member@example.test", "password": "a-long-native-test-password", "organization_slug": "native-test"},
    )
    assert login.status_code == 200
    member_headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
    assert asgi_get("/api/v1/members", headers=member_headers).status_code == 403
    promoted = asgi_request(
        f"/api/v1/members/{candidate_id}", method="PATCH", headers=admin_headers, json={"role": "admin"},
    )
    assert promoted.status_code == 200
    assert asgi_get("/api/v1/members", headers=member_headers).status_code == 200
    assert asgi_request(f"/api/v1/members/{candidate_id}", method="DELETE", headers=admin_headers).status_code == 204
    assert asgi_get("/api/v1/auth/me", headers=member_headers).status_code == 401


def test_native_member_write_rate_limit_and_payload_validation(native_principal, monkeypatch):
    headers = {"Authorization": f"Bearer {native_principal['token']}"}
    malformed = asgi_request(
        "/api/v1/members", method="POST", headers=headers,
        json={"email": "member@example.test", "role": "analyst", "extra": True},
    )
    assert malformed.status_code == 422
    monkeypatch.setitem(legacy_app_module.app.config, "WRITE_RATE_LIMIT_PER_MINUTE", 1)
    legacy_app_module.app.extensions["rate_limiter"].clear()
    first = asgi_request(
        "/api/v1/members", method="POST", headers=headers,
        json={"email": "missing@example.test", "role": "viewer"},
    )
    blocked = asgi_request(
        "/api/v1/members", method="POST", headers=headers,
        json={"email": "missing@example.test", "role": "viewer"},
    )
    assert first.status_code == 404
    assert blocked.status_code == 429


def test_native_merchant_listing_matches_flask_and_isolates_tenants(native_principal):
    session = get_session()
    try:
        foreign = Organization(name="Foreign", slug="foreign-merchant-test")
        session.add(foreign)
        session.flush()
        session.add_all([
            Merchant(organization_id=native_principal["organization_id"], external_id="M003", display_name="Three"),
            Merchant(organization_id=native_principal["organization_id"], external_id="M001", display_name=None),
            Merchant(organization_id=native_principal["organization_id"], external_id="M002", display_name="Two"),
            Merchant(organization_id=foreign.id, external_id="FOREIGN", display_name="Secret"),
        ])
        viewer = User(email="merchant-viewer@example.test", password_hash=generate_password_hash("test-password"))
        foreign_viewer = User(email="foreign-viewer@example.test", password_hash=generate_password_hash("test-password"))
        session.add_all([viewer, foreign_viewer])
        session.flush()
        membership = Membership(organization_id=native_principal["organization_id"], user_id=viewer.id, role="viewer")
        foreign_membership = Membership(organization_id=foreign.id, user_id=foreign_viewer.id, role="viewer")
        session.add_all([membership, foreign_membership])
        session.commit()
        with legacy_app_module.app.app_context():
            token = issue_access_token(viewer, membership)
            foreign_token = issue_access_token(foreign_viewer, foreign_membership)
    finally:
        session.close()

    headers = {"Authorization": f"Bearer {token}", "X-Request-ID": "merchant-test-123"}
    assert asgi_get("/api/v1/merchants").status_code == 401
    paths = [
        "/api/v1/merchants", "/api/v1/merchants?page=2&limit=1",
        "/api/v1/merchants?page=99&limit=500", "/api/v1/merchants?limit=-9",
        "/api/v1/merchants?page=2&page=1&limit=1&limit=5",
        "/api/v1/merchants?page=0", "/api/v1/merchants?limit=bad",
    ]
    with legacy_app_module.app.test_client() as client:
        for path in paths:
            native = asgi_get(path, headers=headers)
            legacy = client.get(path, headers=headers)
            assert native.status_code == legacy.status_code
            assert native.json() == legacy.get_json()
            assert native.headers["X-Request-ID"] == "merchant-test-123"

    listing = asgi_get("/api/v1/merchants", headers=headers).json()
    assert [item["merchant_id"] for item in listing["merchants"]] == ["M001", "M002", "M003"]
    assert listing["pagination"] == {"page": 1, "limit": 50, "total": 3, "total_pages": 1}
    foreign_listing = asgi_get("/api/v1/merchants", headers={"Authorization": f"Bearer {foreign_token}"}).json()
    assert [item["merchant_id"] for item in foreign_listing["merchants"]] == ["FOREIGN"]
    assert foreign_listing["pagination"]["total"] == 1


def test_native_merchant_listing_handles_database_failure(native_principal, monkeypatch):
    from backend import asgi

    def unavailable():
        raise SQLAlchemyError("sensitive database detail")

    monkeypatch.setattr(asgi, "get_session", unavailable)
    response = asgi_get("/api/v1/merchants", headers={"Authorization": f"Bearer {native_principal['token']}"})
    assert response.status_code == 503
    assert response.json()["reason"] == "Merchant dependency is unavailable."
    assert "sensitive" not in response.text


def test_native_ingestion_status_preserves_contract_and_tenant_scope(native_principal):
    headers = {"Authorization": f"Bearer {native_principal['token']}", "X-Request-ID": "ingestion-test-123"}
    created = asgi_request(
        "/api/v1/ingestions/merchant-days", method="POST",
        headers={**headers, "Idempotency-Key": "asgi-ingestion-batch-1"},
        json={"observations": [{
            "merchant_id": "M1000", "date": "2026-01-01", "n_transactions": 10,
            "n_failed": 1, "avg_amount": 12.0, "amount_std": 2.0,
            "n_unique_users": 5, "n_new_users": 1, "n_devices": 5,
            "distinct_regions_seen": 2,
        }]},
    )
    assert created.status_code == 201, created.text
    batch_id = created.json()["id"]
    assert asgi_get(f"/api/v1/ingestions/{batch_id}").status_code == 401
    initial = asgi_get(f"/api/v1/ingestions/{batch_id}", headers=headers)
    assert initial.status_code == 200
    assert initial.json()["error_summary"] is None

    session = get_session()
    try:
        batch = session.get(IngestionBatch, batch_id)
        batch.status = "PARTIAL"
        batch.error_summary = {"source": "csv", "reported_errors": [{"line": 2, "reason": "invalid"}]}
        foreign_org = Organization(name="Foreign ingestion", slug="foreign-ingestion-test")
        foreign_user = User(email="foreign-ingestion@example.test", password_hash=generate_password_hash("test-password"))
        tenant_viewer = User(email="ingestion-viewer@example.test", password_hash=generate_password_hash("test-password"))
        session.add_all([foreign_org, foreign_user, tenant_viewer])
        session.flush()
        foreign_membership = Membership(organization_id=foreign_org.id, user_id=foreign_user.id, role="viewer")
        viewer_membership = Membership(organization_id=native_principal["organization_id"], user_id=tenant_viewer.id, role="viewer")
        session.add_all([foreign_membership, viewer_membership])
        session.commit()
        with legacy_app_module.app.app_context():
            foreign_token = issue_access_token(foreign_user, foreign_membership)
            viewer_token = issue_access_token(tenant_viewer, viewer_membership)
    finally:
        session.close()

    path = f"/api/v1/ingestions/{batch_id}"
    with legacy_app_module.app.test_client() as client:
        legacy = client.get(path, headers=headers)
    response = asgi_get(path, headers=headers)
    assert response.status_code == legacy.status_code == 200
    assert response.json() == legacy.get_json()
    assert response.json()["error_summary"]["source"] == "csv"
    assert response.headers["X-Request-ID"] == "ingestion-test-123"
    assert asgi_get(path, headers={"Authorization": f"Bearer {viewer_token}"}).json() == response.json()
    assert asgi_get(path, headers={"Authorization": f"Bearer {foreign_token}"}).status_code == 404
    assert asgi_get("/api/v1/ingestions/unknown", headers=headers).status_code == 404
    contract = asgi_get("/api/v1/openapi.json").json()
    assert contract["components"]["schemas"]["IngestionBatch"]["properties"]["error_summary"]["type"] == ["object", "null"]


def test_native_ingestion_status_handles_database_failure(native_principal, monkeypatch):
    from backend import asgi

    def unavailable():
        raise SQLAlchemyError("sensitive database detail")

    monkeypatch.setattr(asgi, "get_session", unavailable)
    response = asgi_get("/api/v1/ingestions/example", headers={"Authorization": f"Bearer {native_principal['token']}"})
    assert response.status_code == 503
    assert response.json()["reason"] == "Ingestion dependency is unavailable."
    assert "sensitive" not in response.text


def test_native_completion_logs_use_route_templates_without_secrets(native_principal, caplog):
    caplog.set_level(logging.INFO, logger=legacy_app_module.app.logger.name)
    response = asgi_get(
        "/api/v1/ingestions/private-batch-id?secret=private-query",
        headers={"Authorization": f"Bearer {native_principal['token']}", "X-Request-ID": "logging-test-123"},
    )
    assert response.status_code == 404
    entries = [json.loads(record.message) for record in caplog.records if '"http_request_completed"' in record.message]
    assert len(entries) == 1
    assert entries[0]["request_id"] == "logging-test-123"
    assert entries[0]["path"] == "/api/v1/ingestions/{batch_id}"
    assert entries[0]["status_code"] == 404
    assert entries[0]["duration_ms"] >= 0
    assert "private-batch-id" not in caplog.text
    assert "private-query" not in caplog.text
    assert native_principal["token"] not in caplog.text


def test_native_oversize_rejection_is_logged_without_body(native_principal, monkeypatch, caplog):
    caplog.set_level(logging.INFO, logger=legacy_app_module.app.logger.name)
    monkeypatch.setitem(legacy_app_module.app.config, "MAX_CONTENT_LENGTH", 32)
    response = asgi_request("/api/v1/auth/login", method="POST", json={"password": "private-password" * 5})
    assert response.status_code == 413
    entries = [json.loads(record.message) for record in caplog.records if '"http_request_completed"' in record.message]
    assert len(entries) == 1
    assert entries[0]["status_code"] == 413
    assert entries[0]["path"] == "/api/v1/auth/login"
    assert "private-password" not in caplog.text


def test_native_unhandled_failure_logs_safe_500(native_principal, monkeypatch, caplog):
    from backend import asgi

    caplog.set_level(logging.INFO, logger=legacy_app_module.app.logger.name)
    def fail(*args, **kwargs):
        raise RuntimeError("sensitive failure detail")

    monkeypatch.setattr(asgi, "list_tenant_merchants", fail)
    with pytest.raises(RuntimeError, match="sensitive failure detail"):
        asgi_get("/api/v1/merchants", headers={"Authorization": f"Bearer {native_principal['token']}"})
    entries = [json.loads(record.message) for record in caplog.records if '"http_request_completed"' in record.message]
    assert len(entries) == 1
    assert entries[0]["status_code"] == 500
    assert entries[0]["path"] == "/api/v1/merchants"
    assert "sensitive failure detail" not in caplog.text

    async def request_without_raising():
        transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            return await client.get("/api/v1/merchants", headers={
                "Authorization": f"Bearer {native_principal['token']}", "X-Request-ID": "safe-error-12345",
            })

    response = asyncio.run(request_without_raising())
    assert response.status_code == 500
    assert response.json() == {"status": "error", "reason": "An unexpected error occurred.", "request_id": "safe-error-12345"}
    assert response.headers["X-Request-ID"] == "safe-error-12345"
    assert "sensitive failure detail" not in response.text


def test_native_audit_events_match_flask_and_isolate_tenants(native_principal):
    session = get_session()
    try:
        foreign = Organization(name="Foreign audit", slug="foreign-audit-test")
        viewer = User(email="audit-viewer@example.test", password_hash=generate_password_hash("test-password"))
        session.add_all([foreign, viewer])
        session.flush()
        viewer_membership = Membership(organization_id=native_principal["organization_id"], user_id=viewer.id, role="viewer")
        session.add(viewer_membership)
        created_at = datetime(2026, 1, 1, tzinfo=timezone.utc)
        session.add_all([
            AuditEvent(id=f"audit-{i}", organization_id=native_principal["organization_id"], actor_user_id=native_principal["user_id"] if i else None, action="test.action", entity_type="test", entity_id=None, payload={"n": i}, created_at=created_at)
            for i in range(3)
        ])
        session.add(AuditEvent(id="foreign-event", organization_id=foreign.id, action="foreign.action", entity_type="test", payload={}, created_at=created_at))
        session.commit()
        with legacy_app_module.app.app_context():
            token = issue_access_token(viewer, viewer_membership)
    finally:
        session.close()

    headers = {"Authorization": f"Bearer {token}", "X-Request-ID": "audit-test-12345"}
    assert asgi_get("/api/v1/audit-events").status_code == 401
    paths = ["/api/v1/audit-events", "/api/v1/audit-events?page=2&limit=1", "/api/v1/audit-events?limit=500", "/api/v1/audit-events?page=0", "/api/v1/audit-events?limit=bad", "/api/v1/audit-events?page=2&page=1&limit=1"]
    with legacy_app_module.app.test_client() as client:
        for path in paths:
            native = asgi_get(path, headers=headers)
            legacy = client.get(path, headers=headers)
            assert native.status_code == legacy.status_code
            assert native.json() == legacy.get_json()
            assert native.headers["X-Request-ID"] == "audit-test-12345"
    listing = asgi_get("/api/v1/audit-events", headers=headers).json()
    assert [event["id"] for event in listing["events"]] == ["audit-2", "audit-1", "audit-0"]
    assert listing["pagination"]["total"] == 3
    assert listing["events"][0]["actor_user_id"] == native_principal["user_id"]
    assert listing["events"][-1]["actor_user_id"] is None
    contract = asgi_get("/api/v1/openapi.json").json()
    assert "actor_user_id" in contract["components"]["schemas"]["AuditEvent"]["required"]


def test_native_audit_events_handles_database_failure(native_principal, monkeypatch):
    from backend import asgi

    def unavailable():
        raise SQLAlchemyError("sensitive database detail")

    monkeypatch.setattr(asgi, "get_session", unavailable)
    response = asgi_get("/api/v1/audit-events", headers={"Authorization": f"Bearer {native_principal['token']}"})
    assert response.status_code == 503
    assert response.json()["reason"] == "Audit dependency is unavailable."
    assert "sensitive" not in response.text


@pytest.mark.parametrize("path", ["/api/v1/auth/login", "/api/v1/members"])
def test_native_request_size_limit_handles_declared_and_streamed_bodies(native_principal, monkeypatch, path):
    monkeypatch.setitem(legacy_app_module.app.config, "MAX_CONTENT_LENGTH", 32)

    async def request(streamed: bool) -> httpx.Response:
        async def chunks():
            yield b"x" * 20
            yield b"y" * 20

        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            content = chunks() if streamed else b"x" * 40
            return await client.post(
                path, content=content,
                headers={"X-Request-ID": "oversize-request-123", "Origin": "http://localhost:3000"},
            )

    for streamed in (False, True):
        response = asyncio.run(request(streamed))
        assert response.status_code == 413
        assert response.json()["reason"] == "Request body exceeds the allowed size."
        assert response.json()["request_id"] == response.headers["X-Request-ID"] == "oversize-request-123"
        assert response.headers["Access-Control-Allow-Origin"] == "http://localhost:3000"


def test_native_degraded_health_preserves_the_legacy_response_shape(monkeypatch):
    monkeypatch.setattr(legacy_app_module, "engine", None)

    response = asgi_get("/health")

    assert response.status_code == 503
    assert response.json() == {"status": "degraded"}


def test_migration_response_schemas_reject_undocumented_fields():
    readiness = ReadinessResponse(
        status="ready",
        checks=ReadinessChecks(risk_engine=True, database=True),
    )
    assert readiness.model_dump() == {
        "status": "ready",
        "checks": {"risk_engine": True, "database": True},
    }
    with pytest.raises(ValidationError):
        ErrorResponse(status="error", reason="Bad request.", request_id="request-12345678", internal_trace="no")
