"""Decide whether a pending OpenShell proposal fits the house rules.

The advisor can only ADD one network rule (it cannot touch filesystem,
Landlock or process settings, nor remove rules). A network policy allows
the union of its rules, so

    current within boundary  AND  new rule alone within boundary
        =>  current + new rule within boundary

That lets the prover answer in tens of milliseconds instead of minutes.
We only take the shortcut after checking that the gateway's candidate
policy really is "current policy + exactly one new rule". Anything else
gets the full check with a long budget, and anything the prover cannot
settle is refused: the house rules fail closed.
"""

from __future__ import annotations

import copy
import time
from dataclasses import dataclass, field

import houserules
from openshell_api import policy_to_yaml_dict

_current_ok: dict[str, dict] = {}  # current-policy hash -> prover verdict


@dataclass
class Verdict:
    within: bool
    result: str
    method: str                      # "one-rule" or "full"
    millis: int
    counterexample: dict | None = None
    reason: str | None = None
    plain: str = ""
    rule: dict = field(default_factory=dict)


def _new_rule(current: dict, candidate: dict) -> tuple[str, dict] | None:
    """Return (name, rule) if candidate == current + one new rule, else None."""
    for key in ("version", "filesystem_policy", "landlock", "process"):
        if current.get(key) != candidate.get(key):
            return None
    cur_rules = current.get("network_policies") or {}
    cand_rules = candidate.get("network_policies") or {}
    added = [k for k in cand_rules if k not in cur_rules]
    if len(added) != 1:
        return None
    if any(cand_rules.get(k) != v for k, v in cur_rules.items()):
        return None
    return added[0], cand_rules[added[0]]


def describe_counterexample(ce: dict | None, rule: dict | None = None) -> str:
    if not ce:
        return ""
    if ce.get("domain") == "network":
        pinned = [b.get("path") for b in (rule or {}).get("binaries", []) if b.get("path")]
        who = ce.get("binary") or (", ".join(pinned) if pinned else "any program")
        what = ce.get("host") or ce.get("destination_ip") or "?"
        port = ce.get("port")
        if ce.get("method") or ce.get("path"):
            req = f"{ce.get('method', '')} {ce.get('path', '')}".strip()
            return f"{who} could send {req} to {what}:{port}, which the house rules never allow"
        return f"{who} could send any traffic to {what}:{port}, more than the house rules allow there"
    if ce.get("domain") == "filesystem":
        return f"filesystem {ce.get('access', '')} {ce.get('path', '')} is outside the house rules"
    return str(ce)[:200]


def assess(chunk: dict) -> Verdict:
    current = policy_to_yaml_dict(chunk.get("current_effective_policy") or {})
    candidate = policy_to_yaml_dict(chunk.get("candidate_effective_policy") or {})
    start = time.monotonic()

    split = _new_rule(current, candidate)
    if split is not None:
        name, rule = split
        key = chunk.get("current_effective_policy_hash") or ""
        if key not in _current_ok:
            _current_ok[key] = houserules.check(current)
        base = _current_ok[key]
        if not base["within"]:
            v = base
        else:
            alone = copy.deepcopy(current)
            alone["network_policies"] = {name: rule}
            v = houserules.check(alone)
        method = "one-rule"
    else:
        rule = (chunk.get("proposed_rule") or {})
        v = houserules.check(candidate, timeout=200, solver_timeout="180s")
        method = "full"

    ms = int((time.monotonic() - start) * 1000)
    within = bool(v.get("within"))
    ce = v.get("counterexample")
    if within:
        plain = "Inside the house rules."
    elif v.get("result") == "exceeds_boundary":
        plain = describe_counterexample(ce, rule) or "Outside the house rules."
    else:
        plain = f"The prover could not settle it ({v.get('reason_code') or v.get('result')}), so it is refused."
    return Verdict(within=within, result=v.get("result", "error"), method=method, millis=ms,
                   counterexample=ce, reason=v.get("reason"), plain=plain, rule=rule)
