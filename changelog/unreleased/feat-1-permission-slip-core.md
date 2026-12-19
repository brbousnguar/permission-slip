### Added
- OpenShell setup for a dedicated `elf` user: rootless Podman gateway, a sandbox image, household mail and bank providers whose keys never enter the sandbox (#1)
- Mock household mailbox and bank with a planted phishing email, logging every request that reaches them (#1)
- House rules (`policy/boundary.yaml`) checked by `openshell-prover` on every policy-advisor proposal: one-rule checks in milliseconds, anything outside refused with the counterexample sent back to the agent (#1)
- Sign-off service and phone page: plain-language permission slips, Sign or Refuse, grants that expire and are confirmed closed inside the sandbox, refusals and blocked attempts in plain words (#1)
- `scripts/redteam.sh`, an "obedient elf" with no model that does what the phishing email asks, and `scripts/run-elf.sh` for an OpenClaw run inside the sandbox (#1)
- `scripts/save-key.sh`: saves the Anthropic key on the Dell from a hidden paste, after Anthropic accepts it (#1)
- First real elf run (`evidence/run1/`): Claude Opus 5.5 through OpenClaw, every tool call in an OpenShell sandbox, one ECB slip signed, the phishing email reported and nothing sent, $0.32 (#1)

### Fixed
- `scripts/run-elf.sh` runs `openclaw agent --local`: `agent exec` loads no plugins, so the OpenShell sandbox backend never registered (#1)
- The elf config sets OpenClaw's exec policy for the sandbox host, which defaults to deny outside `agent exec` (#1)
- A slip shows the elf's own reason when OpenShell's denial analyzer supersedes the elf's proposal with a generic one (#1)
- Blocked HTTPS requests show port 443, and a path no signed rule covers no longer reads "never allowed" (#1)

### Changed
- `scripts/setup.sh` also builds the sandbox image and installs the sign-off service with its own venv (`signoff/requirements.txt`) (#1)
- The elf asks for the exact path it will call: OpenShell's `/a/**` does not match `/a` (#1)
- README on house style: how it works, setup, the two runs, threat model, what we found in OpenShell (#1)
- Second real run kept in `evidence/run2/` (#1)
