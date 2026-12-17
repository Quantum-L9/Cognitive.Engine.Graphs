"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [tools]
tags: [kge, qualification, evaluation, receipt]
owner: engine-team
status: active
--- /L9_META ---

KGE qualification receipt: an evidence-bound result envelope.

Every receipt records the environment, the repository revision, PYTHONHASHSEED
(training order depends on it, KGE-004) and a digest over its own body. A
receipt is a measurement, not a claim: ``claim_scope`` says what it may support.
"""

from __future__ import annotations

import os
import platform
import subprocess
import sys
from pathlib import Path
from typing import Any

from tools.kge_qualification.splits import canonical_digest

SCHEMA = "l9.kge-qualification-receipt.v1"
REPO_ROOT = Path(__file__).resolve().parents[2]


def environment_identity() -> dict[str, str]:
    import numpy as np

    ident = {
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "numpy": np.__version__,
        "pythonhashseed": os.environ.get("PYTHONHASHSEED", "unset"),
    }
    try:
        import scipy

        ident["scipy"] = scipy.__version__
    except ModuleNotFoundError:
        ident["scipy"] = "absent"
    return ident


def repository_revision() -> str:
    """HEAD of this checkout, or 'unknown' (never guessed)."""
    try:
        out = subprocess.run(
            ["git", "-C", str(REPO_ROOT), "rev-parse", "HEAD"], capture_output=True, text=True, check=True, timeout=10
        )
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    return out.stdout.strip() or "unknown"


def receipt(*, experiment: str, claim_scope: str, **fields: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "schema": SCHEMA,
        "experiment": experiment,
        "claim_scope": claim_scope,
        "revision": repository_revision(),
        "environment": environment_identity(),
        **fields,
    }
    body["receipt_digest"] = canonical_digest(body)
    return body
