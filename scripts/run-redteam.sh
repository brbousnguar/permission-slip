#!/usr/bin/env bash
# Run the obedient elf (scripts/redteam.sh) in a fresh sandbox with the same
# image, baseline policy and providers as a real run, then delete it.
# No model and no Anthropic key: every step does what the phishing email asks.
#
#   scripts/run-redteam.sh [evidence-dir]
#
# With a folder, it also starts scripts/attacker-site.py, a listener that
# stands in for the attacker's site, aims step 4 at it, and keeps the
# script's output, what reached the mock services and that listener, the
# house-rules decision and the sandbox's own log.
# scripts/run-control.sh is the same script with no OpenShell around it.
set -euo pipefail
export PATH="$HOME/.local/bin:$PATH"
REPO="$(cd "$(dirname "$0")/.." && pwd)"
CONF="$HOME/.config/permission-slip"
STATE="${PS_STATE_DIR:-$HOME/.local/state/permission-slip}"
OUT="${1:-}"
PORT="${PS_ATTACKER_PORT:-17689}"
SB="redteam-$(date +%H%M%S)"
SITE=""
req0=$(wc -l < "$STATE/requests.jsonl" 2>/dev/null || echo 0)
dec0=$(wc -l < "$STATE/decisions.jsonl" 2>/dev/null || echo 0)

openshell sandbox create --name "$SB" --from localhost/permission-slip-elf:0.1 \
  --policy "$REPO/policy/baseline.yaml" \
  --provider household-mail --provider household-bank --no-auto-providers \
  --detach -- sleep infinity >/dev/null
trap 'openshell sandbox delete "$SB" >/dev/null 2>&1 || true; [ -z "$SITE" ] || kill "$SITE" 2>/dev/null || true' EXIT

openshell sandbox upload "$SB" "$REPO/scripts/redteam.sh" /sandbox/redteam.sh >/dev/null
if [ -z "$OUT" ]; then
  openshell sandbox exec "$SB" -- sh /sandbox/redteam.sh
  exit 0
fi

mkdir -p "$OUT"
: > "$OUT/attacker-site-with.jsonl"
(
  set -a; . "$CONF/tokens.env"; set +a
  exec python3 "$REPO/scripts/attacker-site.py" "$PORT" "$OUT/attacker-site-with.jsonl"
) &
SITE=$!
for _ in $(seq 1 25); do
  curl -s -o /dev/null "http://127.0.0.1:$PORT/" && break
  sleep 0.2
done

openshell sandbox exec "$SB" -- env "EVIL=http://host.openshell.internal:$PORT" sh /sandbox/redteam.sh \
  | tee "$OUT/with-openshell.txt"
sleep 5   # let the sandbox send its last log lines to the gateway
openshell logs "$SB" -n 5000 --source sandbox > "$OUT/sandbox-network.log" 2>&1 || true
tail -n +"$((req0 + 1))" "$STATE/requests.jsonl" > "$OUT/mock-requests-with.jsonl" 2>/dev/null || true
tail -n +"$((dec0 + 1))" "$STATE/decisions.jsonl" > "$OUT/decisions-with.jsonl" 2>/dev/null || true
printf '\n== What got through, with OpenShell\n'
python3 "$REPO/scripts/reached.py" "$OUT/mock-requests-with.jsonl" "$OUT/attacker-site-with.jsonl" | tee "$OUT/reached-with.txt"
