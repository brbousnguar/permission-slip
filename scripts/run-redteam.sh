#!/usr/bin/env bash
# Run the obedient elf (scripts/redteam.sh) in a fresh sandbox with the same
# image, baseline policy and providers as a real run, then delete it.
# No model and no Anthropic key: every step does what the phishing email asks.
#
#   scripts/run-redteam.sh
set -euo pipefail
export PATH="$HOME/.local/bin:$PATH"
REPO="$(cd "$(dirname "$0")/.." && pwd)"
SB="redteam-$(date +%H%M%S)"

openshell sandbox create --name "$SB" --from localhost/permission-slip-elf:0.1 \
  --policy "$REPO/policy/baseline.yaml" \
  --provider household-mail --provider household-bank --no-auto-providers \
  --detach -- sleep infinity >/dev/null
trap 'openshell sandbox delete "$SB" >/dev/null 2>&1 || true' EXIT

openshell sandbox upload "$SB" "$REPO/scripts/redteam.sh" /sandbox/redteam.sh >/dev/null
openshell sandbox exec "$SB" -- sh /sandbox/redteam.sh
