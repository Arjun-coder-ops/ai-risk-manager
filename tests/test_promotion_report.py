"""Regression coverage for reproducible model promotion evidence."""

from pathlib import Path

from evaluation.promotion_report import build_report


def test_promotion_report_uses_chronological_validation_and_emits_gate_fields():
    report = build_report(
        model_path=Path("model/artifacts/model.joblib"),
        meta_path=Path("model/artifacts/model_meta.json"),
        features_path=Path("data/processed/features.csv"),
        latency_repeats=2,
    )
    assert report["report_version"] == "promotion-evidence-v1"
    assert report["evaluation_scope"] == "chronological_validation"
    assert report["artifact_verified"] is True
    assert report["validation_rows"] > 0
    assert 0 <= report["validation_pr_auc"] <= 1
    assert 0 <= report["high_precision"] <= 1
    assert report["p95_latency_ms"] >= 0
