"""Coverage for the monitoring alert notification outbox dispatcher."""

from backend.database import configure_database, create_schema, get_session
from backend.models import MonitoringNotification
from types import SimpleNamespace

from backend.monitoring_notifications import dispatch_pending_notifications, render_notification_payload


class _Response:
    status = 204

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False


def test_provider_templates_are_stable():
    notification = SimpleNamespace(
        id="notification-1",
        organization_id="org-1",
        model_version="fraud-spike-v3",
        metric_name="drift.psi",
        severity="critical",
        payload={"reason": "drift.psi is critical"},
    )
    assert render_notification_payload(notification, "generic")["template_version"] == "monitoring-alert-v1"
    assert "blocks" in render_notification_payload(notification, "slack")
    assert render_notification_payload(notification, "teams")["@type"] == "MessageCard"


def test_dispatcher_delivers_pending_alert_and_tracks_attempt(tmp_path, monkeypatch):
    configure_database(f"sqlite:///{(tmp_path / 'notifications.db').as_posix()}")
    create_schema()
    session = get_session()
    try:
        notification = MonitoringNotification(
            organization_id="org-1",
            model_version="fraud-spike-v3",
            metric_name="drift.psi",
            severity="critical",
            payload={"metric_value": 0.25},
        )
        session.add(notification)
        session.commit()
        monkeypatch.setattr("backend.monitoring_notifications.urlopen", lambda *_args, **_kwargs: _Response())
        result = dispatch_pending_notifications(session, webhook_url="https://alerts.example.test/hook")
        session.refresh(notification)
        assert result == {"status": "completed", "processed": 1, "delivered": 1, "failed": 0}
        assert notification.status == "DELIVERED"
        assert notification.attempt_count == 1
        assert notification.delivered_at is not None
    finally:
        session.close()
        configure_database()


def test_dispatcher_leaves_outbox_pending_without_configuration(tmp_path):
    configure_database(f"sqlite:///{(tmp_path / 'notifications.db').as_posix()}")
    create_schema()
    session = get_session()
    try:
        result = dispatch_pending_notifications(session)
        assert result["status"] == "skipped"
        assert result["processed"] == 0
    finally:
        session.close()
        configure_database()
