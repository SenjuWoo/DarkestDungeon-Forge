# Quality assessment

How good the current version really is, scored from evidence. Re-assess after every release.

Version: 0.2.1
Commit: de74cb2 (code; this record committed after)
Date: 2026-12-19
Assessor: claude-opus-5-5, live plan runs on a 226-mod install, skeleton renders of the skins as loaded, plus an independent verifier pass (Sonnet)
Verdict: usable-with-gaps
Bar: the game's own DD1 Mod Manager (enables mods; no merge, repair, validation or sprite fix)

| Dimension | Score | Evidence |
|---|---|---|
| Works as asked (every requested feature, end to end) | 3 | user: 0.2.0 showed some skins with another skin's body; run: 0.2.1 plan picks one body per class by skin-mod vote and leaves 5 skin packs out, needs_attention 0; not yet seen in game |
| Output quality (look, feel, sound, craft against the bar) | 3 | seen: renders of vestal skins O, Q, V and A with the body the patch loads each show their own art; run: texture swaps fell from 855 to 20; 5 skin packs (vestal, antiquarian x2, duchess, vixen palette) are left out instead of shown wrong |
| Robustness (errors, edge cases, bad input, other mods/apps) | 3 | run: verifier found the drop loop could return a plan without its last drops and `base` matching mod names (both fixed, test added); cmd: arena DLC paths no longer map to campaign files (818 files were) |
| Code and data health (structure, no dead or copied leftovers) | 4 | cmd: pytest -q 27 passed; file: stdlib only, launcher vendors a byte-identical src/ddforge |
| Install, docs and packaging (a stranger can use it) | 4 | cmd: EnableAllMods.exe --no-launch rebuilds the patch and writes the report with the [prefer_rigs] line per left-out pack; file: README, AGENTS.md, CHANGELOG 0.2.1 |
| Evidence (what was really run or seen, not assumed) | 3 | run: live plan and launcher rebuild; seen: offline renders; not seen in game for this release |

## Weakest points
- Skin packs drawn for a body that is not chosen are left out rather than adapted; the user loses them unless they set [prefer_rigs].
- The fix is checked by offline renders, not in game.

## Not checked
- In-game look of crusader (Xelsword body), flagellant (NSFW body) and the vestal skins after this release.
- `upload`; `new-hero` classes in combat.

## Next to raise the score
- In-game pass over each class whose body was chosen; an adapter that repaints a skin onto another body (art pipeline) so left-out packs can stay.
