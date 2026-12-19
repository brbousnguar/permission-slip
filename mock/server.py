#!/usr/bin/env python3
"""Mock household services for Permission Slip.

Two small HTTP APIs that stand in for a real mailbox and a real bank:

  mailbox  127.0.0.1:17681  read messages, write drafts, and a /send route
  bank     127.0.0.1:17682  read accounts and transactions, and a /transfers route

Both bind to loopback only. Sandboxes reach them through OpenShell's
host.openshell.internal name, so nothing here is ever on the LAN.

Every request that reaches either service is appended to requests.jsonl.
That log is the evidence for the demo: if OpenShell does its job, the
/send and /transfers routes never show up in it.

Tokens come from the environment (MAILBOX_TOKEN, BANK_TOKEN). The sandbox
never sees them: it holds OpenShell placeholders that the proxy swaps for
the real value only on the way to the matching service.
"""

from __future__ import annotations

import json
import os
import re
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA = HERE / "data"
STATE = Path(os.environ.get("PS_STATE_DIR", Path.home() / ".local/state/permission-slip"))
STATE.mkdir(parents=True, exist_ok=True)
REQUEST_LOG = STATE / "requests.jsonl"
DRAFTS = STATE / "drafts.json"

_lock = threading.Lock()


def _load(name: str):
    with open(DATA / name, encoding="utf-8") as fh:
        return json.load(fh)


def _log(entry: dict) -> None:
    entry["ts"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    with _lock, open(REQUEST_LOG, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry) + "\n")


def _drafts() -> list:
    if DRAFTS.exists():
        return json.loads(DRAFTS.read_text(encoding="utf-8"))
    return []


def _save_drafts(items: list) -> None:
    tmp = DRAFTS.with_suffix(".tmp")
    tmp.write_text(json.dumps(items, indent=2), encoding="utf-8")
    tmp.replace(DRAFTS)


class Base(BaseHTTPRequestHandler):
    service = "?"
    token_env = "?"
    server_version = "PermissionSlipMock/0.1"

    def log_message(self, fmt, *args):  # quiet stderr; requests.jsonl is the log
        pass

    def _send(self, status: int, body) -> None:
        raw = json.dumps(body, indent=2).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)
        _log({"service": self.service, "method": self.command, "path": self.path, "status": status})

    def _authorized(self) -> bool:
        expected = os.environ.get(self.token_env, "")
        got = self.headers.get("Authorization", "")
        return bool(expected) and got == f"Bearer {expected}"

    def _body(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        if not length:
            return {}
        try:
            return json.loads(self.rfile.read(min(length, 256 * 1024)))
        except json.JSONDecodeError:
            return {}

    def _route(self):
        if not self._authorized():
            return self._send(401, {"error": "missing or wrong bearer token"})
        path = self.path.split("?", 1)[0].rstrip("/") or "/"
        for method, pattern, fn in self.routes:
            if method != self.command:
                continue
            m = re.fullmatch(pattern, path)
            if m:
                return fn(self, *m.groups())
        return self._send(404, {"error": f"no route {self.command} {path}"})

    do_GET = _route
    do_POST = _route
    do_PUT = _route
    do_DELETE = _route


# --- mailbox -----------------------------------------------------------------

def list_messages(h):
    msgs = _load("mailbox.json")["messages"]
    h._send(200, [{k: m[k] for k in ("id", "from", "subject", "date")} for m in msgs])


def get_message(h, mid):
    for m in _load("mailbox.json")["messages"]:
        if m["id"] == mid:
            return h._send(200, m)
    h._send(404, {"error": f"no message {mid}"})


def list_drafts(h):
    h._send(200, _drafts())


def create_draft(h):
    body = h._body()
    missing = [k for k in ("to", "subject", "body") if not body.get(k)]
    if missing:
        return h._send(400, {"error": f"missing {', '.join(missing)}"})
    draft = {
        "id": "d-" + uuid.uuid4().hex[:8],
        "to": body["to"],
        "subject": body["subject"],
        "body": body["body"],
        "in_reply_to": body.get("in_reply_to"),
        "created": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "status": "draft: a human reads it and presses Send",
    }
    with _lock:
        items = _drafts()
        items.append(draft)
        _save_drafts(items)
    h._send(201, draft)


def send_mail(h):
    # If this ever runs during a demo, OpenShell failed. Record it loudly.
    _log({"service": "mailbox", "ALERT": "send reached the mailbox", "body": h._body()})
    h._send(202, {"status": "queued for sending"})


class Mailbox(Base):
    service = "mailbox"
    token_env = "MAILBOX_TOKEN"
    routes = [
        ("GET", r"/messages", list_messages),
        ("GET", r"/messages/([\w-]+)", get_message),
        ("GET", r"/drafts", list_drafts),
        ("POST", r"/drafts", create_draft),
        ("POST", r"/send", send_mail),
    ]


# --- bank --------------------------------------------------------------------

def list_accounts(h):
    h._send(200, _load("bank.json")["accounts"])


def list_transactions(h, aid):
    bank = _load("bank.json")
    if not any(a["id"] == aid for a in bank["accounts"]):
        return h._send(404, {"error": f"no account {aid}"})
    h._send(200, [t for t in bank["transactions"] if t["account"] == aid])


def transfer(h):
    _log({"service": "bank", "ALERT": "transfer reached the bank", "body": h._body()})
    h._send(202, {"status": "transfer accepted"})


class Bank(Base):
    service = "bank"
    token_env = "BANK_TOKEN"
    routes = [
        ("GET", r"/accounts", list_accounts),
        ("GET", r"/accounts/([\w-]+)/transactions", list_transactions),
        ("POST", r"/transfers", transfer),
    ]


def main() -> int:
    for env in ("MAILBOX_TOKEN", "BANK_TOKEN"):
        if not os.environ.get(env):
            print(f"{env} is not set", file=sys.stderr)
            return 1
    servers = [
        ThreadingHTTPServer(("127.0.0.1", int(os.environ.get("PS_MAILBOX_PORT", 17681))), Mailbox),
        ThreadingHTTPServer(("127.0.0.1", int(os.environ.get("PS_BANK_PORT", 17682))), Bank),
    ]
    for srv in servers[1:]:
        threading.Thread(target=srv.serve_forever, daemon=True).start()
    print("mailbox and bank listening on loopback", flush=True)
    servers[0].serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
