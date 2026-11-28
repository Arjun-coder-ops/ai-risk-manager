"""Framework-neutral tenant membership administration service."""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from backend.auth import Principal
from backend.database import get_session
from backend.models import AuditEvent, Membership, Organization, User
from backend.tenant_auth import EMAIL_PATTERN


MEMBERSHIP_ROLES = frozenset({"admin", "analyst", "investigator", "viewer"})


class TenantMembershipError(Exception):
    """A safe, status-aware membership administration failure."""

    def __init__(self, reason: str, status_code: int) -> None:
        super().__init__(reason)
        self.reason = reason
        self.status_code = status_code


@dataclass(frozen=True)
class MemberRecord:
    user_id: str
    email: str
    role: str
    is_active: bool
    created_at: str

    @classmethod
    def from_models(cls, membership: Membership, user: User) -> "MemberRecord":
        return cls(
            user_id=user.id,
            email=user.email,
            role=membership.role,
            is_active=user.is_active,
            created_at=membership.created_at.isoformat(),
        )

    def to_dict(self) -> dict:
        return {
            "user_id": self.user_id,
            "email": self.email,
            "role": self.role,
            "is_active": self.is_active,
            "created_at": self.created_at,
        }


def _exact_object(payload: object, fields: frozenset[str]) -> dict:
    if not isinstance(payload, dict) or set(payload) != fields:
        joined = " and ".join(sorted(fields))
        raise TenantMembershipError(f"Request body must contain only {joined}.", 422)
    return payload


def _grant_values(payload: object) -> tuple[str, str]:
    body = _exact_object(payload, frozenset({"email", "role"}))
    email = body["email"].strip().lower() if isinstance(body["email"], str) else ""
    role = body["role"]
    if not EMAIL_PATTERN.fullmatch(email):
        raise TenantMembershipError("email must be a valid address.", 422)
    if not isinstance(role, str) or role not in MEMBERSHIP_ROLES:
        raise TenantMembershipError(f"role must be one of {sorted(MEMBERSHIP_ROLES)}.", 422)
    return email, role


def _role_value(payload: object) -> str:
    body = _exact_object(payload, frozenset({"role"}))
    role = body["role"]
    if not isinstance(role, str) or role not in MEMBERSHIP_ROLES:
        raise TenantMembershipError(f"role must be one of {sorted(MEMBERSHIP_ROLES)}.", 422)
    return role


def _membership_context(session, user_id: str, organization_id: str) -> tuple[Membership, User] | None:
    return session.execute(
        select(Membership, User)
        .join(User, User.id == Membership.user_id)
        .where(Membership.organization_id == organization_id, Membership.user_id == user_id)
    ).one_or_none()


def _is_last_admin(session, membership: Membership, next_role: str | None = None) -> bool:
    if membership.role != "admin" or next_role == "admin":
        return False
    user = session.get(User, membership.user_id)
    if user is None or not user.is_active:
        return False
    administrator_ids = session.scalars(select(Membership.id).join(User, User.id == Membership.user_id).where(
        Membership.organization_id == membership.organization_id,
        Membership.role == "admin",
        User.is_active.is_(True),
    )).all()
    return len(administrator_ids) <= 1


def _lock_and_authorize_mutation(session, principal: Principal) -> None:
    """Serialize organization membership writes and recheck the caller under the lock."""
    dialect = session.get_bind().dialect.name
    if dialect == "sqlite":
        # SQLite has no row locks. Acquire its write lock before any reads.
        session.connection().exec_driver_sql("BEGIN IMMEDIATE")
        organization = session.get(Organization, principal.organization_id)
    elif dialect == "postgresql":
        organization = session.scalar(
            select(Organization).where(Organization.id == principal.organization_id).with_for_update()
        )
    else:
        raise TenantMembershipError("Membership database is unsupported.", 503)
    if organization is None:
        raise TenantMembershipError("Access token no longer has an active membership.", 401)
    context = _membership_context(session, principal.user_id, principal.organization_id)
    if context is None or not context[1].is_active:
        raise TenantMembershipError("Access token no longer has an active membership.", 401)
    if context[0].role != "admin":
        raise TenantMembershipError("Insufficient role for this action.", 403)


def _unavailable() -> TenantMembershipError:
    return TenantMembershipError("Membership dependency is unavailable.", 503)


def list_members(principal: Principal) -> list[MemberRecord]:
    session = None
    try:
        session = get_session()
        members = session.execute(
            select(Membership, User)
            .join(User, User.id == Membership.user_id)
            .where(Membership.organization_id == principal.organization_id)
            .order_by(User.email)
        ).all()
        return [MemberRecord.from_models(membership, user) for membership, user in members]
    except SQLAlchemyError:
        raise _unavailable() from None
    finally:
        if session is not None:
            session.close()


def grant_membership(payload: object, principal: Principal) -> MemberRecord:
    email, role = _grant_values(payload)
    session = None
    try:
        session = get_session()
        _lock_and_authorize_mutation(session, principal)
        user = session.scalar(select(User).where(User.email == email))
        if user is None:
            raise TenantMembershipError("No active account exists for this email.", 404)
        if not user.is_active:
            raise TenantMembershipError("The account is inactive and cannot be granted access.", 422)
        existing = session.scalar(select(Membership).where(
            Membership.organization_id == principal.organization_id,
            Membership.user_id == user.id,
        ))
        if existing is not None:
            raise TenantMembershipError("This account already has a membership in the organization.", 409)
        membership = Membership(organization_id=principal.organization_id, user_id=user.id, role=role)
        session.add(membership)
        session.flush()
        session.add(AuditEvent(
            organization_id=principal.organization_id,
            actor_user_id=principal.user_id,
            action="membership.granted",
            entity_type="membership",
            entity_id=membership.id,
            payload={"user_id": user.id, "role": role},
        ))
        session.commit()
        return MemberRecord.from_models(membership, user)
    except TenantMembershipError:
        if session is not None:
            session.rollback()
        raise
    except SQLAlchemyError:
        if session is not None:
            session.rollback()
        raise _unavailable() from None
    except Exception:
        if session is not None:
            session.rollback()
        raise
    finally:
        if session is not None:
            session.close()


def change_membership_role(user_id: str, payload: object, principal: Principal) -> MemberRecord:
    role = _role_value(payload)
    session = None
    try:
        session = get_session()
        _lock_and_authorize_mutation(session, principal)
        context = _membership_context(session, user_id, principal.organization_id)
        if context is None:
            raise TenantMembershipError("Organization member was not found.", 404)
        membership, user = context
        if _is_last_admin(session, membership, role):
            raise TenantMembershipError("The organization must retain at least one admin.", 409)
        previous_role = membership.role
        membership.role = role
        if previous_role != role:
            session.add(AuditEvent(
                organization_id=principal.organization_id,
                actor_user_id=principal.user_id,
                action="membership.role_changed",
                entity_type="membership",
                entity_id=membership.id,
                payload={"user_id": user.id, "previous_role": previous_role, "role": role},
            ))
            session.commit()
        return MemberRecord.from_models(membership, user)
    except TenantMembershipError:
        if session is not None:
            session.rollback()
        raise
    except SQLAlchemyError:
        if session is not None:
            session.rollback()
        raise _unavailable() from None
    except Exception:
        if session is not None:
            session.rollback()
        raise
    finally:
        if session is not None:
            session.close()


def revoke_membership(user_id: str, principal: Principal) -> None:
    session = None
    try:
        session = get_session()
        _lock_and_authorize_mutation(session, principal)
        context = _membership_context(session, user_id, principal.organization_id)
        if context is None:
            raise TenantMembershipError("Organization member was not found.", 404)
        membership, user = context
        if _is_last_admin(session, membership):
            raise TenantMembershipError("The organization must retain at least one admin.", 409)
        membership_id = membership.id
        session.delete(membership)
        session.add(AuditEvent(
            organization_id=principal.organization_id,
            actor_user_id=principal.user_id,
            action="membership.revoked",
            entity_type="membership",
            entity_id=membership_id,
            payload={"user_id": user.id, "email": user.email},
        ))
        session.commit()
    except TenantMembershipError:
        if session is not None:
            session.rollback()
        raise
    except SQLAlchemyError:
        if session is not None:
            session.rollback()
        raise _unavailable() from None
    except Exception:
        if session is not None:
            session.rollback()
        raise
    finally:
        if session is not None:
            session.close()
