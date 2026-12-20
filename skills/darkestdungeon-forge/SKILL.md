---
name: darkestdungeon-forge
description: Use for any Darkest Dungeon (1) modding task - enabling all mods, mod conflicts, crashes or asserts, smeared/glitched hero or monster sprites, load order, save files, loc2 localization, new hero classes, Workshop upload.
---

`ddforge` is on PATH (root: `%DDFORGE_ROOT%`, entry `python <root>/ddforge-cli.py`). Follow the
forge's `AGENTS.md`. Every command prints JSON; `ddforge capabilities` lists them.

1. `ddforge doctor`, then `ddforge plan` (read-only) before any `apply`.
2. Crash or assert: read `plan` -> `broken_references`, `save_risks`, `dlc_requirements`; crash dump in
   `%LOCALAPPDATA%\CrashDumps` plus `_windows/win64/app.log`; asserts show on screen only.
3. Smeared sprite: `plan` -> `sprites`. Skins only swap textures; the rig (skel + atlas) is per class.
   A body replacer breaks skins drawn for another rig; the patch swaps in fitting textures, or list
   the class under `[vanilla_rigs]` in the ini to keep the game's rig.
4. The user plays through Enable All Mods (Steam launch option `"<launcher>\EnableAllMods.exe" %command%`),
   which runs this engine on every launch; `ddforge apply` builds the same patch by hand.
5. Never write into another mod's folder; generated folders carry `.ddforge_generated`.
