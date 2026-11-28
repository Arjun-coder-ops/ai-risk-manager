"""Shared tenant-scoped ingestion batch retrieval and serialization."""

from sqlalchemy import select

from backend.models import IngestionBatch


def serialize_batch(batch: IngestionBatch, replayed: bool = False) -> dict:
    return {
        "id": batch.id,
        "status": batch.status,
        "received_count": batch.received_count,
        "accepted_count": batch.accepted_count,
        "rejected_count": batch.rejected_count,
        "error_summary": batch.error_summary,
        "created_at": batch.created_at.isoformat(),
        "idempotent_replay": replayed,
    }


def get_tenant_batch(session, organization_id: str, batch_id: str) -> IngestionBatch | None:
    return session.scalar(select(IngestionBatch).where(
        IngestionBatch.id == batch_id,
        IngestionBatch.organization_id == organization_id,
    ))
