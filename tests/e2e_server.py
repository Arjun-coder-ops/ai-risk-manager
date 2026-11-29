"""Start a disposable, seeded backend solely for local browser integration tests."""
from datetime import date
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main():
    # Never read the developer's configured database or credentials in this process.
    with TemporaryDirectory(prefix="risk-browser-test-") as directory:
        os.environ["DATABASE_URL"] = f"sqlite:///{(Path(directory) / 'e2e.db').as_posix()}"
        os.environ["JWT_SECRET"] = "browser-test-only-secret-at-least-32-characters"
        os.environ["ALLOW_BOOTSTRAP_REGISTRATION"] = "false"
        from werkzeug.security import generate_password_hash
        import uvicorn
        from backend.database import create_schema, get_session
        from backend.models import (
            IngestionBatch, InvestigationCase, InvestigationEvent, Membership,
            Merchant, MerchantDayObservation, Organization, RiskAssessment, User,
        )

        create_schema()
        with get_session() as session:
            org = Organization(slug="browser-test", name="Browser Test Organization")
            foreign_org = Organization(slug="other-test", name="Other Test Organization")
            admin = User(email="admin@browser.test", password_hash=generate_password_hash("browser-test-password"))
            viewer = User(email="viewer@browser.test", password_hash=generate_password_hash("browser-test-password"))
            other = User(email="other@browser.test", password_hash=generate_password_hash("browser-test-password"))
            session.add_all([org, foreign_org, admin, viewer, other]); session.flush()
            session.add_all([
                Membership(organization_id=org.id, user_id=admin.id, role="admin"),
                Membership(organization_id=org.id, user_id=viewer.id, role="viewer"),
                Membership(organization_id=foreign_org.id, user_id=other.id, role="admin"),
            ])
            merchant = Merchant(organization_id=org.id, external_id="M-BROWSER", display_name="Browser Test Merchant")
            batch = IngestionBatch(organization_id=org.id, created_by_user_id=admin.id, idempotency_key="browser-batch", payload_hash="test", received_count=1, accepted_count=1, rejected_count=0)
            session.add_all([merchant, batch]); session.flush()
            observation = MerchantDayObservation(organization_id=org.id, merchant_id=merchant.id, ingestion_batch_id=batch.id, observation_date=date(2026, 1, 1), n_transactions=100, n_failed=5, avg_amount=50.0, amount_std=10.0, n_unique_users=80, n_new_users=10, n_devices=60, distinct_regions_seen=2)
            session.add(observation); session.flush()
            assessment = RiskAssessment(organization_id=org.id, merchant_day_observation_id=observation.id, model_version="synthetic-test-model", policy_version="synthetic-test-policy", risk_score=0.91, risk_level="HIGH", status="ok", evidence=[{"feature_label": "Test volume", "observed_value_direction": "below_historical_baseline", "attribution_direction": "increases_model_estimated_risk", "explanation_provenance": {"method": "tree_shap"}}], policy_decision={"action_description": "Review synthetic case."})
            session.add(assessment); session.flush()
            case = InvestigationCase(organization_id=org.id, merchant_id=merchant.id, risk_assessment_id=assessment.id, status="OPEN", priority="HIGH")
            session.add(case); session.flush()
            session.add(InvestigationEvent(organization_id=org.id, case_id=case.id, actor_user_id=admin.id, event_type="case.created_from_risk_assessment", payload={}))
            session.commit()
        # Test-only deterministic engine: exercise the real assessment endpoint
        # without depending on a model artifact or making performance claims.
        from backend.asgi import app, flask_app

        class BrowserRiskEngine:
            model_version = "synthetic-test-model"

            def score_merchant_day(self, history, target_date, merchant_id):
                return SimpleNamespace(status="ok", risk_score=0.91, risk_level="HIGH", model_version=self.model_version, policy_version="synthetic-test-policy", signals=[{"feature_label": "Test volume", "observed_value_direction": "below_historical_baseline", "attribution_direction": "increases_model_estimated_risk", "explanation_provenance": {"method": "tree_shap"}}], policy_decision={"action_description": "Review synthetic case."}, recommended_action="Review synthetic case.", reason=None)

        flask_app.extensions["risk_engine"] = BrowserRiskEngine()
        uvicorn.run(app, host="127.0.0.1", port=18765, log_level="warning")


if __name__ == "__main__":
    main()
