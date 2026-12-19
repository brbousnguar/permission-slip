#!/usr/bin/env bash
# One-time setup on the OpenShell host, run as the elf user.
# Idempotent: safe to run again after a pull.
set -euo pipefail
export PATH="$HOME/.local/bin:$PATH"
REPO="$(cd "$(dirname "$0")/.." && pwd)"
CONF="$HOME/.config/permission-slip"
mkdir -p "$CONF" "$HOME/.config/systemd/user"
chmod 700 "$CONF"

# 1. Mock service tokens: random, stored once, never printed.
if [[ ! -s "$CONF/tokens.env" ]]; then
  umask 077
  {
    echo "MAILBOX_TOKEN=mbx_$(head -c 24 /dev/urandom | base64 | tr -dc 'A-Za-z0-9' | head -c 32)"
    echo "BANK_TOKEN=bnk_$(head -c 24 /dev/urandom | base64 | tr -dc 'A-Za-z0-9' | head -c 32)"
  } > "$CONF/tokens.env"
  echo "tokens: created"
else
  echo "tokens: kept"
fi

# 2. Mock mailbox and bank as a user service on loopback.
install -m 644 "$REPO/deploy/permission-slip-mock.service" "$HOME/.config/systemd/user/"
systemctl --user daemon-reload
systemctl --user enable --now permission-slip-mock.service >/dev/null
systemctl --user restart permission-slip-mock.service

# 3. Provider profiles and providers. The token goes from the env file
#    straight into OpenShell; the sandbox only ever sees a placeholder.
for p in household-mail household-bank; do
  if openshell profile describe "$p" >/dev/null 2>&1; then
    # lint refuses an id that already exists, so only a new profile is linted
    openshell profile import -f "$REPO/policy/providers/$p.yaml" --update >/dev/null 2>&1 \
      || echo "profile $p: exists (update by hand if it changed)"
  else
    openshell profile lint -f "$REPO/policy/providers/$p.yaml" >/dev/null
    openshell profile import -f "$REPO/policy/providers/$p.yaml" >/dev/null
  fi
done
(
  set -a; . "$CONF/tokens.env"; set +a
  openshell provider get household-mail >/dev/null 2>&1 \
    || openshell provider create --name household-mail --type household-mail --credential MAILBOX_TOKEN >/dev/null
  openshell provider get household-bank >/dev/null 2>&1 \
    || openshell provider create --name household-bank --type household-bank --credential BANK_TOKEN >/dev/null
)
echo "providers: $(openshell provider list 2>/dev/null | grep -c household) household providers"

# 4. Policy advisor on, every proposal waits for a person (manual).
openshell settings set --global --key agent_policy_proposals_enabled --value true --yes >/dev/null
openshell settings set --global --key proposal_approval_mode --value manual --yes >/dev/null
echo "advisor: on, manual approval"

# 5. The sandbox image, in the elf's own rootless Podman storage.
if ! podman image exists localhost/permission-slip-elf:0.1; then
  podman build -t localhost/permission-slip-elf:0.1 "$REPO/sandbox" >/dev/null
fi
echo "image: localhost/permission-slip-elf:0.1"

# 6. The sign-off service: its own venv, a user service on loopback.
VENV="$HOME/permission-slip-venv"
[[ -x "$VENV/bin/python" ]] || python3 -m venv "$VENV"
"$VENV/bin/pip" install -q -r "$REPO/signoff/requirements.txt"
install -m 644 "$REPO/deploy/permission-slip-signoff.service" "$HOME/.config/systemd/user/"
systemctl --user daemon-reload
systemctl --user enable --now permission-slip-signoff.service >/dev/null
systemctl --user restart permission-slip-signoff.service
echo "sign-off: http://127.0.0.1:17680 (phone: tailscale serve, see README)"
