"""Unit coverage for deterministic model-monitoring alert policies."""

from backend.monitoring import assess_metric, summarize_metrics


def test_monitoring_policy_classifies_quality_and_drift_levels():
    assert assess_metric("drift.psi", 0.05)["status"] == "ok"
    assert assess_metric("drift.psi", 0.15)["status"] == "warning"
    assert assess_metric("drift.psi", 0.25)["status"] == "critical"
    assert assess_metric("quality.high_precision", 0.94)["status"] == "warning"
    assert assess_metric("quality.high_precision", 0.89)["status"] == "critical"
    assert assess_metric("future.metric", 1.0)["status"] == "unconfigured"


def test_summary_separates_active_alerts():
    result = summarize_metrics([
        {"metric_name": "quality.high_precision", "metric_value": 0.96},
        {"metric_name": "drift.psi", "metric_value": 0.21},
    ])
    assert [item["metric_name"] for item in result["alerts"]] == ["drift.psi"]
    assert result["metrics"][0]["metric_name"] == "drift.psi"
