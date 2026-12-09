"""Build reproducible evidence for a model promotion decision.

The report uses the frozen chronological validation split and the thresholds
already selected by training. It never tunes against the held-out test split.
The resulting JSON is suitable for recording on a registered model release.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys
import time

import pandas as pd
from sklearn.metrics import average_precision_score, precision_score

ROOT = Path(__file__).resolve().parents[1]
MODEL_DIR = ROOT / "model"
if str(MODEL_DIR) not in sys.path:
    sys.path.insert(0, str(MODEL_DIR))

from artifact_integrity import load_trusted_model  # noqa: E402
from features import FEATURE_COLUMNS  # noqa: E402
from split import time_split  # noqa: E402


def percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    if not ordered:
        raise ValueError("At least one latency sample is required.")
    position = (len(ordered) - 1) * fraction
    lower = int(position)
    upper = min(lower + 1, len(ordered) - 1)
    return ordered[lower] + (ordered[upper] - ordered[lower]) * (position - lower)


def build_report(*, model_path: Path, meta_path: Path, features_path: Path, latency_repeats: int = 8) -> dict:
    if latency_repeats < 2:
        raise ValueError("latency_repeats must be at least 2.")
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    artifact_bytes = model_path.read_bytes()
    artifact_checksum = hashlib.sha256(artifact_bytes).hexdigest()
    model = load_trusted_model(str(model_path))
    frame = pd.read_csv(features_path, parse_dates=["date"])
    _, validation, _ = time_split(frame)
    if validation.empty:
        raise ValueError("The chronological validation split is empty.")
    X_validation = validation[FEATURE_COLUMNS]
    y_validation = validation["label_fraud_spike"].to_numpy()
    scores = model.predict_proba(X_validation)[:, 1]
    high_predictions = scores >= float(meta["high_threshold"])

    sample = X_validation.iloc[: min(256, len(X_validation))]
    for _ in range(2):
        model.predict_proba(sample)
    latency_samples: list[float] = []
    for _ in range(latency_repeats):
        started = time.perf_counter()
        model.predict_proba(sample)
        latency_samples.append((time.perf_counter() - started) * 1000)

    return {
        "report_version": "promotion-evidence-v1",
        "model_version": meta["model_version"],
        "feature_schema_version": meta.get("feature_schema_version"),
        "artifact_checksum": artifact_checksum,
        "artifact_verified": True,
        "evaluation_scope": "chronological_validation",
        "validation_rows": int(len(validation)),
        "validation_pr_auc": round(float(average_precision_score(y_validation, scores)), 6),
        "high_precision": round(float(precision_score(y_validation, high_predictions, zero_division=0)), 6),
        "p95_latency_ms": round(percentile(latency_samples, 0.95), 4),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", type=Path, default=ROOT / "model" / "artifacts" / "model.joblib")
    parser.add_argument("--meta", type=Path, default=ROOT / "model" / "artifacts" / "model_meta.json")
    parser.add_argument("--features", type=Path, default=ROOT / "data" / "processed" / "features.csv")
    parser.add_argument("--output", type=Path, default=ROOT / "evaluation" / "promotion_evidence.json")
    parser.add_argument("--latency-repeats", type=int, default=8)
    args = parser.parse_args()
    report = build_report(model_path=args.model, meta_path=args.meta, features_path=args.features, latency_repeats=args.latency_repeats)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
