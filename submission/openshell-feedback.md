# OpenShell feedback (for the survey)

Notes for the OpenShell feedback survey, from building Permission Slip on OpenShell 0.1.12 with OpenClaw 2026.12.16 (rootless Podman, one Linux box). Each point has its proof in this repo.

## What worked well

- **Providers and placeholders.** The mail and bank tokens never enter the sandbox. The agent sees `openshell:resolve:env:..._BANK_TOKEN`, and OpenShell swaps the real token in on the way out. Proof: `scripts/redteam.sh` step 0.
- **A token is bound to its service.** The bank token sent to the mailbox comes back `403 credential_endpoint_mismatch`. Step 5.
- **L7 deny rules.** `POST /send` and `POST /transfers` are refused with a clear JSON body: policy, rule, method, path, binary. Steps 3 and 6.
- **Binary pinning.** The same bank read from python3 gets "Permission denied", because the rule names curl only. Step 7.
- **The policy advisor flow.** `policy.local/v1/proposals` plus `/wait` gives an agent a clean way to ask and to learn why it was refused.
- **`openshell-prover`.** Checking one new rule against a boundary file takes 36 to 96 ms in our runs. That made "house rules before a person" possible.
- **The current policy version in the SDK.** We could prove a grant was open inside the sandbox (3.6 s after signing) and closed again (0.6 s after the run ended). `evidence/run1/decisions.jsonl`.
- **OCSF logs.** One line per decision, with the policy name and the engine. Our evidence is built from them.

## Friction and what would help

1. **The built-in risk check passed an exfiltration.** A proposal to `POST /api/confirm` on the attacker's host came back "prover: no new findings". A new public host with no credential attached looks harmless to it, yet the body can carry anything the agent read. With auto approval on, it would have opened. Suggestion: flag any new host that accepts a write method, and say in the docs that auto approval is unsafe for new public hosts.
2. **The agent's reason disappears.** When the denial analyzer drafts a rule for the same blocked connection, its chunk supersedes the agent's ("superseded by chunk ...") and the rationale becomes "Allow curl to connect to ...". The person who approves loses the agent's "why". Suggestion: keep the agent's chunk, or copy its rationale into the new one. We work around it by reading the rejected chunk. `signoff/service.py`, `agent_reason`.
3. **The analyzer drafts wide L4 rules.** `allow_data_api_ecb_europa_eu_443` allows any traffic to the host. Our house rules refused it in run 2. Suggestion: when the blocked request was HTTP, draft the L7 rule for that method and path.
4. **`/a/**` does not match `/a`.** In both runs the elf asked for `/service/data/EXR/D.USD.EUR.SP00.A/**`, then called `/service/data/EXR/D.USD.EUR.SP00.A` and got an L7 deny with `policy:-`. Suggestion: let `/**` match the bare path too, or name the closest rule in the denial.
5. **The advisor guide is missing.** A denial's `next_steps` points to `/etc/openshell/skills/policy_advisor.md`, which is not in 0.1.12 sandboxes. We wrote our own instructions in `openclaw/AGENTS.md`.
6. **A whole-policy check is slow.** About 113 s for the full candidate policy, against milliseconds for the one new rule. Suggestion: a prover mode that checks only the diff.
7. **Policy changes take 3 to 10 s to reach the sandbox.** Fine, but worth a line in the docs, with `current_policy_version` as the way to know when a change is live.

## One for OpenClaw

`openclaw agent exec` starts with `loadPlugins: never`, so the OpenShell sandbox backend never registers: "Sandbox backend "openshell" is not registered". `openclaw agent --local` loads plugins and works. A clearer error, or a flag to load plugins in `exec`, would save time.
