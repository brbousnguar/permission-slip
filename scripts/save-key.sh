#!/usr/bin/env bash
# Save the Anthropic Console API key the elf runs on, for the elf user only.
# The key is read hidden, checked against Anthropic's free /v1/models
# endpoint, and never put on a command line.
set -euo pipefail
umask 077
F="$HOME/.config/permission-slip/anthropic.env"
mkdir -p "$(dirname "$F")"

read -rs -p "Paste the Anthropic key (it stays hidden), then press Enter: " k; echo
case "$k" in
  sk-ant-oat*)   echo "That is a Claude plan token. Use a Console API key."; exit 1 ;;
  sk-ant-admin*) echo "That is an Admin key. Use a normal Console API key."; exit 1 ;;
  sk-ant-*)      ;;
  *)             echo "That does not look like an Anthropic key. Nothing saved."; exit 1 ;;
esac

code=$(printf 'x-api-key: %s\n' "$k" | curl -s -o /dev/null -w '%{http_code}' -H @- \
  -H 'anthropic-version: 2023-06-01' https://api.anthropic.com/v1/models)
if [ "$code" != 200 ]; then
  echo "Anthropic answered $code to that key. Nothing saved."; exit 1
fi
printf 'ANTHROPIC_API_KEY=%s\n' "$k" > "$F"
echo "Key works. Saved for the elf user only ($F)."
