"""Promotion evidence gates for registered model releases."""

from __future__ import annotations

import math
from typing import Any


VALIDATION_PR_AUC_MIN = 0.90
HIGH_PRECISION_MIN = 0.95
PRODUCTION_P95_LATENCY_MAX_MS = 100.0


class PromotionGateError(ValueError):
    """Raised when a release lacks acceptable promotion evidence."""


def _number(evidence: dict[str, Any], key: str) -> float:
    value = evidence.get(key)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
        raise PromotionGateError(f"{key} must be a finite number.")
    return float(value)


def validate_promotion_evidence(stage: str, evidence: Any) -> dict[str, Any]:
    """Validate and normalize the evidence required for a lifecycle stage.

    These are acceptance gates, not claims about the serving model's live
    performance. Evidence is persisted with the release for auditability.
    """
    if stage not in {"validated", "production"}:
        return evidence if isinstance(evidence, dict) else {}
    if not isinstance(evidence, dict):
        raise PromotionGateError("promotion evidence is required for validated and production stages.")

    pr_auc = _number(evidence, "validation_pr_auc")
    if not 0 <= pr_auc <= 1 or pr_auc < VALIDATION_PR_AUC_MIN:
        raise PromotionGateError(f"validation_pr_auc must be at least {VALIDATION_PR_AUC_MIN:.2f}.")
    precision = _number(evidence, "high_precision")
    if not 0 <= precision <= 1 or precision < HIGH_PRECISION_MIN:
        raise PromotionGateError(f"high_precision must be at least {HIGH_PRECISION_MIN:.2f}.")
    if evidence.get("artifact_verified") is not True:
        raise PromotionGateError("artifact_verified must be true.")

    normalized = dict(evidence)
    normalized["validation_pr_auc"] = pr_auc
    normalized["high_precision"] = precision
    normalized["artifact_verified"] = True
    if stage == "production":
        latency = _number(evidence, "p95_latency_ms")
        if latency < 0 or latency > PRODUCTION_P95_LATENCY_MAX_MS:
            raise PromotionGateError(
                f"p95_latency_ms must be between 0 and {PRODUCTION_P95_LATENCY_MAX_MS:.0f}."
            )
        normalized["p95_latency_ms"] = latency
    return normalized
