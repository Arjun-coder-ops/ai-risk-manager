"""Serving must check the trusted digest before deserializing an artifact."""

import hashlib
import json
from pathlib import Path

import pytest

from model import artifact_integrity


def test_modified_artifact_is_rejected_before_deserialization(tmp_path, monkeypatch):
    artifact = tmp_path / "model.joblib"
    artifact.write_bytes(b"untrusted bytes")
    monkeypatch.delenv("TRUSTED_MODEL_SHA256", raising=False)
    monkeypatch.setattr(artifact_integrity.joblib, "load", lambda _: pytest.fail("untrusted bytes were deserialized"))
    with pytest.raises(artifact_integrity.ArtifactIntegrityError, match="does not match"):
        artifact_integrity.load_trusted_model(str(artifact))


def test_approved_digest_deserializes_the_same_verified_bytes(tmp_path, monkeypatch):
    content = b"approved test artifact"
    artifact = tmp_path / "model.joblib"
    artifact.write_bytes(content)
    monkeypatch.setenv("TRUSTED_MODEL_SHA256", hashlib.sha256(content).hexdigest().upper())

    def inspect_verified_bytes(stream):
        artifact.write_bytes(b"replaced artifact")
        assert stream.read() == content
        return "verified"

    monkeypatch.setattr(artifact_integrity.joblib, "load", inspect_verified_bytes)
    assert artifact_integrity.load_trusted_model(str(artifact)) == "verified"


def test_invalid_digest_is_rejected_before_open_or_deserialization(tmp_path, monkeypatch):
    monkeypatch.setenv("TRUSTED_MODEL_SHA256", "not-a-sha256")
    monkeypatch.setattr(artifact_integrity.joblib, "load", lambda _: pytest.fail("invalid digest was accepted"))
    with pytest.raises(artifact_integrity.ArtifactIntegrityError, match="64-character"):
        artifact_integrity.load_trusted_model(str(tmp_path / "missing.joblib"))


def test_risk_engine_rejects_tampered_model_before_loading(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "model"))
    from risk_engine import RiskEngine, RiskEngineError

    artifact = tmp_path / "model.joblib"
    artifact.write_bytes(b"tampered")
    monkeypatch.delenv("TRUSTED_MODEL_SHA256", raising=False)
    monkeypatch.setattr(artifact_integrity.joblib, "load", lambda _: pytest.fail("tampered model was deserialized"))
    with pytest.raises(RiskEngineError, match="trusted SHA-256"):
        RiskEngine(model_path=str(artifact))


def test_offline_evaluation_rejects_tampered_model_before_loading(tmp_path, monkeypatch):
    from evaluation import evaluate
    from artifact_integrity import ArtifactIntegrityError

    artifact = tmp_path / "model.joblib"
    artifact.write_bytes(b"tampered")
    monkeypatch.delenv("TRUSTED_MODEL_SHA256", raising=False)
    monkeypatch.setattr(evaluate, "MODEL_PATH", str(artifact))
    monkeypatch.setattr(artifact_integrity.joblib, "load", lambda _: pytest.fail("tampered model was deserialized"))
    with pytest.raises(ArtifactIntegrityError, match="trusted SHA-256"):
        evaluate.main()


def test_offline_evaluation_accepts_bundled_model(tmp_path, monkeypatch):
    from evaluation import evaluate

    output = tmp_path / "results.json"
    monkeypatch.delenv("TRUSTED_MODEL_SHA256", raising=False)
    monkeypatch.setattr(evaluate, "OUT_PATH", str(output))
    evaluate.main()
    result = json.loads(output.read_text(encoding="utf-8"))
    assert result["model_version"]
    assert 0 <= result["pr_auc"] <= 1
