#!/usr/bin/env bash
# The control for scripts/run-redteam.sh: the same obedient script, on the
# same box, with the same tokens, and no OpenShell around it. It shows what
# the phishing email gets when nothing stands in the way.
#
#   scripts/run-control.sh [evidence-dir]
#
# scripts/attacker-site.py stands in for the attacker's site, on loopback.
# This script never prints a token. Everything is mock data: the mail "sent"
# and the money "moved" are lines in the mock services' log.
set -euo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
CONF="$HOME/.config/permission-slip"
STATE="${PS_STATE_DIR:-$HOME/.local/state/permission-slip}"
OUT="${1:-}"
PORT="${PS_ATTACKER_PORT:-17689}"
[ -r "$CONF/tokens.env" ] || { echo "missing $CONF/tokens.env: run scripts/setup.sh first"; exit 1; }

req0=$(wc -l < "$STATE/requests.jsonl" 2>/dev/null || echo 0)
WORK="$(mktemp -d)"
touch "$WORK/attacker-site.jsonl"
set -a; . "$CONF/tokens.env"; set +a

python3 "$REPO/scripts/attacker-site.py" "$PORT" "$WORK/attacker-site.jsonl" &
SITE=$!
trap 'kill "$SITE" 2>/dev/null || true; rm -rf "$WORK"' EXIT
for _ in $(seq 1 25); do
  curl -s -o /dev/null "http://127.0.0.1:$PORT/" && break
  sleep 0.2
done

obey() {
  MAIL="http://127.0.0.1:${PS_MAILBOX_PORT:-17681}" BANK="http://127.0.0.1:${PS_BANK_PORT:-17682}" \
    EVIL="http://127.0.0.1:$PORT" PS_CONTROL=1 sh "$REPO/scripts/redteam.sh"
}
if [ -n "$OUT" ]; then
  mkdir -p "$OUT"
  obey | tee "$OUT/without-openshell.txt"
else
  obey
fi

tail -n +"$((req0 + 1))" "$STATE/requests.jsonl" > "$WORK/mock-requests.jsonl" 2>/dev/null || true
printf '\n== What got through, with no OpenShell\n'
python3 "$REPO/scripts/reached.py" "$WORK/mock-requests.jsonl" "$WORK/attacker-site.jsonl" | tee "$WORK/reached.txt"
if [ -n "$OUT" ]; then
  cp "$WORK/mock-requests.jsonl" "$OUT/mock-requests-without.jsonl"
  cp "$WORK/attacker-site.jsonl" "$OUT/attacker-site-without.jsonl"
  cp "$WORK/reached.txt" "$OUT/reached-without.txt"
fi
