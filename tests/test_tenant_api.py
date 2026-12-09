"""Integration tests for the authenticated, tenant-scoped durable API."""

from __future__ import annotations

import csv
from datetime import date, timedelta
from io import BytesIO, StringIO
import os
import sys
from types import SimpleNamespace

import pytest
from sqlalchemy import select
from sqlalchemy.orm.exc import StaleDataError
from werkzeug.security import generate_password_hash

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))

import app as application  # noqa: E402
from backend.auth import issue_access_token  # noqa: E402
from backend import ingestion_worker  # noqa: E402
from backend.database import configure_database, create_schema, get_session  # noqa: E402
from backend.models import IngestionJob, InvestigationCase, Membership, MerchantDayObservation, User, utcnow  # noqa: E402
from model.validation import REQUIRED_INPUT_FIELDS  # noqa: E402


@pytest.fixture
def client(tmp_path):
    configure_database(f"sqlite:///{(tmp_path / 'tenant-api.db').as_posix()}")
    create_schema()
    config_keys = ("TESTING", "JWT_SECRET", "ALLOW_BOOTSTRAP_REGISTRATION")
    previous_config = {key: application.app.config.get(key) for key in config_keys}
    application.app.config.update(
        TESTING=True,
        JWT_SECRET="test-secret-that-is-longer-than-thirty-two-characters",
        ALLOW_BOOTSTRAP_REGISTRATION=True,
    )
    application.app.extensions["rate_limiter"].clear()
    with application.app.test_client() as test_client:
        yield test_client
    application.app.extensions["rate_limiter"].clear()
    application.app.config.update(previous_config)
    configure_database()


def register(client, suffix: str):
    response = client.post("/api/v1/auth/register", json={
        "email": f"admin-{suffix}@example.test",
        "password": "a-long-test-password-123",
        "organization_name": f"Test Organization {suffix}",
        "organization_slug": f"test-org-{suffix}",
    })
    assert response.status_code == 201, response.get_json()
    return response.get_json()


def auth_headers(token: str, idempotency_key: str | None = None):
    headers = {"Authorization": f"Bearer {token}"}
    if idempotency_key:
        headers["Idempotency-Key"] = idempotency_key
    return headers


def create_member_token(organization_id: str, email: str, role: str) -> str:
    """Provision a test-only organization member without exposing a public API."""
    session = get_session()
    try:
        user = User(email=email, password_hash=generate_password_hash("test-only-password"))
        session.add(user)
        session.flush()
        membership = Membership(organization_id=organization_id, user_id=user.id, role=role)
        session.add(membership)
        session.commit()
        with application.app.app_context():
            return issue_access_token(user, membership)
    finally:
        session.close()


def observations(merchant_id: str = "M0001", days: int = 8):
    start = date(2026, 1, 1)
    return [{
        "merchant_id": merchant_id,
        "date": (start + timedelta(days=offset)).isoformat(),
        "n_transactions": 100 + offset,
        "n_failed": 3,
        "avg_amount": 125.0,
        "amount_std": 30.0,
        "n_unique_users": 80,
        "n_new_users": 10,
        "n_devices": 70,
        "distinct_regions_seen": 2,
    } for offset in range(days)]


def csv_upload(rows: list[dict], filename: str = "merchant-days.csv") -> dict:
    output = StringIO()
    writer = csv.DictWriter(output, fieldnames=REQUIRED_INPUT_FIELDS)
    writer.writeheader()
    writer.writerows(rows)
    return {"file": (BytesIO(output.getvalue().encode("utf-8")), filename)}


def transactions() -> list[dict]:
    return [
        {
            "transaction_id": "txn-0001",
            "merchant_id": "MTRANS",
            "occurred_at": "2026-01-01T09:00:00Z",
            "amount": 100.0,
            "outcome": "SUCCEEDED",
            "user_token": "user-alpha",
            "device_token": "device-one",
            "region_code": "IN-KA",
        },
        {
            "transaction_id": "txn-0002",
            "merchant_id": "MTRANS",
            "occurred_at": "2026-01-01T13:00:00+00:00",
            "amount": 50.0,
            "outcome": "FAILED",
            "user_token": "user-alpha",
            "device_token": "device-two",
            "region_code": "IN-DL",
        },
        {
            "transaction_id": "txn-0003",
            "merchant_id": "MTRANS",
            "occurred_at": "2026-01-02T09:00:00Z",
            "amount": 200.0,
            "outcome": "SUCCEEDED",
            "user_token": "user-bravo",
            "device_token": "device-two",
            "region_code": "IN-KA",
        },
    ]


class DeterministicRiskEngine:
    """Keep tenant API tests independent from serialized model artifacts."""

    model_version = "test-model-v1"
    policy_version = "test-three-action-policy-v1"

    def score_merchant_day(self, history, target_date, merchant_id):
        assert len(history) >= 1
        return SimpleNamespace(
            status="ok",
            merchant_id=merchant_id,
            date=target_date,
            risk_score=0.91,
            risk_level="HIGH",
            signals=[{"feature": "txn_volume_zscore", "impact": "Strongly increased risk"}],
            recommended_action="Open an investigation.",
            model_version=self.model_version,
            policy_version=self.policy_version,
            policy_decision={
                "risk_level": "HIGH",
                "action_code": "PRIORITY_INVESTIGATION",
                "policy_version": self.policy_version,
            },
            reason=None,
        )


class TestTenantAuthAndIngestion:
    def test_bootstrap_registration_is_disabled_without_explicit_opt_in(self, client, monkeypatch):
        monkeypatch.setitem(application.app.config, "ALLOW_BOOTSTRAP_REGISTRATION", False)
        response = client.post("/api/v1/auth/register", json={
            "email": "blocked@example.test",
            "password": "a-long-test-password-123",
            "organization_name": "Blocked Organization",
            "organization_slug": "blocked-organization",
        })
        assert response.status_code == 404
        assert response.get_json()["reason"] == "Bootstrap registration is disabled."

    def test_tenant_routes_require_a_valid_bearer_token(self, client):
        response = client.get("/api/v1/merchants")
        assert response.status_code == 401
        assert "Bearer" in response.get_json()["reason"]

    def test_allowed_cors_preflight_permits_authentication_headers(self, client):
        response = client.options("/api/v1/ingestions/merchant-days", headers={
            "Origin": "http://localhost:3000",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "Authorization, Content-Type, Idempotency-Key",
        })
        assert response.status_code == 200
        assert response.headers["Access-Control-Allow-Origin"] == "http://localhost:3000"
        allowed_headers = response.headers["Access-Control-Allow-Headers"].lower()
        assert "authorization" in allowed_headers
        assert "idempotency-key" in allowed_headers
        allowed_methods = response.headers["Access-Control-Allow-Methods"]
        assert "PATCH" in allowed_methods
        assert "DELETE" in allowed_methods

    def test_register_login_and_me(self, client):
        created = register(client, "one")
        token = created["access_token"]
        me = client.get("/api/v1/auth/me", headers=auth_headers(token))
        assert me.status_code == 200
        assert me.get_json()["role"] == "admin"

        login = client.post("/api/v1/auth/login", json={
            "email": "admin-one@example.test",
            "password": "a-long-test-password-123",
            "organization_slug": "test-org-one",
        })
        assert login.status_code == 200
        assert login.get_json()["access_token"]

    def test_batch_ingestion_is_validated_atomic_and_idempotent(self, client):
        token = register(client, "ingest")["access_token"]
        payload = {"observations": observations()}
        headers = auth_headers(token, "batch-ingest-0001")
        first = client.post("/api/v1/ingestions/merchant-days", json=payload, headers=headers)
        assert first.status_code == 201, first.get_json()
        batch = first.get_json()
        assert batch["accepted_count"] == 8

        replay = client.post("/api/v1/ingestions/merchant-days", json=payload, headers=headers)
        assert replay.status_code == 200
        assert replay.get_json()["id"] == batch["id"]
        assert replay.get_json()["idempotent_replay"] is True

        merchant_list = client.get("/api/v1/merchants", headers=auth_headers(token))
        assert merchant_list.status_code == 200
        assert [merchant["merchant_id"] for merchant in merchant_list.get_json()["merchants"]] == ["M0001"]

        changed_payload = {"observations": observations("M0002")}
        conflict = client.post("/api/v1/ingestions/merchant-days", json=changed_payload, headers=headers)
        assert conflict.status_code == 409
        assert "different payload" in conflict.get_json()["reason"]

    def test_invalid_batch_is_rejected_without_persisting_partial_data(self, client):
        token = register(client, "invalid")["access_token"]
        invalid = observations(days=2)
        invalid[1]["date"] = invalid[0]["date"]
        response = client.post(
            "/api/v1/ingestions/merchant-days",
            json={"observations": invalid},
            headers=auth_headers(token, "batch-invalid-0001"),
        )
        assert response.status_code == 422
        assert response.get_json()["accepted_count"] == 0
        merchants = client.get("/api/v1/merchants", headers=auth_headers(token))
        assert merchants.get_json()["merchants"] == []

    def test_organization_isolation_hides_foreign_batches_and_merchants(self, client):
        org_a_token = register(client, "org-a")["access_token"]
        org_b_token = register(client, "org-b")["access_token"]
        created = client.post(
            "/api/v1/ingestions/merchant-days",
            json={"observations": observations("M9001")},
            headers=auth_headers(org_a_token, "batch-org-a-0001"),
        )
        assert created.status_code == 201
        foreign_batch = client.get(f"/api/v1/ingestions/{created.get_json()['id']}", headers=auth_headers(org_b_token))
        assert foreign_batch.status_code == 404
        foreign_merchants = client.get("/api/v1/merchants", headers=auth_headers(org_b_token))
        assert foreign_merchants.status_code == 200
        assert foreign_merchants.get_json()["merchants"] == []

    def test_csv_ingestion_persists_valid_rows_and_reports_rejected_rows(self, client):
        token = register(client, "csv-partial")["access_token"]
        existing = client.post(
            "/api/v1/ingestions/merchant-days",
            json={"observations": observations("MEXIST", days=1)},
            headers=auth_headers(token, "batch-csv-existing-0001"),
        )
        assert existing.status_code == 201

        valid = observations("MCSVVALID", days=1)[0]
        invalid = observations("MCSVBAD", days=1)[0]
        invalid["n_failed"] = invalid["n_transactions"] + 1
        duplicate_persisted = observations("MEXIST", days=1)[0]
        headers = auth_headers(token, "batch-csv-partial-0001")
        created = client.post(
            "/api/v1/ingestions/merchant-days/csv",
            data=csv_upload([valid, invalid, duplicate_persisted]),
            content_type="multipart/form-data",
            headers=headers,
        )
        assert created.status_code == 201, created.get_json()
        batch = created.get_json()
        assert batch["status"] == "PARTIAL"
        assert batch["received_count"] == 3
        assert batch["accepted_count"] == 1
        assert batch["rejected_count"] == 2
        assert batch["error_summary"]["source"] == "csv"
        assert {item["line"] for item in batch["error_summary"]["reported_errors"]} == {3, 4}

        fetched = client.get(f"/api/v1/ingestions/{batch['id']}", headers=auth_headers(token))
        assert fetched.status_code == 200
        assert fetched.get_json()["error_summary"] == batch["error_summary"]

        replay = client.post(
            "/api/v1/ingestions/merchant-days/csv",
            data=csv_upload([valid, invalid, duplicate_persisted]),
            content_type="multipart/form-data",
            headers=headers,
        )
        assert replay.status_code == 200
        assert replay.get_json()["id"] == batch["id"]
        assert replay.get_json()["idempotent_replay"] is True

        changed_payload = client.post(
            "/api/v1/ingestions/merchant-days/csv",
            data=csv_upload([valid]),
            content_type="multipart/form-data",
            headers=headers,
        )
        assert changed_payload.status_code == 409

        merchants = client.get("/api/v1/merchants", headers=auth_headers(token))
        assert [merchant["merchant_id"] for merchant in merchants.get_json()["merchants"]] == ["MCSVVALID", "MEXIST"]

    def test_csv_ingestion_rejects_duplicate_rows_without_persisting_merchants(self, client):
        token = register(client, "csv-duplicates")["access_token"]
        row = observations("MCSVDUP", days=1)[0]
        rejected = client.post(
            "/api/v1/ingestions/merchant-days/csv",
            data=csv_upload([row, row.copy()]),
            content_type="multipart/form-data",
            headers=auth_headers(token, "batch-csv-duplicates-0001"),
        )
        assert rejected.status_code == 201
        batch = rejected.get_json()
        assert batch["status"] == "REJECTED"
        assert batch["accepted_count"] == 0
        assert batch["rejected_count"] == 2
        assert [error["line"] for error in batch["error_summary"]["reported_errors"]] == [2, 3]
        merchants = client.get("/api/v1/merchants", headers=auth_headers(token))
        assert merchants.get_json()["merchants"] == []

    def test_csv_ingestion_rejects_structural_errors_and_row_limit(self, client, monkeypatch):
        token = register(client, "csv-structural")["access_token"]
        bad_name = client.post(
            "/api/v1/ingestions/merchant-days/csv",
            data=csv_upload(observations(days=1), filename="merchant-days.txt"),
            content_type="multipart/form-data",
            headers=auth_headers(token, "batch-csv-structural-0001"),
        )
        assert bad_name.status_code == 415

        bad_header = client.post(
            "/api/v1/ingestions/merchant-days/csv",
            data={"file": (BytesIO(b"merchant_id,date\nM001,2026-01-01\n"), "merchant-days.csv")},
            content_type="multipart/form-data",
            headers=auth_headers(token, "batch-csv-header-0001"),
        )
        assert bad_header.status_code == 422

        monkeypatch.setitem(application.app.config, "MAX_CSV_INGESTION_ROWS", 1)
        limited = client.post(
            "/api/v1/ingestions/merchant-days/csv",
            data=csv_upload(observations(days=2)),
            content_type="multipart/form-data",
            headers=auth_headers(token, "batch-csv-limit-0001"),
        )
        assert limited.status_code == 413

    def test_transaction_ingestion_aggregates_asynchronously_and_is_idempotent(self, client):
        token = register(client, "transactions") ["access_token"]
        payload = {"transactions": transactions()}
        headers = auth_headers(token, "transaction-batch-0001")
        created = client.post("/api/v1/ingestions/transactions", json=payload, headers=headers)
        assert created.status_code == 202, created.get_json()
        batch = created.get_json()
        assert batch["status"] == "QUEUED"
        assert batch["accepted_count"] == 3

        replay = client.post("/api/v1/ingestions/transactions", json=payload, headers=headers)
        assert replay.status_code == 200
        assert replay.get_json()["id"] == batch["id"]
        assert ingestion_worker.run_once() is True

        completed = client.get(f"/api/v1/ingestions/{batch['id']}", headers=auth_headers(token))
        assert completed.status_code == 200
        assert completed.get_json()["status"] == "SUCCEEDED"
        session = get_session()
        try:
            observations = session.scalars(select(MerchantDayObservation).order_by(MerchantDayObservation.observation_date)).all()
            assert len(observations) == 2
            first, second = observations
            assert first.source_kind == "transaction_aggregate"
            assert first.n_transactions == 2
            assert first.n_failed == 1
            assert first.avg_amount == 75.0
            assert first.amount_std == 25.0
            assert first.n_unique_users == 1
            assert first.n_new_users == 1
            assert first.n_devices == 2
            assert first.distinct_regions_seen == 2
            assert second.n_transactions == 1
            assert second.n_new_users == 1
        finally:
            session.close()

        duplicate = client.post(
            "/api/v1/ingestions/transactions",
            json={"transactions": [transactions()[0]]},
            headers=auth_headers(token, "transaction-batch-0002"),
        )
        assert duplicate.status_code == 409

    def test_transaction_ingestion_does_not_mix_with_direct_merchant_day_aggregates(self, client):
        token = register(client, "transaction-conflict")["access_token"]
        direct = client.post(
            "/api/v1/ingestions/merchant-days",
            json={"observations": observations("MTRANS", days=1)},
            headers=auth_headers(token, "direct-conflict-0001"),
        )
        assert direct.status_code == 201
        blocked = client.post(
            "/api/v1/ingestions/transactions",
            json={"transactions": [transactions()[0]]},
            headers=auth_headers(token, "transaction-conflict-0001"),
        )
        assert blocked.status_code == 409
        assert "direct merchant-day aggregate" in blocked.get_json()["reason"]

    def test_transaction_worker_retries_without_double_counting(self, client, monkeypatch):
        token = register(client, "transaction-retry")["access_token"]
        queued = client.post(
            "/api/v1/ingestions/transactions",
            json={"transactions": [transactions()[0]]},
            headers=auth_headers(token, "transaction-retry-0001"),
        )
        assert queued.status_code == 202
        batch_id = queued.get_json()["id"]
        original_aggregate = ingestion_worker._aggregate_day
        monkeypatch.setattr(ingestion_worker, "_aggregate_day", lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("test failure")))
        assert ingestion_worker.run_once() is True
        retry = client.get(f"/api/v1/ingestions/{batch_id}", headers=auth_headers(token))
        assert retry.get_json()["status"] == "QUEUED"

        monkeypatch.setattr(ingestion_worker, "_aggregate_day", original_aggregate)
        session = get_session()
        try:
            job = session.scalar(select(IngestionJob))
            assert job is not None
            assert job.status == "RETRY"
            job.next_attempt_at = utcnow()
            session.commit()
        finally:
            session.close()
        assert ingestion_worker.run_once() is True
        completed = client.get(f"/api/v1/ingestions/{batch_id}", headers=auth_headers(token))
        assert completed.get_json()["status"] == "SUCCEEDED"
        session = get_session()
        try:
            observation = session.scalar(select(MerchantDayObservation))
            assert observation.n_transactions == 1
            assert observation.n_failed == 0
        finally:
            session.close()


class TestTenantMemberAdministration:
    def test_admin_can_manage_existing_accounts_without_losing_last_admin(self, client):
        owner = register(client, "member-owner")
        owner_token = owner["access_token"]
        candidate = register(client, "member-candidate")
        candidate_own_token = candidate["access_token"]
        candidate_user = candidate["user"]
        owner_user = owner["user"]

        initial_members = client.get("/api/v1/members", headers=auth_headers(owner_token))
        assert initial_members.status_code == 200
        assert [member["email"] for member in initial_members.get_json()["members"]] == [owner_user["email"]]

        grant = client.post(
            "/api/v1/members",
            json={"email": candidate_user["email"], "role": "analyst"},
            headers=auth_headers(owner_token),
        )
        assert grant.status_code == 201, grant.get_json()
        assert grant.get_json()["user_id"] == candidate_user["id"]
        assert grant.get_json()["role"] == "analyst"

        duplicate = client.post(
            "/api/v1/members",
            json={"email": candidate_user["email"], "role": "analyst"},
            headers=auth_headers(owner_token),
        )
        assert duplicate.status_code == 409

        candidate_owner_login = client.post("/api/v1/auth/login", json={
            "email": candidate_user["email"],
            "password": "a-long-test-password-123",
            "organization_slug": "test-org-member-owner",
        })
        assert candidate_owner_login.status_code == 200
        candidate_owner_token = candidate_owner_login.get_json()["access_token"]
        assert client.get("/api/v1/members", headers=auth_headers(candidate_owner_token)).status_code == 403

        last_admin = client.patch(
            f"/api/v1/members/{owner_user['id']}",
            json={"role": "viewer"},
            headers=auth_headers(owner_token),
        )
        assert last_admin.status_code == 409

        promote = client.patch(
            f"/api/v1/members/{candidate_user['id']}",
            json={"role": "admin"},
            headers=auth_headers(owner_token),
        )
        assert promote.status_code == 200
        assert promote.get_json()["role"] == "admin"
        # Membership is checked against the database on each request, so a
        # pre-promotion token receives the new permission immediately.
        assert client.get("/api/v1/members", headers=auth_headers(candidate_owner_token)).status_code == 200

        foreign_update = client.patch(
            f"/api/v1/members/{owner_user['id']}",
            json={"role": "viewer"},
            headers=auth_headers(candidate_own_token),
        )
        assert foreign_update.status_code == 404

        revoke = client.delete(
            f"/api/v1/members/{candidate_user['id']}",
            headers=auth_headers(owner_token),
        )
        assert revoke.status_code == 204
        assert client.get("/api/v1/auth/me", headers=auth_headers(candidate_owner_token)).status_code == 401


class TestModelRegistry:
    def test_model_release_registration_is_scoped_and_promotion_is_controlled(self, client):
        admin = register(client, "model-registry")
        headers = auth_headers(admin["access_token"])
        invalid = client.post("/api/v1/model-versions", headers=headers, json={"version": "v-invalid", "artifact_checksum": "bad"})
        assert invalid.status_code == 400

        first = client.post("/api/v1/model-versions", headers=headers, json={
            "version": "fraud-spike-v3",
            "artifact_checksum": "A" * 64,
            "feature_schema_version": "merchant-day-eod-v3",
        })
        assert first.status_code == 201, first.get_json()
        model = first.get_json()
        assert model["stage"] == "candidate"
        assert model["evaluation_metrics"] is None
        viewer_token = create_member_token(admin["organization"]["id"], "model-viewer@example.test", "viewer")
        listing = client.get("/api/v1/model-versions", headers=auth_headers(viewer_token)).get_json()
        assert [item["version"] for item in listing["model_versions"]] == ["fraud-spike-v3"]

        rejected = client.post(f"/api/v1/model-versions/{model['id']}/stage", headers=headers, json={"stage": "validated"})
        assert rejected.status_code == 422
        evidence = {"validation_pr_auc": 0.931, "high_precision": 0.952, "artifact_verified": True}
        report = client.post(f"/api/v1/model-versions/{model['id']}/evaluation", headers=headers, json={
            "report_version": "promotion-evidence-v1",
            "model_version": "fraud-spike-v3",
            "feature_schema_version": "merchant-day-eod-v3",
            "artifact_checksum": "a" * 64,
            "artifact_verified": True,
            "evaluation_scope": "chronological_validation",
            "validation_rows": 4000,
            **evidence,
            "p95_latency_ms": 50,
        })
        assert report.status_code == 200, report.get_json()
        assert report.get_json()["evaluation_metrics"]["evaluation_scope"] == "chronological_validation"
        assert client.post(f"/api/v1/model-versions/{model['id']}/stage", headers=headers, json={"stage": "validated"}).status_code == 200
        promoted = client.post(f"/api/v1/model-versions/{model['id']}/stage", headers=headers, json={"stage": "production"})
        assert promoted.status_code == 200
        assert promoted.get_json()["stage"] == "production"
        assert promoted.get_json()["evaluation_metrics"]["p95_latency_ms"] == 50
        backward = client.post(f"/api/v1/model-versions/{model['id']}/stage", headers=headers, json={"stage": "candidate"})
        assert backward.status_code == 409

        second = client.post("/api/v1/model-versions", headers=headers, json={"version": "fraud-spike-v4"}).get_json()
        assert client.post(f"/api/v1/model-versions/{second['id']}/stage", headers=headers, json={"stage": "validated", "metrics": evidence}).status_code == 200
        assert client.post(f"/api/v1/model-versions/{second['id']}/stage", headers=headers, json={"stage": "production", "metrics": {**evidence, "p95_latency_ms": 50}}).status_code == 200
        refreshed = client.get("/api/v1/model-versions", headers=headers).get_json()["model_versions"]
        stages = {item["version"]: item["stage"] for item in refreshed}
        assert stages == {"fraud-spike-v3": "archived", "fraud-spike-v4": "production"}
        rollback = client.post(
            f"/api/v1/model-versions/{model['id']}/rollback",
            headers=headers,
            json={"metrics": {**evidence, "p95_latency_ms": 45}},
        )
        assert rollback.status_code == 200
        assert rollback.get_json()["stage"] == "production"
        after_rollback = client.get("/api/v1/model-versions", headers=headers).get_json()["model_versions"]
        assert {item["version"]: item["stage"] for item in after_rollback} == {"fraud-spike-v3": "production", "fraud-spike-v4": "archived"}
        invalid_metric = client.post(
            f"/api/v1/model-versions/{model['id']}/monitoring",
            headers=headers,
            json={"metric_name": "Drift.PSI", "metric_value": 0.12},
        )
        assert invalid_metric.status_code == 400
        snapshot = client.post(
            f"/api/v1/model-versions/{model['id']}/monitoring",
            headers=headers,
            json={"metric_name": "drift.psi", "metric_value": 0.12, "dimensions": {"window": "7d"}, "observed_at": "2026-12-09T10:00:00Z"},
        )
        assert snapshot.status_code == 201, snapshot.get_json()
        quality = client.post(
            f"/api/v1/model-versions/{model['id']}/monitoring",
            headers=headers,
            json={"metric_name": "quality.high_precision", "metric_value": 0.952, "dimensions": {"window": "7d"}, "observed_at": "2026-12-09T10:05:00Z"},
        )
        assert quality.status_code == 201
        monitoring = client.get(f"/api/v1/model-versions/{model['id']}/monitoring", headers=auth_headers(viewer_token)).get_json()
        assert [item["metric_name"] for item in monitoring["snapshots"]] == ["quality.high_precision", "drift.psi"]
        summary = client.get(f"/api/v1/model-versions/{model['id']}/monitoring/summary", headers=auth_headers(viewer_token)).get_json()
        assert {item["metric_name"] for item in summary["metrics"]} == {"drift.psi", "quality.high_precision"}
        statuses = {item["metric_name"]: item["status"] for item in summary["metrics"]}
        assert statuses == {"drift.psi": "warning", "quality.high_precision": "ok"}
        assert [item["metric_name"] for item in summary["alerts"]] == ["drift.psi"]
        notifications = client.get("/api/v1/monitoring-notifications", headers=auth_headers(viewer_token)).get_json()
        assert len(notifications["notifications"]) == 1
        assert notifications["notifications"][0]["severity"] == "warning"
        assert notifications["notifications"][0]["status"] == "PENDING"
        notification_summary = client.get("/api/v1/monitoring-notifications/summary", headers=auth_headers(viewer_token)).get_json()
        assert notification_summary["counts"] == {"pending": 1, "delivered": 0, "failed": 0}
        assert notification_summary["latest_failure"] is None
        preview = client.post(
            f"/api/v1/model-versions/{model['id']}/monitoring/retention",
            headers=headers,
            json={"before": "2026-12-09T10:03:00Z"},
        )
        assert preview.status_code == 200
        assert preview.get_json()["dry_run"] is True
        assert preview.get_json()["matched"] == 1
        assert preview.get_json()["deleted"] == 0
        executed = client.post(
            f"/api/v1/model-versions/{model['id']}/monitoring/retention",
            headers=headers,
            json={"before": "2026-12-09T10:03:00Z", "execute": True},
        )
        assert executed.status_code == 200
        assert executed.get_json()["deleted"] == 1
        remaining_monitoring = client.get(f"/api/v1/model-versions/{model['id']}/monitoring", headers=headers).get_json()["snapshots"]
        assert [item["metric_name"] for item in remaining_monitoring] == ["quality.high_precision"]
        invalid_rollback = client.post(
            f"/api/v1/model-versions/{model['id']}/rollback",
            headers=headers,
            json={"metrics": {**evidence, "p95_latency_ms": 45}},
        )
        assert invalid_rollback.status_code == 409

        audit = client.get("/api/v1/audit-events", headers=headers).get_json()["events"]
        assert any(event["action"] == "model_version.registered" for event in audit)
        assert any(event["action"] == "model_version.stage_changed" for event in audit)
        assert any(event["action"] == "model_version.rolled_back" for event in audit)
        assert any(event["action"] == "model_monitoring.snapshot_recorded" for event in audit)
        assert any(event["action"] == "model_monitoring.retention_executed" for event in audit)
        contract = client.get("/api/v1/openapi.json").get_json()
        assert "/api/v1/model-versions" in contract["paths"]
        assert "/api/v1/model-versions/{model_id}/stage" in contract["paths"]
        assert "/api/v1/model-versions/{model_id}/evaluation" in contract["paths"]
        assert "/api/v1/model-versions/{model_id}/rollback" in contract["paths"]
        assert "/api/v1/model-versions/{model_id}/monitoring" in contract["paths"]
        assert "/api/v1/model-versions/{model_id}/monitoring/summary" in contract["paths"]
        assert "/api/v1/model-versions/{model_id}/monitoring/retention" in contract["paths"]
        assert "/api/v1/monitoring-notifications" in contract["paths"]
        assert "/api/v1/monitoring-notifications/summary" in contract["paths"]


class TestTenantRiskAssessmentAndCases:
    def _create_case(self, client, monkeypatch, suffix: str = "case"):
        monkeypatch.setitem(application.app.extensions, "risk_engine", DeterministicRiskEngine())
        token = register(client, suffix)["access_token"]
        ingestion = client.post(
            "/api/v1/ingestions/merchant-days",
            json={"observations": observations("M7001")},
            headers=auth_headers(token, f"batch-{suffix}-0001"),
        )
        assert ingestion.status_code == 201, ingestion.get_json()
        score = client.post(
            "/api/v1/risk-assessments",
            json={"merchant_id": "M7001", "date": "2026-01-08"},
            headers=auth_headers(token),
        )
        assert score.status_code == 201, score.get_json()
        return token, score.get_json()

    def test_merchant_history_is_paginated_and_tenant_scoped(self, client, monkeypatch):
        token, assessment = self._create_case(client, monkeypatch, "merchant-history")
        headers = auth_headers(token)
        merchant = client.get("/api/v1/merchants", headers=headers).get_json()["merchants"][0]
        path = f"/api/v1/merchants/{merchant['id']}"
        first = client.get(f"{path}/observations?page=1&limit=2", headers=headers)
        assert first.status_code == 200
        assert [row["date"] for row in first.get_json()["observations"]] == ["2026-01-08", "2026-01-07"]
        assert first.get_json()["pagination"]["total"] == 8
        assert client.get(f"{path}/observations?page=0", headers=headers).status_code == 400
        history = client.get(f"{path}/assessments", headers=headers).get_json()
        assert history["pagination"]["total"] == 1
        assert history["assessments"][0]["id"] == assessment["id"]
        assert history["assessments"][0]["case_id"] == assessment["case_id"]
        assert history["assessments"][0]["date"] == "2026-01-08"
        org_id = client.get("/api/v1/auth/me", headers=headers).get_json()["organization_id"]
        viewer = create_member_token(org_id, "history-viewer@example.test", "viewer")
        assert client.get(f"{path}/observations", headers=auth_headers(viewer)).status_code == 200
        foreign = register(client, "history-foreign")["access_token"]
        assert client.get(f"{path}/observations", headers=auth_headers(foreign)).status_code == 404
        assert client.get(f"{path}/assessments", headers=auth_headers(foreign)).status_code == 404
        assert client.get(f"{path}/assessments").status_code == 401
        contract = client.get("/api/v1/openapi.json").get_json()
        assert "/api/v1/merchants/{merchant_id}/observations" in contract["paths"]
        assert "/api/v1/merchants/{merchant_id}/assessments" in contract["paths"]

    def test_scoring_is_tenant_scoped_persistent_and_replay_safe(self, client, monkeypatch):
        token, assessment = self._create_case(client, monkeypatch, "score")
        assert assessment["risk_level"] == "HIGH"
        assert assessment["risk_score"] == 0.91
        assert assessment["model_version"] == "test-model-v1"
        assert assessment["policy_version"] == "test-three-action-policy-v1"
        assert assessment["policy_decision"]["action_code"] == "PRIORITY_INVESTIGATION"
        assert assessment["case_id"]
        assert assessment["evidence"][0]["feature"] == "txn_volume_zscore"
        contract = client.get("/api/v1/openapi.json").get_json()
        evidence_schema = contract["components"]["schemas"]["RiskAssessment"]["properties"]["evidence"]
        assert evidence_schema == {"type": "array", "items": {"type": "object"}}

        replay = client.post(
            "/api/v1/risk-assessments",
            json={"merchant_id": "M7001", "date": "2026-01-08"},
            headers=auth_headers(token),
        )
        assert replay.status_code == 200
        assert replay.get_json()["id"] == assessment["id"]
        assert replay.get_json()["idempotent_replay"] is True

        fetched = client.get(f"/api/v1/risk-assessments/{assessment['id']}", headers=auth_headers(token))
        assert fetched.status_code == 200
        assert fetched.get_json()["case_id"] == assessment["case_id"]
        cases = client.get("/api/v1/cases?status=OPEN", headers=auth_headers(token))
        assert cases.status_code == 200
        assert [item["id"] for item in cases.get_json()["cases"]] == [assessment["case_id"]]

        other_token = register(client, "score-other")["access_token"]
        assert client.get(f"/api/v1/risk-assessments/{assessment['id']}", headers=auth_headers(other_token)).status_code == 404
        assert client.get(f"/api/v1/cases/{assessment['case_id']}", headers=auth_headers(other_token)).status_code == 404

    def test_investigator_can_work_cases_but_viewer_cannot_mutate_them(self, client, monkeypatch):
        admin_token, assessment = self._create_case(client, monkeypatch, "investigator")
        organization_id = client.get("/api/v1/auth/me", headers=auth_headers(admin_token)).get_json()["organization_id"]
        investigator_token = create_member_token(organization_id, "investigator@example.test", "investigator")
        viewer_token = create_member_token(organization_id, "viewer@example.test", "viewer")
        investigator = client.get("/api/v1/auth/me", headers=auth_headers(investigator_token)).get_json()

        listing = client.get("/api/v1/cases?page=1&limit=1", headers=auth_headers(investigator_token))
        assert listing.status_code == 200
        assert listing.get_json()["pagination"] == {"page": 1, "limit": 1, "total": 1, "total_pages": 1}
        assert client.get("/api/v1/cases?page=0", headers=auth_headers(investigator_token)).status_code == 400

        assignment = client.post(
            f"/api/v1/cases/{assessment['case_id']}/assignment",
            json={"assigned_user_id": investigator["user_id"]},
            headers=auth_headers(investigator_token),
        )
        assert assignment.status_code == 200
        transitioned = client.post(
            f"/api/v1/cases/{assessment['case_id']}/transitions",
            json={"status": "IN_REVIEW", "note": "Investigator review started."},
            headers=auth_headers(investigator_token),
        )
        assert transitioned.status_code == 200
        forbidden = client.post(
            f"/api/v1/cases/{assessment['case_id']}/transitions",
            json={"status": "ESCALATED", "note": "viewer cannot mutate"},
            headers=auth_headers(viewer_token),
        )
        assert forbidden.status_code == 403

    def test_case_assignment_transitions_and_event_history(self, client, monkeypatch):
        token, assessment = self._create_case(client, monkeypatch, "workflow")
        me = client.get("/api/v1/auth/me", headers=auth_headers(token)).get_json()
        case_id = assessment["case_id"]

        assignment = client.post(
            f"/api/v1/cases/{case_id}/assignment",
            json={"assigned_user_id": me["user_id"]},
            headers=auth_headers(token),
        )
        assert assignment.status_code == 200
        assert assignment.get_json()["assigned_user_id"] == me["user_id"]

        in_review = client.post(
            f"/api/v1/cases/{case_id}/transitions",
            json={"status": "IN_REVIEW", "note": "Examining the unexpected volume."},
            headers=auth_headers(token),
        )
        assert in_review.status_code == 200
        assert in_review.get_json()["status"] == "IN_REVIEW"

        missing_evidence = client.post(
            f"/api/v1/cases/{case_id}/transitions",
            json={"status": "RESOLVED"},
            headers=auth_headers(token),
        )
        assert missing_evidence.status_code == 422

        resolved = client.post(
            f"/api/v1/cases/{case_id}/transitions",
            json={"status": "RESOLVED", "final_decision": "confirmed_fraud", "note": "Verified by the analyst."},
            headers=auth_headers(token),
        )
        assert resolved.status_code == 200
        assert resolved.get_json()["final_decision"] == "confirmed_fraud"
        assert resolved.get_json()["resolved_at"]

        events = client.get(f"/api/v1/cases/{case_id}/events", headers=auth_headers(token))
        assert events.status_code == 200
        assert [event["event_type"] for event in events.get_json()["events"]] == [
            "case.created_from_risk_assessment",
            "case.assignment_changed",
            "case.transitioned",
            "case.transitioned",
        ]

    def test_case_assignment_rejects_an_inactive_member_without_recording_an_event(self, client, monkeypatch):
        token, assessment = self._create_case(client, monkeypatch, "inactive-assignee")
        organization_id = client.get("/api/v1/auth/me", headers=auth_headers(token)).get_json()["organization_id"]
        investigator_token = create_member_token(organization_id, "inactive-assignee@example.test", "investigator")
        investigator_id = client.get("/api/v1/auth/me", headers=auth_headers(investigator_token)).get_json()["user_id"]
        session = get_session()
        try:
            session.get(User, investigator_id).is_active = False
            session.commit()
        finally:
            session.close()
        case_id = assessment["case_id"]
        response = client.post(
            f"/api/v1/cases/{case_id}/assignment",
            json={"assigned_user_id": investigator_id}, headers=auth_headers(token),
        )
        assert response.status_code == 422
        assert "active membership" in response.get_json()["reason"]
        case = client.get(f"/api/v1/cases/{case_id}", headers=auth_headers(token)).get_json()
        assert case["assigned_user_id"] is None
        events = client.get(f"/api/v1/cases/{case_id}/events", headers=auth_headers(token)).get_json()["events"]
        assert [event["event_type"] for event in events] == ["case.created_from_risk_assessment"]

    def test_case_version_rejects_stale_edits_without_audit_events(self, client, monkeypatch):
        token, assessment = self._create_case(client, monkeypatch, "versioned-case")
        case_id = assessment["case_id"]
        headers = auth_headers(token)
        case = client.get(f"/api/v1/cases/{case_id}", headers=headers).get_json()
        assert case["version"] == 1
        actor = client.get("/api/v1/auth/me", headers=headers).get_json()["user_id"]
        assigned = client.post(f"/api/v1/cases/{case_id}/assignment", headers=headers,
                               json={"assigned_user_id": actor, "expected_version": 1})
        assert assigned.status_code == 200
        assert assigned.get_json()["version"] == 2
        stale = client.post(f"/api/v1/cases/{case_id}/transitions", headers=headers,
                            json={"status": "IN_REVIEW", "expected_version": 1})
        assert stale.status_code == 409
        invalid = client.post(f"/api/v1/cases/{case_id}/assignment", headers=headers,
                              json={"assigned_user_id": None, "expected_version": True})
        assert invalid.status_code == 422
        updated = client.post(f"/api/v1/cases/{case_id}/transitions", headers=headers,
                              json={"status": "IN_REVIEW", "expected_version": 2})
        assert updated.status_code == 200
        assert updated.get_json()["version"] == 3
        events = client.get(f"/api/v1/cases/{case_id}/events", headers=headers).get_json()["events"]
        assert [event["event_type"] for event in events] == [
            "case.created_from_risk_assessment", "case.assignment_changed", "case.transitioned",
        ]

    def test_concurrent_case_sessions_detect_lost_updates(self, client, monkeypatch):
        _, assessment = self._create_case(client, monkeypatch, "concurrent-case")
        first = get_session()
        second = get_session()
        try:
            first_case = first.get(InvestigationCase, assessment["case_id"])
            second_case = second.get(InvestigationCase, assessment["case_id"])
            first_case.status = "IN_REVIEW"
            first.commit()
            second_case.status = "ESCALATED"
            with pytest.raises(StaleDataError):
                second.commit()
            second.rollback()
            second.refresh(second_case)
            assert second_case.status == "IN_REVIEW"
            assert second_case.version == 2
        finally:
            first.close()
            second.close()

    def test_case_commit_conflict_returns_409_and_rolls_back_events(self, client, monkeypatch):
        from sqlalchemy.orm import Session

        token, assessment = self._create_case(client, monkeypatch, "case-commit-conflict")
        case_id = assessment["case_id"]
        def stale_commit(_session):
            raise StaleDataError("simulated concurrent update")
        with monkeypatch.context() as patch:
            patch.setattr(Session, "commit", stale_commit)
            response = client.post(f"/api/v1/cases/{case_id}/transitions", headers=auth_headers(token),
                                   json={"status": "IN_REVIEW"})
        assert response.status_code == 409
        case = client.get(f"/api/v1/cases/{case_id}", headers=auth_headers(token)).get_json()
        assert case["status"] == "OPEN"
        events = client.get(f"/api/v1/cases/{case_id}/events", headers=auth_headers(token)).get_json()["events"]
        assert [event["event_type"] for event in events] == ["case.created_from_risk_assessment"]

    def test_case_comments_are_scoped_audited_and_role_restricted(self, client, monkeypatch):
        admin_token, assessment = self._create_case(client, monkeypatch, "case-comments")
        organization_id = client.get("/api/v1/auth/me", headers=auth_headers(admin_token)).get_json()["organization_id"]
        investigator_token = create_member_token(organization_id, "comment-investigator@example.test", "investigator")
        viewer_token = create_member_token(organization_id, "comment-viewer@example.test", "viewer")
        investigator_id = client.get("/api/v1/auth/me", headers=auth_headers(investigator_token)).get_json()["user_id"]
        path = f"/api/v1/cases/{assessment['case_id']}/comments"
        assert client.post(path, json={"note": "no token"}).status_code == 401
        assert client.post(path, headers=auth_headers(viewer_token), json={"note": "viewer"}).status_code == 403
        for body in ({"note": " "}, {"note": "x" * 2001}, {"note": "valid", "extra": True}):
            assert client.post(path, headers=auth_headers(investigator_token), json=body).status_code == 422
        foreign_token = register(client, "comment-foreign")["access_token"]
        assert client.post(path, headers=auth_headers(foreign_token), json={"note": "foreign"}).status_code == 404

        created = client.post(path, headers=auth_headers(investigator_token), json={"note": "  Checked supporting documents.  "})
        assert created.status_code == 201
        event = created.get_json()
        assert event["event_type"] == "case.comment_added"
        assert event["actor_user_id"] == investigator_id
        assert event["payload"] == {"note": "Checked supporting documents."}
        events = client.get(f"/api/v1/cases/{assessment['case_id']}/events", headers=auth_headers(admin_token)).get_json()["events"]
        assert [item["id"] for item in events][-1] == event["id"]
        audit = client.get("/api/v1/audit-events", headers=auth_headers(admin_token)).get_json()["events"]
        comment_audit = next(item for item in audit if item["action"] == "case.comment_added")
        assert comment_audit["payload"] == {"event_id": event["id"]}
        assert "Checked supporting documents" not in str(comment_audit)

    def test_risk_assessment_rejects_unknown_fields_and_unknown_merchant(self, client, monkeypatch):
        monkeypatch.setitem(application.app.extensions, "risk_engine", DeterministicRiskEngine())
        token = register(client, "assessment-validation")["access_token"]
        extra_field = client.post(
            "/api/v1/risk-assessments",
            json={"merchant_id": "M0001", "date": "2026-01-01", "ignore": True},
            headers=auth_headers(token),
        )
        assert extra_field.status_code == 422
        missing_merchant = client.post(
            "/api/v1/risk-assessments",
            json={"merchant_id": "M0001", "date": "2026-01-01"},
            headers=auth_headers(token),
        )
        assert missing_merchant.status_code == 404

    def test_real_engine_persists_insufficient_evidence_without_opening_a_case(self, client):
        token = register(client, "insufficient-evidence")["access_token"]
        ingestion = client.post(
            "/api/v1/ingestions/merchant-days",
            json={"observations": observations("M8001", days=1)},
            headers=auth_headers(token, "batch-insufficient-0001"),
        )
        assert ingestion.status_code == 201
        assessment = client.post(
            "/api/v1/risk-assessments",
            json={"merchant_id": "M8001", "date": "2026-01-01"},
            headers=auth_headers(token),
        )
        assert assessment.status_code == 201, assessment.get_json()
        assert assessment.get_json()["status"] == "insufficient_evidence"
        assert assessment.get_json()["case_id"] is None

    def test_feedback_is_scoped_audited_and_requires_admin_verification(self, client, monkeypatch):
        admin_token, assessment = self._create_case(client, monkeypatch, "feedback")
        organization_id = client.get("/api/v1/auth/me", headers=auth_headers(admin_token)).get_json()["organization_id"]
        analyst_token = create_member_token(organization_id, "analyst-feedback@example.test", "analyst")

        created = client.post(
            f"/api/v1/risk-assessments/{assessment['id']}/feedback",
            json={"label": "false_positive", "notes": "The merchant supplied valid supporting invoices."},
            headers=auth_headers(analyst_token),
        )
        assert created.status_code == 201, created.get_json()
        feedback = created.get_json()
        assert feedback["label"] == "FALSE_POSITIVE"
        assert feedback["verified"] is False
        assert feedback["submitted_by_user_id"]

        duplicate = client.post(
            f"/api/v1/risk-assessments/{assessment['id']}/feedback",
            json={"label": "FALSE_POSITIVE", "notes": "The merchant supplied valid supporting invoices."},
            headers=auth_headers(analyst_token),
        )
        assert duplicate.status_code == 200
        assert duplicate.get_json()["id"] == feedback["id"]

        analyst_verify = client.post(
            f"/api/v1/feedback/{feedback['id']}/verify",
            json={},
            headers=auth_headers(analyst_token),
        )
        assert analyst_verify.status_code == 403

        verified = client.post(
            f"/api/v1/feedback/{feedback['id']}/verify",
            json={},
            headers=auth_headers(admin_token),
        )
        assert verified.status_code == 200
        assert verified.get_json()["verified"] is True
        assert verified.get_json()["verified_by_user_id"]
        assert verified.get_json()["verified_at"]

        events = client.get(f"/api/v1/cases/{assessment['case_id']}/events", headers=auth_headers(admin_token))
        assert [event["event_type"] for event in events.get_json()["events"]][-2:] == [
            "case.feedback_submitted",
            "case.feedback_verified",
        ]

        other_token = register(client, "feedback-other")["access_token"]
        foreign = client.get(
            f"/api/v1/risk-assessments/{assessment['id']}/feedback",
            headers=auth_headers(other_token),
        )
        assert foreign.status_code == 404

    @pytest.mark.parametrize("payload", [
        {"label": "NOT_A_LABEL", "notes": "A complete note."},
        {"label": "FALSE_POSITIVE", "notes": ""},
        {"label": "FALSE_POSITIVE", "notes": "A complete note.", "unexpected": True},
    ])
    def test_feedback_validation_rejects_malformed_payloads(self, client, monkeypatch, payload):
        suffix = f"feedback-validation-{payload['label'].lower().replace('_', '-')}"
        token, assessment = self._create_case(client, monkeypatch, suffix)
        response = client.post(
            f"/api/v1/risk-assessments/{assessment['id']}/feedback",
            json=payload,
            headers=auth_headers(token),
        )
        assert response.status_code == 422
