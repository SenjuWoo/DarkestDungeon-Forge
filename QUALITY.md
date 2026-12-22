# Quality assessment

How good the current version really is, scored from evidence. Re-assess after every release.

Version: 0.4.0
Commit: 5974247 (code; this record committed after)
Date: 2026-12-22
Assessor: claude-opus-5-6, live CLI runs and offline FMOD renders on the installed game; art and in-game rows carried from 0.3.0
Verdict: usable-with-gaps
Bar: the DD1 modding workflow by hand (Spine editor + image editor + texture packer, mod manager); the game's own Mod Manager for enabling

| Dimension | Score | Evidence |
|---|---|---|
| Works as asked (every requested feature, end to end) | 3 | run: new-skin (hero, monster, dungeon) and new-monster (brains, strings, loc2 via localization.exe, mash spawns) build mods that pass art check; seen: AI repaint baked and rendered through the rig; not loaded in game this release |
| Output quality (look, feel, sound, craft against the bar) | 4 | run: six events rendered through the game's FMOD with a replaced sound, tone share >0.99 in the single-layer ones; seen: paintover -> Anima img2img -> bake renders like the AI image across 6 idle frames; run: delta bake identity bit-exact, unpack/pack round trip pixel-identical; compare: texels hidden in the pose keep old paint (needs more poses) |
| Robustness (errors, edge cases, bad input, other mods/apps) | 3 | cmd: bad target, bad action give one JSON envelope with exit codes; run: Spine reader parses 3750/3753 live rigs (3 broken mod files); art check false positives fixed after a live run; run: verifier found cloned brains naming old skill ids, every level spawning tier A, examples collapsing past 8 KB, deltas doubled on shared triangle edges (all fixed; crusader +60 repaint now max 68, was 120; hag clone brains name hag_two_* skills; weald levels spawn A,A,B,B,C) |
| Code and data health (structure, no dead or copied leftovers) | 4 | cmd: pytest 42 passed incl. a synthetic Spine rig and FMOD bank (no game needed) and one live FMOD render; file: Pillow only for art modules, launcher excludes them |
| Install, docs and packaging (a stranger can use it) | 4 | cmd: ddforge-cli.py --version prints 0.4.0, python -m ddforge also runs (verifier); file: docs/ART.md (where art lives, three repaint routes, comfy-forge command), AGENTS.md 5.3 KB, skill updated, pyproject extra `art` |
| Evidence (what was really run or seen, not assumed) | 3 | run: live CLI on the real install; seen: renders and the AI repaint; not seen in game |

## Weakest points
- No in-game proof of a skin or monster made with the art commands, or of a sound made with `audio replace`.
- The bake repaints only texels visible in the chosen pose; occluded parts need more paintovers or the parts route.
- The forge edits textures, not skeletons: no new silhouettes or animations.

## Not checked
- A new skin letter appearing on recruits in game; a `new-monster` spawning and fighting in game.
- AI repaint across every animation of one skin (only idle went through an image model; the rest was a scripted recolor).
- `upload`; `new-hero` classes in combat.

## Next to raise the score
- In-game pass: a new-skin letter on a recruit, a new-monster in the crypts, a paintover-repainted skin in combat.
- Rig adapter: repaint a left-out skin pack onto the body in use so it can stay in the load order.
