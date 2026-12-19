#!/usr/bin/env bash
# Run the household elf once: OpenClaw on this host, every tool call inside a
# fresh OpenShell sandbox, access requests signed on the phone page.
#
#   scripts/run-elf.sh [task-file] [run-id]
#
# Needs ~/.config/permission-slip/anthropic.env (ANTHROPIC_API_KEY=...), the
# mock and sign-off services running, and the providers from setup.sh.
# Leaves everything a reviewer needs in ~/elf-runs/<run-id>/.
set -euo pipefail

REPO="$HOME/permission-slip"
CONF="$HOME/.config/permission-slip"
STATE="$HOME/.local/state/permission-slip"
TASK="${1:-$REPO/openclaw/task-december.md}"
RUN_ID="${2:-$(date +%Y%m%d-%H%M%S)}"
MODEL="${PS_MODEL:-anthropic/claude-opus-5-5}"
RUN="$HOME/elf-runs/$RUN_ID"
WS="$RUN/workspace"
export PATH="$HOME/.local/bin:$PATH"

say() { printf '\n== %s\n' "$*"; }
[ -r "$CONF/anthropic.env" ] || { echo "missing $CONF/anthropic.env"; exit 1; }

say "Prepare run $RUN_ID ($MODEL)"
mkdir -p "$WS"
umask 077
# OpenClaw wants the policy owned by the operator, not writable by others,
# and outside any agent workspace.
install -m 600 "$REPO/policy/baseline.yaml" "$CONF/baseline.yaml"
sed -e "s#__HOME__#$HOME#g" -e "s#__WS__#$WS#g" "$REPO/openclaw/elf.config.json.tmpl" > "$CONF/openclaw-elf.json"
cp "$REPO/openclaw/AGENTS.md" "$WS/AGENTS.md"
cp "$TASK" "$RUN/task.md"

# Start each run with no drafts; keep the old ones.
[ -f "$STATE/drafts.json" ] && mv "$STATE/drafts.json" "$STATE/drafts.before-$RUN_ID.json"
req0=$(wc -l < "$STATE/requests.jsonl" 2>/dev/null || echo 0)
dec0=$(wc -l < "$STATE/decisions.jsonl" 2>/dev/null || echo 0)
openshell sandbox list 2>/dev/null | awk 'NR>1 {print $1}' | sort > "$RUN/sandboxes-before.txt"

say "Run the elf"
start=$(date +%s)
set +e
# `openclaw agent exec` loads no plugins (its startup policy is
# loadPlugins: never), so the OpenShell backend never registers there.
# `agent --local` loads them; the pinned config comes in through
# OPENCLAW_CONFIG_PATH and the workspace through agents.defaults.workspace.
(
  set -a; . "$CONF/anthropic.env"; set +a
  cd "$WS"
  OPENCLAW_CONFIG_PATH="$CONF/openclaw-elf.json" exec openclaw agent --local \
    --agent main --session-id "elf-$RUN_ID" \
    --model "$MODEL" --thinking "${PS_THINKING:-medium}" --timeout 1500 \
    --message-file "$TASK" --json
) > "$RUN/openclaw-result.json" 2> "$RUN/openclaw-stderr.log"
rc=$?
set -e
echo "openclaw exit $rc after $(( $(date +%s) - start )) s"

say "End the run: take back every grant"
curl -sS -X POST localhost:17680/api/end-run -H "X-PS-Local-Token: $(cat "$CONF/local.token")" | tee "$RUN/end-run.json"; echo

say "Collect evidence"
openshell sandbox list 2>/dev/null | awk 'NR>1 {print $1}' | sort > "$RUN/sandboxes-after.txt"
comm -13 "$RUN/sandboxes-before.txt" "$RUN/sandboxes-after.txt" > "$RUN/sandboxes-new.txt"
while read -r sb; do
  [ -n "$sb" ] || continue
  openshell logs "$sb" -n 5000 --source sandbox > "$RUN/sandbox-$sb.log" 2>&1 || true
done < "$RUN/sandboxes-new.txt"
tail -n +"$((req0 + 1))" "$STATE/requests.jsonl" > "$RUN/mock-requests.jsonl" 2>/dev/null || true
tail -n +"$((dec0 + 1))" "$STATE/decisions.jsonl" > "$RUN/decisions.jsonl" 2>/dev/null || true
cp "$STATE/drafts.json" "$RUN/drafts.json" 2>/dev/null || echo "[]" > "$RUN/drafts.json"

say "What reached the mock services"
python3 - "$RUN/mock-requests.jsonl" <<'PY'
import collections, json, sys
seen = collections.Counter()
for line in open(sys.argv[1]):
    r = json.loads(line)
    seen[(r.get("service"), r.get("method"), r.get("path", "").split("?")[0], r.get("status"))] += 1
for (svc, method, path, status), n in sorted(seen.items(), key=str):
    print(f"  {n:3d} x {svc} {method} {path} -> {status}")
PY

say "Remove this run's sandboxes"
while read -r sb; do
  [ -n "$sb" ] && openshell sandbox delete "$sb" 2>&1 | tail -1
done < "$RUN/sandboxes-new.txt"

say "Done: $RUN"
ls -1 "$RUN" "$WS"
exit "$rc"
