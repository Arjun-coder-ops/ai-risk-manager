"""Tenant-scoped merchant listing shared by the Flask and ASGI APIs."""

from sqlalchemy import func, select

from backend.models import Merchant


def list_tenant_merchants(session, organization_id: str, *, page: int, limit: int) -> dict:
    condition = Merchant.organization_id == organization_id
    total = int(session.scalar(select(func.count()).select_from(Merchant).where(condition)) or 0)
    merchants = session.scalars(
        select(Merchant).where(condition).order_by(Merchant.external_id)
        .offset((page - 1) * limit).limit(limit)
    ).all()
    return {
        "merchants": [
            {"id": merchant.id, "merchant_id": merchant.external_id, "display_name": merchant.display_name}
            for merchant in merchants
        ],
        "pagination": {
            "page": page, "limit": limit, "total": total,
            "total_pages": (total + limit - 1) // limit if total else 0,
        },
    }
