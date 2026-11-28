"""Tenant-scoped audit event listing shared by API adapters."""

from sqlalchemy import func, select

from backend.models import AuditEvent


def list_tenant_audit_events(session, organization_id: str, *, page: int, limit: int) -> dict:
    condition = AuditEvent.organization_id == organization_id
    total = int(session.scalar(select(func.count()).select_from(AuditEvent).where(condition)) or 0)
    events = session.scalars(
        select(AuditEvent).where(condition)
        .order_by(AuditEvent.created_at.desc(), AuditEvent.id.desc())
        .offset((page - 1) * limit).limit(limit)
    ).all()
    return {
        "events": [{
            "id": event.id, "actor_user_id": event.actor_user_id, "action": event.action, "entity_type": event.entity_type,
            "entity_id": event.entity_id, "payload": event.payload, "created_at": event.created_at.isoformat(),
        } for event in events],
        "pagination": {
            "page": page, "limit": limit, "total": total,
            "total_pages": (total + limit - 1) // limit if total else 0,
        },
    }
