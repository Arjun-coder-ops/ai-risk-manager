"""Deterministic alert policies for model drift and quality snapshots."""

from __future__ import annotations

from typing import Any


MONITORING_POLICIES: dict[str, dict[str, float | str]] = {
    "drift.psi": {"direction": "max", "warning": 0.10, "critical": 0.20},
    "quality.high_precision": {"direction": "min", "warning": 0.95, "critical": 0.90},
    "quality.pr_auc": {"direction": "min", "warning": 0.90, "critical": 0.85},
}


def assess_metric(metric_name: str, metric_value: float) -> dict[str, Any]:
    """Return a stable status and human-readable reason for one observation."""
    policy = MONITORING_POLICIES.get(metric_name)
    if policy is None:
        return {
            "status": "unconfigured",
            "reason": "No alert threshold is configured for this metric.",
            "thresholds": None,
        }
    direction = policy["direction"]
    warning = float(policy["warning"])
    critical = float(policy["critical"])
    if direction == "max":
        status = "critical" if metric_value >= critical else "warning" if metric_value >= warning else "ok"
        reason = f"{metric_name} is {status} (target below {warning:g}; critical at {critical:g})."
    else:
        status = "critical" if metric_value <= critical else "warning" if metric_value <= warning else "ok"
        reason = f"{metric_name} is {status} (target above {warning:g}; critical at {critical:g})."
    return {
        "status": status,
        "reason": reason,
        "thresholds": {"direction": direction, "warning": warning, "critical": critical},
    }


def summarize_metrics(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Annotate latest metric records and return active alerts separately."""
    metrics: list[dict[str, Any]] = []
    for record in sorted(records, key=lambda item: item["metric_name"]):
        annotated = dict(record)
        annotated.update(assess_metric(record["metric_name"], float(record["metric_value"])))
        metrics.append(annotated)
    return {
        "metrics": metrics,
        "alerts": [item for item in metrics if item["status"] in {"warning", "critical", "unconfigured"}],
    }
