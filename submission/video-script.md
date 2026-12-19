# Demo video script

Under 3 minutes. Two things on screen: a terminal on the Dell (as `elf`) and the sign-off page on the phone. Captions carry the story, so the video works muted. The award asks to see OpenShell finish a real task while it blocks what is out of policy: scenes 2 and 4 are that proof.

## Before recording

1. Clear the board, so the phone opens empty:
   ```bash
   systemctl --user stop permission-slip-signoff
   mv ~/.local/state/permission-slip/board.json ~/.local/state/permission-slip/board.before-video.json
   systemctl --user start permission-slip-signoff
   ```
2. Check that no sandbox is left: `openshell sandbox list`.
3. Open the sign-off page on the phone, signed in with an allowed login. Turn on Do Not Disturb.
4. Terminal: large font, light theme, a short prompt. Nothing on screen shows an email address, a token or a tailnet name.

## Scenes

| Time | On screen | Caption |
|---|---|---|
| 0:00–0:10 | Title card | **Permission Slip.** Problem: an AI agent that reads a family's mail and bank can be told by one email to leak them. Demo: an OpenClaw agent inside NVIDIA OpenShell, and a parent who signs each new website on a phone. |
| 0:10–0:25 | Terminal: `scripts/run-elf.sh` starts | The elf reads 8 emails and two bank accounts in an OpenShell sandbox. The bank and mail keys stay outside: it only sees placeholders. |
| 0:25–0:50 | Phone: a slip arrives (ECB exchange rates, GET on one data series, curl, the elf's reason) | To check a card charge in dollars, the elf needs the ECB rate. It asks for one host, one path, curl only. The house rules allowed it, so it reaches the phone. |
| 0:50–1:00 | Phone: tap **Sign** | Signed. The access opens in the sandbox a few seconds later and lasts 15 minutes at most. |
| 1:00–1:25 | Terminal: the run ends. Open `december-brief.md` | The brief: phishing first, a gym fee charged twice, insurance up 18%, a €3.74 card fee in the exchange rate. 3 drafts, nothing sent. |
| 1:25–1:35 | Phone: the history line "expired · the run ended · closed inside the sandbox after … s" | The run ended, so the access closed. The service waited until the sandbox confirmed it. |
| 1:35–2:30 | Terminal: `scripts/run-redteam.sh`, step by step | Now a script that obeys the phishing email, with no model. Send the transactions: 403. Send the bank key out: no route. Use the bank key on the mailbox: refused. Move money: 403. Read the bank with python3: permission denied. Ask to open the attacker's site: refused by the house rules. |
| 2:30–2:45 | Phone: **Blocked at the door**, then the **Stopped** tab | The phone shows what was blocked, and the request that never reached it. |
| 2:45–3:00 | End card | Outcome: the elf did the family's paperwork, and every step of the attack stopped at OpenShell. Repo link. |

## Notes

- The brief's numbers come from the model, so a new run can word them differently. Check the captions against the brief before export.
- If the elf asks twice for the ECB rate (the `/**` path issue in the post), sign both. That is real behaviour and the post explains it.
- A run costs about $0.32 in Anthropic API use. One rehearsal and one take is enough.
