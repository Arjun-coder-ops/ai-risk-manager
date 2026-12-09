"""Deliver monitoring alert outbox records to an optional webhook."""

from __future__ import annotations

import argparse
import json
import os
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

from sqlalchemy import select

from backend.database import get_session
from backend.models import MonitoringNotification, utcnow


MAX_ATTEMPTS = 5


def dispatch_pending_notifications(session, *, webhook_url: str | None = None, limit: int = 20, timeout: float = 5.0) -> dict[str, int | str]:
    """Deliver a bounded batch, committing each result independently."""
    url = (webhook_url or os.environ.get("MONITORING_ALERT_WEBHOOK_URL", "")).strip()
    if not url:
        return {"status": "skipped", "reason": "MONITORING_ALERT_WEBHOOK_URL is not configured", "processed": 0, "delivered": 0, "failed": 0}
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return {"status": "skipped", "reason": "MONITORING_ALERT_WEBHOOK_URL must be an http(s) URL", "processed": 0, "delivered": 0, "failed": 0}
    if limit < 1 or timeout <= 0:
        raise ValueError("limit must be positive and timeout must be greater than zero.")
    statement = select(MonitoringNotification).where(
        MonitoringNotification.status.in_(("PENDING", "FAILED")),
        MonitoringNotification.attempt_count < MAX_ATTEMPTS,
    ).order_by(MonitoringNotification.created_at, MonitoringNotification.id).limit(limit)
    if session.bind is not None and session.bind.dialect.name == "postgresql":
        statement = statement.with_for_update(skip_locked=True)
    notifications = session.scalars(statement).all()
    delivered = failed = 0
    for notification in notifications:
        notification.attempt_count += 1
        notification.last_attempt_at = utcnow()
        try:
            body = json.dumps({
                "event": "model_monitoring.alert",
                "notification_id": notification.id,
                "organization_id": notification.organization_id,
                "model_version": notification.model_version,
                "metric_name": notification.metric_name,
                "severity": notification.severity,
                **notification.payload,
            }).encode("utf-8")
            request = Request(url, data=body, headers={"Content-Type": "application/json"}, method="POST")
            with urlopen(request, timeout=timeout) as response:
                if not 200 <= int(response.status) < 300:
                    raise RuntimeError(f"webhook returned HTTP {response.status}")
            notification.status = "DELIVERED"
            notification.delivered_at = utcnow()
            notification.last_error = None
            delivered += 1
        except (HTTPError, URLError, OSError, RuntimeError, ValueError) as exc:
            notification.status = "FAILED"
            notification.last_error = str(exc)[:512]
            failed += 1
        session.commit()
    return {"status": "completed", "processed": len(notifications), "delivered": delivered, "failed": failed}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=20)
    parser.add_argument("--timeout", type=float, default=5.0)
    parser.add_argument("--once", action="store_true", help="Deliver one batch, then exit.")
    parser.add_argument("--poll-seconds", type=float, default=10.0)
    args = parser.parse_args()
    if args.limit < 1 or args.timeout <= 0 or args.poll_seconds <= 0:
        parser.error("limit must be positive; timeout and poll-seconds must be greater than zero.")
    while True:
        session = get_session()
        try:
            print(json.dumps(dispatch_pending_notifications(session, limit=args.limit, timeout=args.timeout), indent=2), flush=True)
        finally:
            session.close()
        if args.once:
            return
        time.sleep(args.poll_seconds)


if __name__ == "__main__":
    main()
