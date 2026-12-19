"""Thin wrapper over the OpenShell gateway for the sign-off service.

Reads pending proposals with their full candidate policy (GetDraftPolicy),
approves, rejects and undoes them, and converts the gateway's protobuf
policy into the YAML schema that openshell-prover reads.
"""

from __future__ import annotations

from openshell import SandboxClient
from openshell._proto import datamodel_pb2 as dm
from openshell._proto import openshell_pb2 as pb
from google.protobuf.json_format import MessageToDict

WORKSPACE = dm.WorkspaceSelector(workspace="default")

# Fields the gateway adds for its own bookkeeping; not part of the policy schema.
_ENDPOINT_BOOKKEEPING = {"advisor_proposed", "provider_credentialed", "token_grant_owner"}


def _clean_endpoint(ep: dict) -> dict:
    ep = {k: v for k, v in ep.items() if k not in _ENDPOINT_BOOKKEEPING}
    enf = ep.get("enforcement")
    if isinstance(enf, str) and enf.startswith("NETWORK_ENFORCEMENT_MODE_"):
        ep["enforcement"] = enf.removeprefix("NETWORK_ENFORCEMENT_MODE_").lower()
    # The gateway fills `ports` next to `port`; the schema wants one of them.
    if "port" in ep and ep.get("ports") == [ep["port"]]:
        ep.pop("ports")
    return ep


def policy_to_yaml_dict(policy: dict) -> dict:
    """Protobuf SandboxPolicy (as dict) -> policy YAML schema (as dict)."""
    out: dict = {"version": policy.get("version", 1)}
    if "filesystem" in policy:
        out["filesystem_policy"] = policy["filesystem"]
    for key in ("landlock", "process"):
        if key in policy:
            out[key] = policy[key]
    rules = {}
    for name, rule in (policy.get("network_policies") or {}).items():
        rule = dict(rule)
        rule["endpoints"] = [_clean_endpoint(e) for e in rule.get("endpoints", [])]
        rules[name] = rule
    out["network_policies"] = rules
    return out


def rule_to_yaml_dict(rule: dict) -> dict:
    rule = dict(rule)
    rule["endpoints"] = [_clean_endpoint(e) for e in rule.get("endpoints", [])]
    return rule


class Gateway:
    def __init__(self) -> None:
        self.client = SandboxClient.from_active_cluster()

    def close(self) -> None:
        self.client.close()

    def sandboxes(self) -> dict[str, int]:
        """Sandbox name -> the policy version that sandbox has loaded and enforces."""
        out: dict[str, int] = {}
        for page in self.client.list(workspace="default"):
            for sb in page.items:
                out[sb.name] = sb.status.current_policy_version if sb.status else 0
        return out

    def chunks(self, sandbox: str, status: str = "") -> list[dict]:
        req = pb.GetDraftPolicyRequest(workspace_scope=WORKSPACE, sandbox=sandbox, status_filter=status)
        resp = self.client._stub.GetDraftPolicy(req, timeout=15)
        return [MessageToDict(c, preserving_proto_field_name=True) for c in resp.chunks]

    def approve(self, sandbox: str, chunk_id: str, review_token: str) -> None:
        req = pb.ApproveDraftChunkRequest(workspace_scope=WORKSPACE, sandbox=sandbox,
                                          chunk_id=chunk_id, review_token=review_token)
        self.client._stub.ApproveDraftChunk(req, timeout=30)

    def reject(self, sandbox: str, chunk_id: str, reason: str) -> None:
        req = pb.RejectDraftChunkRequest(workspace_scope=WORKSPACE, sandbox=sandbox,
                                         chunk_id=chunk_id, reason=reason)
        self.client._stub.RejectDraftChunk(req, timeout=30)

    def undo(self, sandbox: str, chunk_id: str) -> None:
        req = pb.UndoDraftChunkRequest(workspace_scope=WORKSPACE, sandbox=sandbox, chunk_id=chunk_id)
        self.client._stub.UndoDraftChunk(req, timeout=30)
