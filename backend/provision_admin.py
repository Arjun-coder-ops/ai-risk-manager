"""Privately create an organization administrator using direct database access.

Run in an interactive terminal. Credentials are read with getpass and are never
passed as command-line arguments or sent to the public bootstrap endpoint.
"""
from getpass import getpass
import os
import secrets

from backend.database import configure_database
from backend.tenant_auth import TenantAuthError, register_bootstrap


def main() -> int:
    print("Create an organization administrator using an existing PostgreSQL database.")
    print("Use the external database URL; keep it and your password private.")
    try:
        url = getpass("External PostgreSQL URL (hidden): ").strip()
        if not url.startswith(("postgres://", "postgresql://", "postgresql+psycopg://")):
            print("A PostgreSQL connection URL is required.")
            return 1
        organization_name = input("Organization name: ").strip()
        organization_slug = input("Organization slug: ").strip()
        email = input("Administrator email: ").strip()
        password = getpass("Password (at least 12 characters, hidden): ")
        confirmation = getpass("Confirm password (hidden): ")
        if password != confirmation:
            print("Passwords do not match. No account was created.")
            return 1
        # The URL is scoped to this process. The random signing value is used
        # only to satisfy the existing registration service; its token is not
        # displayed or used to log into the deployed service.
        os.environ["DATABASE_URL"] = url
        configure_database()
        register_bootstrap(
            {"email": email, "password": password, "organization_name": organization_name, "organization_slug": organization_slug},
            bootstrap_enabled=True,
            configured_secret=secrets.token_urlsafe(48),
        )
    except (EOFError, KeyboardInterrupt):
        print("\nAccount creation cancelled.")
        return 1
    except TenantAuthError as exc:
        print(f"Account was not created: {exc.reason}")
        return 1
    except Exception:
        # Connection exceptions may contain database credentials: never print
        # them. Use hosting diagnostics to investigate a failed connection.
        print("Account was not created. Check database connectivity and migrations.")
        return 1
    finally:
        configure_database()
    print("Administrator created. Sign in on the website with the details you chose.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
