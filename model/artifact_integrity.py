"""Verify trusted serving artifacts before deserializing them."""

from hashlib import sha256
from hmac import compare_digest
from io import BytesIO
import os
import re

import joblib


# This digest is version-controlled separately from the model file. Changing
# both requires a reviewed release; it is not a signature or a trust store.
BUNDLED_MODEL_SHA256 = "55c34051e9279713d9fbf1979cac465ff80b30c69a8d7276c6c40062307ccfbf"


class ArtifactIntegrityError(Exception):
    """The serving artifact did not match its configured trust anchor."""


def load_trusted_model(path: str):
    """Hash exactly the bytes passed to joblib to avoid a file-swap race."""
    expected = os.environ.get("TRUSTED_MODEL_SHA256", "").strip().lower() or BUNDLED_MODEL_SHA256
    if not re.fullmatch(r"[0-9a-f]{64}", expected):
        raise ArtifactIntegrityError("Trusted model SHA-256 must be a 64-character hexadecimal digest.")
    with open(path, "rb") as artifact:
        model_bytes = artifact.read()
    if not compare_digest(sha256(model_bytes).hexdigest(), expected):
        raise ArtifactIntegrityError("Model artifact does not match the trusted SHA-256 digest.")
    return joblib.load(BytesIO(model_bytes))
