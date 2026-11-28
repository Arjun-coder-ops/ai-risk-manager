"""Concurrent membership invariants on SQLite and an optional disposable PostgreSQL DB."""

from concurrent.futures import ThreadPoolExecutor
import os
import threading
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.engine import make_url

from backend import tenant_members
from backend.auth import Principal
from backend.database import configure_database, create_schema, get_session
from backend.models import AuditEvent, Membership, Organization, User


@pytest.fixture(params=["sqlite", "postgresql"])
def member_database(request, tmp_path):
    if request.param == "postgresql":
        url = os.environ.get("MEMBERSHIP_TEST_DATABASE_URL")
        if not url:
            pytest.skip("Set MEMBERSHIP_TEST_DATABASE_URL to an isolated PostgreSQL test database")
        if make_url(url).get_backend_name() != "postgresql":
            pytest.fail("MEMBERSHIP_TEST_DATABASE_URL must point to PostgreSQL")
    else:
        url = f"sqlite:///{(tmp_path / 'members.db').as_posix()}"
    configure_database(url)
    create_schema()
    session = get_session()
    try:
        marker = uuid4().hex
        organization = Organization(name="Concurrency test", slug=f"test-{marker}")
        users = [User(email=f"{index}-{marker}@example.test", password_hash="unused") for index in range(2)]
        session.add_all([organization, *users])
        session.flush()
        session.add_all([Membership(organization_id=organization.id, user_id=user.id, role="admin") for user in users])
        session.commit()
        yield organization.id, [user.id for user in users]
    finally:
        session.close()
        configure_database()


@pytest.mark.parametrize("action", ["demote", "revoke"])
def test_concurrent_admin_removals_leave_one_active_admin(member_database, monkeypatch, action):
    organization_id, users = member_database
    second_attempted = threading.Event()
    first_checked = threading.Event()
    original_lock = tenant_members._lock_and_authorize_mutation
    original_check = tenant_members._is_last_admin

    def observed_lock(session, principal):
        if principal.user_id == users[1]:
            second_attempted.set()
        return original_lock(session, principal)

    def observed_check(session, membership, next_role=None):
        result = original_check(session, membership, next_role)
        if membership.user_id == users[0]:
            first_checked.set()
            assert second_attempted.wait(10)
        return result

    monkeypatch.setattr(tenant_members, "_lock_and_authorize_mutation", observed_lock)
    monkeypatch.setattr(tenant_members, "_is_last_admin", observed_check)

    def remove(index):
        principal = Principal(user_id=users[index], organization_id=organization_id, role="admin")
        try:
            if action == "demote":
                tenant_members.change_membership_role(users[index], {"role": "viewer"}, principal)
            else:
                tenant_members.revoke_membership(users[index], principal)
            return 200
        except tenant_members.TenantMembershipError as exc:
            return exc.status_code

    with ThreadPoolExecutor(max_workers=2) as executor:
        first = executor.submit(remove, 0)
        assert first_checked.wait(10)
        second = executor.submit(remove, 1)
        assert first.result(timeout=15) == 200
        assert second.result(timeout=15) == 409

    session = get_session()
    try:
        admins = session.scalars(select(Membership).join(User).where(
            Membership.organization_id == organization_id,
            Membership.role == "admin",
            User.is_active.is_(True),
        )).all()
        assert [member.user_id for member in admins] == [users[1]]
        events = session.scalars(select(AuditEvent).where(AuditEvent.organization_id == organization_id)).all()
        expected_action = "membership.role_changed" if action == "demote" else "membership.revoked"
        assert [event.action for event in events] == [expected_action]
    finally:
        session.close()


def test_mutation_rechecks_revoked_or_demoted_actor(member_database):
    organization_id, users = member_database
    stale = Principal(user_id=users[0], organization_id=organization_id, role="admin")
    admin = Principal(user_id=users[1], organization_id=organization_id, role="admin")
    tenant_members.change_membership_role(users[0], {"role": "viewer"}, admin)
    with pytest.raises(tenant_members.TenantMembershipError) as error:
        tenant_members.change_membership_role(users[1], {"role": "viewer"}, stale)
    assert error.value.status_code == 403
    tenant_members.revoke_membership(users[0], admin)
    with pytest.raises(tenant_members.TenantMembershipError) as error:
        tenant_members.revoke_membership(users[1], stale)
    assert error.value.status_code == 401


def test_inactive_admin_does_not_count_as_remaining_admin(member_database):
    organization_id, users = member_database
    session = get_session()
    try:
        session.get(User, users[1]).is_active = False
        session.commit()
    finally:
        session.close()
    admin = Principal(user_id=users[0], organization_id=organization_id, role="admin")
    with pytest.raises(tenant_members.TenantMembershipError) as error:
        tenant_members.change_membership_role(users[0], {"role": "viewer"}, admin)
    assert error.value.status_code == 409
    tenant_members.revoke_membership(users[1], admin)
