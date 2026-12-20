# QUALITY - Darkest Dungeon Forge 0.2.0

Scores 1-5 from evidence on 2026-12-19. Verdict cannot exceed the lowest score.

| Area | Score | Evidence |
|---|---|---|
| Enable-all engine (scan, merge, repair, profile) | 4 | 226 mods installed, 199-entry profile applied live; town loads, no assert or crash |
| Reference validation | 4 | 12 broken references removed; crash reproduced without, gone with (plot quest, loot) |
| Sprite rig check | 4 | 855 swaps on the live set; region cuts compared before/after; user saw smearing gone in game (quick check) |
| Brain / save checks | 3 | unit test + live run (0 missing brains, rosters of slots 0 and 8 read); no positive case seen live |
| CLI agent contract | 4 | verifier pass: envelopes, exit codes, listings < 8 KB on the live mod set |
| DSON / loc2 codecs | 4 | DSON byte-exact round trip; loc2 compile byte-identical to official for plain text |
| new-hero | 3 | clone loads live with 200 mods, no class errors; not seen in recruit UI or combat |
| loc2 build | 4 | official localization.exe, 0.4 s, output identical to stdlib compile on the clone |
| upload | 1 | wrapper only, never run (publishing not requested) |

Weakest: `upload` (unrun), `new-hero` gameplay, brain/save checks without a live positive case.
Benchmark: the game's own DD1 Mod Manager, which enables mods but neither merges, repairs,
validates nor fixes sprites.

Verdict: 3 - usable; enable-all path and sprite fix verified live, hero authoring needs a playthrough.
