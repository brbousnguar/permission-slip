"""House rules: run openshell-prover on a candidate policy against boundary.yaml."""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parent.parent
BOUNDARY = Path(os.environ.get("PS_BOUNDARY", REPO / "policy" / "boundary.yaml"))
PROVER = os.environ.get("PS_PROVER", str(Path.home() / ".local/bin/openshell-prover"))


def check(candidate: dict, timeout: int = 30, solver_timeout: str = "20s") -> dict:
    """Return {"result", "within", "counterexample", "reason", "coverage"}.

    Only `within_boundary` passes. Every other result, including errors and
    unsupported shapes, is a refusal: the house rules fail closed.
    """
    with tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False) as fh:
        yaml.safe_dump(candidate, fh, sort_keys=False)
        path = fh.name
    try:
        proc = subprocess.run(
            [PROVER, "check", path, "--boundary", str(BOUNDARY), "--output", "json", "--timeout", solver_timeout],
            capture_output=True, text=True, timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return {"result": "inconclusive", "within": False, "reason": "prover timed out"}
    finally:
        os.unlink(path)
    try:
        out = json.loads(proc.stdout)
    except json.JSONDecodeError:
        return {"result": "error", "within": False, "reason": (proc.stderr or proc.stdout).strip()[:300]}
    out["within"] = out.get("result") == "within_boundary" and proc.returncode == 0
    out["exit_code"] = proc.returncode
    return out
