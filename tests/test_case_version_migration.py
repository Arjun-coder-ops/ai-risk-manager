"""Exercise case-version migration on disposable databases only."""

from datetime import date
import os
from pathlib import Path

from alembic import command
from alembic.config import Config
import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from backend.models import IngestionBatch, InvestigationCase, Merchant, MerchantDayObservation, Organization, RiskAssessment, User


@pytest.mark.parametrize("dialect", ["sqlite", "postgresql"])
def test_case_version_migration_preserves_existing_rows(tmp_path, monkeypatch, dialect):
    if dialect == "postgresql":
        url = os.environ.get("CASE_MIGRATION_TEST_DATABASE_URL")
        if not url:
            pytest.skip("Set CASE_MIGRATION_TEST_DATABASE_URL to an empty disposable PostgreSQL database")
        if not url.startswith(("postgresql://", "postgresql+psycopg://")):
            pytest.fail("CASE_MIGRATION_TEST_DATABASE_URL must point to PostgreSQL")
    else:
        url = f"sqlite:///{(tmp_path / 'case-migration.db').as_posix()}"
    # Render supplies a plain postgres:// URL; migrations must still use the
    # installed psycopg 3 driver, just like the application runtime.
    migration_url = url.replace("postgresql+psycopg://", "postgres://", 1) if dialect == "postgresql" else url
    monkeypatch.setenv("DATABASE_URL", migration_url)
    root = Path(__file__).resolve().parents[1]
    config = Config(str(root / "alembic.ini"))
    config.set_main_option("script_location", str(root / "migrations"))

    # Fresh installations currently create model metadata in revision 01.
    command.upgrade(config, "20261108_05")
    engine = create_engine(url)
    with Session(engine) as session:
        org = Organization(name="Migration", slug="migration-test")
        user = User(email="migration@example.test", password_hash="unused")
        session.add_all([org, user])
        session.flush()
        merchant = Merchant(organization_id=org.id, external_id="M1")
        batch = IngestionBatch(organization_id=org.id, created_by_user_id=user.id, idempotency_key="migration-key", payload_hash="hash", status="SUCCEEDED", received_count=1, accepted_count=1, rejected_count=0)
        session.add_all([merchant, batch])
        session.flush()
        observation = MerchantDayObservation(organization_id=org.id, merchant_id=merchant.id, ingestion_batch_id=batch.id, observation_date=date(2026, 1, 1), n_transactions=1, n_failed=0, avg_amount=1, amount_std=0, n_unique_users=1, n_new_users=1, n_devices=1, distinct_regions_seen=1)
        session.add(observation)
        session.flush()
        assessment = RiskAssessment(organization_id=org.id, merchant_day_observation_id=observation.id, model_version="test", policy_version="test", status="ok", evidence=[], policy_decision={})
        session.add(assessment)
        session.flush()
        case = InvestigationCase(organization_id=org.id, merchant_id=merchant.id, risk_assessment_id=assessment.id)
        session.add(case)
        session.commit()
        case_id = case.id

    # Simulate an existing installation created before the version column.
    with engine.begin() as connection:
        connection.execute(text("ALTER TABLE investigation_cases DROP COLUMN version"))
    command.upgrade(config, "head")
    with engine.connect() as connection:
        assert connection.execute(text("SELECT version FROM investigation_cases WHERE id = :id"), {"id": case_id}).scalar_one() == 1
    command.downgrade(config, "20261108_05")
    assert "version" not in {column["name"] for column in inspect(engine).get_columns("investigation_cases")}
    command.upgrade(config, "head")
    with engine.connect() as connection:
        assert connection.execute(text("SELECT version FROM investigation_cases WHERE id = :id"), {"id": case_id}).scalar_one() == 1
    with Session(engine) as first, Session(engine) as second:
        first_case = first.get(InvestigationCase, case_id)
        second_case = second.get(InvestigationCase, case_id)
        first_case.status = "IN_REVIEW"
        first.commit()
        second_case.status = "ESCALATED"
        with pytest.raises(StaleDataError):
            second.commit()
        second.rollback()
        second.refresh(second_case)
        assert second_case.status == "IN_REVIEW"
        assert second_case.version == 2
    engine.dispose()


def test_fresh_database_upgrade_handles_metadata_created_column(tmp_path, monkeypatch):
    url = f"sqlite:///{(tmp_path / 'fresh%test.db').as_posix()}"
    monkeypatch.setenv("DATABASE_URL", url)
    root = Path(__file__).resolve().parents[1]
    config = Config(str(root / "alembic.ini"))
    config.set_main_option("script_location", str(root / "migrations"))
    command.upgrade(config, "head")
    engine = create_engine(url)
    assert "version" in {column["name"] for column in inspect(engine).get_columns("investigation_cases")}
    engine.dispose()
