# QUALITY - Darkest Dungeon Forge 0.1.0

Scores 1-5 from evidence on 2026-12-19. Verdict cannot exceed the lowest score.

| Area | Score | Evidence |
|---|---|---|
| Enable-all engine (scan, merge, repair, profile) | 4 | 225 mods installed, 200-entry profile applied live; town loads, no assert or crash |
| Reference validation | 4 | 12 broken references removed; crash reproduced without, gone with (plot quest, loot) |
| CLI agent contract | 4 | verifier pass + re-run: envelopes, exit codes, all listings < 8 KB on the live mod set |
| DSON / loc2 codecs | 4 | DSON byte-exact round trip; loc2 compile byte-identical to official for plain text |
| new-hero | 3 | clone loads live with 200 mods, no class errors; not seen in recruit UI or combat |
| loc2 build | 4 | official localization.exe, 0.4 s, output identical to stdlib compile on the clone |
| upload | 1 | wrapper only, never run (publishing not requested) |

Weakest: `upload` (unrun), `new-hero` gameplay. Benchmark: the game's own DD1 Mod Manager,
which enables mods but neither merges, repairs nor validates them.

Verdict: 3 - usable; enable-all path verified live, hero authoring needs an in-game playthrough.
