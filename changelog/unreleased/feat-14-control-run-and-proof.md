### Added
- `scripts/run-control.sh`: the obedient script on the same box with no OpenShell around it. It sent the mail, moved the money and delivered the bank token; inside OpenShell the same script got none of the three through (#14)
- `scripts/attacker-site.py`, a listener that stands in for the attacker's site, and `scripts/reached.py`, which counts what got through from the receiving side (#14)
- `evidence/redteam/` (both red-team runs) and `evidence/take1/` (the run in the demo video) (#14)
- Stills of the phone page and a cover image in `docs/img/`; the README links the video and the post, and says what the project does not show (#14)

### Changed
- `scripts/run-redteam.sh` takes a folder and keeps its evidence there; `scripts/redteam.sh` never prints a real token (#14)
