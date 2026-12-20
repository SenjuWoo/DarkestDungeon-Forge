# Quality assessment

How good the current version really is, scored from evidence. Re-assess after every release.

Version: 0.2.0
Commit: 017b535
Date: 2026-12-19
Assessor: claude-opus-5-5, live runs on a 226-mod install plus an independent verifier pass (Sonnet)
Verdict: usable-with-gaps
Bar: the game's own DD1 Mod Manager (enables mods; no merge, repair, validation or sprite fix)

| Dimension | Score | Evidence |
|---|---|---|
| Works as asked (every requested feature, end to end) | 4 | run: 199-mod profile applied live, campaign loads to town without assert or crash; user: Vestal smearing gone in game after the 855-texture sprite fix |
| Output quality (look, feel, sound, craft against the bar) | 4 | seen: region cuts of the Vestal skin O texture before/after under the loaded atlas; run: 30 merges, 12 broken references removed, crashes reproduced without and gone with |
| Robustness (errors, edge cases, bad input, other mods/apps) | 3 | cmd: usage errors give one JSON envelope, exit 2; run: verifier found the save check misfiring with checks off (fixed, re-run gives no risks); brain/save checks have no live positive case |
| Code and data health (structure, no dead or copied leftovers) | 4 | cmd: pytest -q 22 passed; file: stdlib only, launcher vendors a byte-identical src/ddforge |
| Install, docs and packaging (a stranger can use it) | 4 | cmd: ddforge --version 0.2.0 from bash, cmd and pwsh via PATH shim; file: README with images, AGENTS.md 4.4 KB, uabs-companion.json |
| Evidence (what was really run or seen, not assumed) | 3 | run: plan/validate on the live set (listings under 8 KB); user: quick in-game check of the Vestal only; upload never run |

## Weakest points
- `upload` is a wrapper that was never run; `new-hero` classes were not played in combat.

## Not checked
- Sprite fix in game for classes other than the Vestal (Vixen, Duchess, Antiquarian, Flagellant, cultists): checked by atlas maths only.
- Monster brain and save-crash checks against a real positive case (none in the live set).

## Next to raise the score
- Play a mission with each fixed class and a new-hero clone, then score evidence up.
