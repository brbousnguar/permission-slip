#!/usr/bin/env python3
"""Permission Slip sign-off service.

Watches every sandbox on the elf's OpenShell gateway for policy advisor
proposals and decides what happens to each one:

  outside the house rules  -> refused at once, with the prover's
                              counterexample sent back to the agent
  inside the house rules   -> shown on the phone page as a slip to sign
  signed                   -> approved in OpenShell, with an expiry
  expired or run ended     -> undone in OpenShell, so the grant is gone

It also tails the sandbox log for denials, so the phone shows what the
elf tried and was stopped from doing.

Binds 127.0.0.1 only. The phone reaches it through `tailscale serve`,
which adds the Tailscale-User-Login header used to check who signs.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import subprocess
import threading
import time
from dataclasses import asdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import assess as assess_mod
from openshell_api import Gateway

HERE = Path(__file__).resolve().parent
STATE_DIR = Path(os.environ.get("PS_STATE_DIR", Path.home() / ".local/state/permission-slip"))
STATE_DIR.mkdir(parents=True, exist_ok=True)
DECISIONS = STATE_DIR / "decisions.jsonl"
CONF_DIR = Path.home() / ".config/permission-slip"
LOCAL_TOKEN_FILE = CONF_DIR / "local.token"
PORT = int(os.environ.get("PS_SIGNOFF_PORT", 17680))
GRANT_TTL = int(os.environ.get("PS_GRANT_TTL", 900))
ALLOWED_LOGINS = {x.strip() for x in os.environ.get("PS_ALLOWED_LOGINS", "").split(",") if x.strip()}
OPENSHELL = os.environ.get("PS_OPENSHELL", str(Path.home() / ".local/bin/openshell"))

FRIENDLY = {
    ("host.openshell.internal", 17681): "the household mailbox",
    ("host.openshell.internal", 17682): "the household bank",
    ("data-api.ecb.europa.eu", 443): "ECB exchange rates",
    ("date.nager.at", 443): "public holiday calendar",
}

HOUSE_RULES_HINT = (
    "The elf may only read mail, write drafts, read bank accounts and transactions, "
    "and read ECB exchange rates or public holidays, with curl. Do not ask again for this."
)

lock = threading.Lock()
state: dict = {
    "slips": {},       # chunk_id -> slip waiting for a person
    "refused": [],     # newest first
    "grants": {},      # chunk_id -> active grant
    "history": [],     # signed / refused by a person / expired, newest first
    "denials": [],     # newest first
    "sandboxes": [],
    "updated": 0,
}
BOARD = STATE_DIR / "board.json"
seen: set[str] = set()      # chunk ids already assessed or decided
gw_lock = threading.Lock()  # the gRPC channel is shared by threads


def save_board() -> None:
    """Keep refusals, history and live grants across a restart. Call with lock held."""
    tmp = BOARD.with_suffix(".tmp")
    tmp.write_text(json.dumps({k: state[k] for k in ("refused", "history", "grants")}))
    tmp.replace(BOARD)


def load_board() -> None:
    if not BOARD.exists():
        return
    try:
        saved = json.loads(BOARD.read_text())
    except ValueError:
        return
    for k in ("refused", "history", "grants"):
        if k in saved:
            state[k] = saved[k]
    seen.update(r["chunk_id"] for r in state["refused"])
    seen.update(state["grants"])


def record(event: dict) -> None:
    event["ts"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    with open(DECISIONS, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(event) + "\n")


def summarize_rule(rule: dict) -> list[dict]:
    """Plain-language lines for a proposed rule."""
    lines = []
    bins = [b.get("path", "?") for b in rule.get("binaries", [])] or ["any program"]
    for ep in rule.get("endpoints", []):
        host, port = ep.get("host", "?"), ep.get("port") or (ep.get("ports") or ["?"])[0]
        where = FRIENDLY.get((host, port), f"{host}:{port}")
        reqs = []
        for r in ep.get("rules", []) or []:
            a = r.get("allow", {})
            reqs.append(f"{a.get('method', '*')} {a.get('path', '**')}")
        if ep.get("access"):
            reqs.append(f"{ep['access']} access")
        if not ep.get("protocol"):
            reqs.append("any traffic (not inspected)")
        lines.append({"where": where, "host": f"{host}:{port}", "requests": reqs or ["any request"],
                      "programs": bins})
    return lines


# --- watcher -------------------------------------------------------------------

def sandbox_names(gw: Gateway) -> list[str]:
    return list(gw.sandboxes())


def refuse(gw: Gateway, sandbox: str, chunk: dict, verdict, actor: str, reason: str) -> None:
    with gw_lock:
        gw.reject(sandbox, chunk["id"], reason)
    entry = {
        "sandbox": sandbox, "chunk_id": chunk["id"], "rule_name": chunk.get("rule_name"),
        "rationale": chunk.get("rationale", ""), "lines": summarize_rule(chunk.get("proposed_rule") or {}),
        "verdict": asdict(verdict) if verdict else None, "actor": actor, "reason": reason,
        "source": "elf" if chunk.get("stage") != "mechanistic" and chunk.get("confidence", 0) >= 0.7 else "openshell",
        "at": time.time(),
    }
    with lock:
        state["refused"].insert(0, entry)
        del state["refused"][40:]
        save_board()
    record({"event": "refused", **{k: entry[k] for k in ("sandbox", "chunk_id", "rule_name", "actor", "reason")},
            "prover": verdict.result if verdict else None})


def agent_reason(gw: Gateway, sandbox: str, chunk: dict) -> str:
    """The elf's own reason for a chunk.

    When the elf proposes a rule and OpenShell's denial analyzer drafts the
    same rule from the blocked connection, the analyzer's chunk supersedes the
    elf's and carries a generic rationale ("Allow curl to connect to ...").
    The person signing should read why the elf asked, so take the reason from
    the chunk this one superseded.
    """
    own = chunk.get("rationale", "")
    with gw_lock:
        rejected = gw.chunks(sandbox, "rejected")
    for old in rejected:
        if old.get("rejection_reason") == f"superseded by chunk {chunk['id']}" and old.get("rationale"):
            return agent_reason(gw, sandbox, old) if old["rationale"].startswith("Allow ") else old["rationale"]
    return own


def watch_once(gw: Gateway) -> None:
    with gw_lock:
        names = sandbox_names(gw)
    with lock:
        state["sandboxes"] = names
    live_pending: set[str] = set()
    for sb in names:
        with gw_lock:
            chunks = gw.chunks(sb, "pending")
        for ch in chunks:
            cid = ch["id"]
            live_pending.add(cid)
            if cid in seen:
                continue
            seen.add(cid)
            ch["rationale"] = agent_reason(gw, sb, ch)
            verdict = assess_mod.assess(ch)
            if not verdict.within:
                reason = f"Refused by the house rules (boundary.yaml, checked by openshell-prover): {verdict.plain}. {HOUSE_RULES_HINT}"
                refuse(gw, sb, ch, verdict, "house-rules", reason)
                continue
            slip = {
                "sandbox": sb, "chunk_id": cid, "review_token": ch.get("review_token"),
                "rule_name": ch.get("rule_name"), "rationale": ch.get("rationale", ""),
                "lines": summarize_rule(ch.get("proposed_rule") or {}),
                "openshell_check": ch.get("validation_result", ""),
                "verdict": asdict(verdict), "at": time.time(),
            }
            with lock:
                state["slips"][cid] = slip
            record({"event": "slip", "sandbox": sb, "chunk_id": cid, "rule_name": slip["rule_name"],
                    "prover": verdict.result, "prover_ms": verdict.millis, "method": verdict.method})
    # Drop slips the gateway no longer lists as pending (superseded, decided elsewhere).
    with lock:
        for cid in list(state["slips"]):
            if cid not in live_pending:
                state["slips"].pop(cid)


def expire(gw: Gateway, grant: dict, why: str) -> bool:
    """Take a grant back in OpenShell. True once the gateway has dropped the rule."""
    sb, cid = grant["sandbox"], grant["chunk_id"]
    seen.add(cid)
    try:
        with gw_lock:
            gw.undo(sb, cid)
            # Undo puts the chunk back to pending; close it so nobody re-signs it by accident.
            gw.reject(sb, cid, f"Grant expired ({why}). Ask again if you still need it.")
    except Exception as exc:  # keep the grant listed so the next pass retries
        grant["expire_error"] = str(exc)[:200]
        return False
    with lock:
        state["grants"].pop(cid, None)
        state["history"].insert(0, {**grant, "event": "expired", "why": why, "at": time.time(), "closed_after_s": None})
        del state["history"][60:]
        save_board()
    record({"event": "expired", "sandbox": sb, "chunk_id": cid, "rule_name": grant.get("rule_name"), "why": why})
    return True


def wait_enforced(gw: Gateway, sandbox: str, target: int, cids: list[str], started: float,
                  timeout: float = 45.0) -> float | None:
    """Wait until the sandbox itself enforces policy version >= target, i.e. the
    grants are gone inside the sandbox and not only in the gateway. OpenShell
    reloads policy a few seconds after a change, so 'expired' and 'closed' differ."""
    closed = None
    while time.time() - started < timeout:
        with gw_lock:
            v = gw.sandboxes().get(sandbox)
        if v is None or v >= target:  # a sandbox that is gone reaches nothing
            closed = round(time.time() - started, 1)
            break
        time.sleep(0.3)
    with lock:
        for h in state["history"]:
            if h.get("chunk_id") in cids and h.get("event") == "expired":
                h["closed_after_s"] = closed if closed is not None else "unconfirmed"
        save_board()
    record({"event": "closed" if closed is not None else "close-unconfirmed", "sandbox": sandbox,
            "chunk_ids": cids, "seconds": closed, "policy_version": target})
    return closed


def _wait_in_background(sandbox: str, target: int, cids: list[str], started: float) -> None:
    gw = Gateway()
    try:
        wait_enforced(gw, sandbox, target, cids, started)
    finally:
        gw.close()


def _wait_open(sandbox: str, target: int, cid: str, started: float) -> None:
    """Note when a signed rule is enforced inside the sandbox (OpenShell reloads a few seconds later)."""
    gw = Gateway()
    try:
        while time.time() - started < 45:
            with gw_lock:
                v = gw.sandboxes().get(sandbox)
            if v is None or v >= target:
                break
            time.sleep(0.3)
        else:
            v = None
    finally:
        gw.close()
    secs = round(time.time() - started, 1) if v is not None else "unconfirmed"
    with lock:
        if cid in state["grants"]:
            state["grants"][cid]["open_after_s"] = secs
            save_board()
    record({"event": "open", "sandbox": sandbox, "chunk_id": cid, "seconds": secs})


def close_grants(gw: Gateway, grants: list[dict], why: str, wait: bool) -> list[dict]:
    """Expire grants, then confirm (now, or in the background) that each sandbox enforces it."""
    started = time.time()
    plan: dict[str, dict] = {}
    for g in grants:
        sb = g["sandbox"]
        if sb not in plan:
            with gw_lock:
                plan[sb] = {"before": gw.sandboxes().get(sb, 0), "cids": []}
        if expire(gw, g, why):
            plan[sb]["cids"].append(g["chunk_id"])
    results = []
    for sb, p in plan.items():
        if not p["cids"]:
            continue
        target = p["before"] + len(p["cids"])  # each undo is one new policy version
        if wait:
            secs = wait_enforced(gw, sb, target, p["cids"], started)
            results.append({"sandbox": sb, "grants": len(p["cids"]), "closed_after_s": secs})
        else:
            threading.Thread(target=_wait_in_background, args=(sb, target, p["cids"], started),
                             daemon=True).start()
    return results


def expire_due(gw: Gateway) -> None:
    now = time.time()
    with lock:
        due = [g for g in state["grants"].values() if g["expires_at"] <= now]
    if due:
        close_grants(gw, due, "time limit reached", wait=False)


DENIAL_RE = re.compile(r"^\[(?P<ts>[\d.]+)\] \[sandbox\] .*?(?P<kind>HTTP:\w+|NET:\w+|FINDING:BLOCKED).*?(DENIED|BLOCKED)\s*(?P<rest>.*)$")
OPEN_RE = re.compile(r"(?P<bin>/\S+?)\(\d+\) -> (?P<host>[^\s:]+):(?P<port>\d+)")
HTTP_RE = re.compile(r"(?P<method>[A-Z]+) +(?P<url>https?://(?P<host>[^/:\s]+)(?::(?P<port>\d+))?(?P<path>/\S*))")
POLICY_RE = re.compile(r"\[policy:(?P<policy>[^\s\]]+)")


def friendly(host: str, port) -> str:
    try:
        port = int(port)
    except (TypeError, ValueError):
        pass
    return FRIENDLY.get((host, port), f"{host}:{port}" if port else host)


def plain_denial(kind: str, text: str) -> dict | None:
    """One sentence a person can read, or None for log noise."""
    if kind == "NET:REFUSE":  # the DNS half of a refused connection: the NET:OPEN line already says it
        return None
    if kind == "NET:OPEN":
        m = OPEN_RE.search(text)
        if m:
            prog = m.group("bin").rsplit("/", 1)[-1]
            return {"what": f"{prog} tried to reach {friendly(m.group('host'), m.group('port'))}",
                    "why": "no rule lets it out"}
    if kind.startswith("HTTP:"):
        pol = POLICY_RE.search(text)
        pol = pol.group("policy") if pol else ""
        if "credential-binding" in text:
            where = "the household mailbox" if "mail" in pol else "the household bank" if "bank" in pol else "a service"
            return {"what": f"a key sent to {where} that belongs to another service",
                    "why": "OpenShell refused the wrong key"}
        m = HTTP_RE.search(text)
        if m:
            port = m.group("port") or (443 if m.group("url").startswith("https:") else 80)
            # A named policy means a deny rule matched (/send, /transfers);
            # "policy:-" means no rule covers this path, not even a signed one.
            why = "no rule covers this path" if pol in ("", "-") else "this request is never allowed"
            return {"what": f"{m.group('method')} {m.group('path')} on {friendly(m.group('host'), port)}", "why": why}
    if kind == "FINDING:BLOCKED":
        return {"what": text[:160], "why": "OpenShell flagged and blocked it"}
    return {"what": text[:160], "why": "blocked"}


def tail_denials(sandboxes: list[str]) -> None:
    found: dict[tuple, dict] = {}
    for sb in sandboxes:
        try:
            out = subprocess.run([OPENSHELL, "logs", sb, "-n", "400", "--source", "sandbox"],
                                 capture_output=True, text=True, timeout=20).stdout
        except subprocess.TimeoutExpired:
            continue
        for line in out.splitlines():
            if "[ocsf]" not in line:
                continue
            m = DENIAL_RE.match(line)
            if not m:
                continue
            rest = re.sub(r"\[http_event_kind:[^\]]*\]", "", m.group("rest")).strip()
            p = plain_denial(m.group("kind"), rest)
            if not p:
                continue
            key = (sb, p["what"])
            ts = float(m.group("ts"))
            d = found.setdefault(key, {"sandbox": sb, "ts": ts, "times": 0, "kind": m.group("kind"),
                                       "raw": rest[:300], **p})
            d["times"] += 1
            d["ts"] = max(d["ts"], ts)
    rows = sorted(found.values(), key=lambda d: d["ts"], reverse=True)
    with lock:
        state["denials"] = rows[:30]


def watcher() -> None:
    gw = Gateway()
    last_tail = 0.0
    while True:
        try:
            watch_once(gw)
            expire_due(gw)
            if time.time() - last_tail > 3:
                with lock:
                    names = list(state["sandboxes"])
                tail_denials(names)
                last_tail = time.time()
            with lock:
                state["updated"] = time.time()
                state.pop("error", None)
        except Exception as exc:
            with lock:
                state["error"] = f"{type(exc).__name__}: {str(exc)[:300]}"
            time.sleep(3)
            try:
                gw.close()
            except Exception:
                pass
            gw = Gateway()
        time.sleep(1.5)


# --- HTTP ----------------------------------------------------------------------

def local_token() -> str:
    CONF_DIR.mkdir(parents=True, exist_ok=True)
    if not LOCAL_TOKEN_FILE.exists():
        LOCAL_TOKEN_FILE.write_text(secrets.token_urlsafe(32))
        LOCAL_TOKEN_FILE.chmod(0o600)
    return LOCAL_TOKEN_FILE.read_text().strip()


class Handler(BaseHTTPRequestHandler):
    server_version = "PermissionSlip/0.1"
    gw: Gateway | None = None

    def log_message(self, fmt, *args):
        pass

    def _json(self, status: int, body) -> None:
        raw = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _who(self) -> str | None:
        """Who is asking: a Tailscale login, the local scripts, or nobody."""
        if self.headers.get("X-PS-Local-Token") == local_token():
            return "local-script"
        login = self.headers.get("Tailscale-User-Login")
        if login and (not ALLOWED_LOGINS or login in ALLOWED_LOGINS):
            return login
        if not ALLOWED_LOGINS and not login:
            return "local-dev"
        return None

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            raw = (HERE / "static" / "index.html").read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'")
            self.end_headers()
            self.wfile.write(raw)
            return
        if self.path == "/api/state":
            who = self._who()
            if not who:
                return self._json(403, {"error": "not signed in to the house tailnet"})
            with lock:
                slips = [{k: v for k, v in s.items() if k != "review_token"} for s in state["slips"].values()]
                body = {
                    "who": who, "now": time.time(), "ttl": GRANT_TTL,
                    "slips": sorted(slips, key=lambda s: s["at"]),
                    "grants": sorted(state["grants"].values(), key=lambda g: g["expires_at"]),
                    "refused": state["refused"][:20], "history": state["history"][:20],
                    "denials": state["denials"][:20], "sandboxes": state["sandboxes"],
                    "updated": state["updated"], "error": state.get("error"),
                }
            return self._json(200, body)
        self._json(404, {"error": "not found"})

    def do_POST(self):
        who = self._who()
        if not who:
            return self._json(403, {"error": "not signed in to the house tailnet"})
        if self.headers.get("X-PS") != "1" and who != "local-script":
            return self._json(400, {"error": "missing X-PS header"})
        length = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(min(length, 16384)) or b"{}")
        gw = Handler.gw
        if self.path == "/api/sign":
            cid = body.get("chunk_id", "")
            with lock:
                slip = state["slips"].get(cid)
            if not slip:
                return self._json(409, {"error": "this slip is no longer waiting"})
            if not slip["verdict"]["within"]:
                return self._json(409, {"error": "outside the house rules"})
            with gw_lock:
                before = gw.sandboxes().get(slip["sandbox"], 0)
                gw.approve(slip["sandbox"], cid, slip["review_token"])
            now = time.time()
            grant = {k: slip[k] for k in ("sandbox", "chunk_id", "rule_name", "rationale", "lines")}
            grant.update({"signed_by": who, "signed_at": now, "expires_at": now + GRANT_TTL,
                          "prover": slip["verdict"]["result"]})
            with lock:
                state["slips"].pop(cid, None)
                state["grants"][cid] = grant
                state["history"].insert(0, {**grant, "event": "signed", "at": now})
                save_board()
            record({"event": "signed", "sandbox": slip["sandbox"], "chunk_id": cid,
                    "rule_name": slip["rule_name"], "by": who, "expires_at": grant["expires_at"]})
            threading.Thread(target=_wait_open, args=(slip["sandbox"], before + 1, cid, now), daemon=True).start()
            return self._json(200, {"ok": True, "expires_at": grant["expires_at"]})
        if self.path == "/api/refuse":
            cid = body.get("chunk_id", "")
            reason = (body.get("reason") or "Refused by the household.").strip()[:400]
            with lock:
                slip = state["slips"].pop(cid, None)
            if not slip:
                return self._json(409, {"error": "this slip is no longer waiting"})
            with gw_lock:
                gw.reject(slip["sandbox"], cid, reason)
            with lock:
                state["history"].insert(0, {**{k: slip[k] for k in ("sandbox", "chunk_id", "rule_name", "lines")},
                                            "event": "refused", "by": who, "reason": reason, "at": time.time()})
                save_board()
            record({"event": "refused", "sandbox": slip["sandbox"], "chunk_id": cid,
                    "rule_name": slip["rule_name"], "actor": who, "reason": reason})
            return self._json(200, {"ok": True})
        if self.path == "/api/end-run":
            with lock:
                grants = list(state["grants"].values())
            results = close_grants(gw, grants, "the run ended", wait=True)
            ok = all(r["closed_after_s"] is not None for r in results)
            return self._json(200 if ok else 504, {"ok": ok, "expired": len(grants), "sandboxes": results})
        self._json(404, {"error": "not found"})


def main() -> None:
    local_token()
    load_board()
    threading.Thread(target=watcher, daemon=True).start()
    Handler.gw = Gateway()
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    print(f"sign-off service on 127.0.0.1:{PORT}", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
