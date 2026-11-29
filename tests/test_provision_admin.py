from werkzeug.security import check_password_hash
from sqlalchemy import select

from backend import provision_admin
from backend.database import configure_database, create_schema, get_session
from backend.models import Membership, Organization, User


def test_provision_admin_creates_account_without_printing_secrets(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("DATABASE_URL", "sqlite:///unused.db")
    configure_database(f"sqlite:///{(tmp_path / 'provision.db').as_posix()}")
    create_schema()
    # Keep the isolated database selected while exercising the real service.
    monkeypatch.setattr(provision_admin, "configure_database", lambda: None)
    values = iter(["Example", "example-org", "admin@example.test"])
    passwords = iter(["postgres://secret-user:secret-pass@host/db", "private-test-passphrase", "private-test-passphrase"])
    monkeypatch.setattr("builtins.input", lambda _: next(values))
    monkeypatch.setattr(provision_admin, "getpass", lambda _: next(passwords))
    try:
        assert provision_admin.main() == 0
        output = capsys.readouterr().out
        assert "Administrator created" in output
        assert "secret-pass" not in output and "private-test-passphrase" not in output
        with get_session() as session:
            user = session.scalar(select(User).where(User.email == "admin@example.test"))
            org = session.scalar(select(Organization).where(Organization.slug == "example-org"))
            assert user is not None and org is not None
            assert check_password_hash(user.password_hash, "private-test-passphrase")
            assert session.scalar(select(Membership).where(Membership.user_id == user.id)).role == "admin"
    finally:
        configure_database()


def test_provision_admin_rejects_mismatched_password_without_connecting(monkeypatch, capsys):
    values = iter(["Example", "example-org", "admin@example.test"])
    passwords = iter(["postgres://example/db", "password-one", "password-two"])
    monkeypatch.setattr("builtins.input", lambda _: next(values))
    monkeypatch.setattr(provision_admin, "getpass", lambda _: next(passwords))
    attempted = []
    monkeypatch.setattr(provision_admin, "register_bootstrap", lambda *args, **kwargs: attempted.append(True))
    assert provision_admin.main() == 1
    assert not attempted
    assert "Passwords do not match" in capsys.readouterr().out
