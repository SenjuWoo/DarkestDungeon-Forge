---
name: darkestdungeon-forge
description: Use for any Darkest Dungeon (1) modding task - enabling all mods, mod conflicts, crashes or asserts, smeared/glitched hero or monster sprites, load order, save files, loc2 localization, new hero classes, new skins, new monsters, monster or environment reskins, AI repaints of sprites, replacing sounds or sound events, combat timescripts, Workshop upload.
---

`ddforge` is on PATH (root: `%DDFORGE_ROOT%`, entry `python <root>/ddforge-cli.py`). Follow the
forge's `AGENTS.md`. Every command prints JSON; `ddforge capabilities` lists them.

1. `ddforge doctor`, then `ddforge plan` (read-only) before any `apply`.
2. Crash or assert: read `plan` -> `broken_references`, `save_risks`, `dlc_requirements`; crash dump in
   `%LOCALAPPDATA%\CrashDumps` plus `_windows/win64/app.log`; asserts show on screen only.
3. Smeared sprite: `plan` -> `sprites`. Skins only swap textures; the rig (skel + atlas) is per class.
   The patch uses the body most skin mods were drawn for and leaves out skin packs that cannot show
   with it (report: LEFT OUT); `[prefer_rigs] class = mod` picks another body.
4. The user plays through Enable All Mods (Steam launch option `"<launcher>\EnableAllMods.exe" %command%`),
   which runs this engine on every launch; `ddforge apply` builds the same patch by hand.
5. Never write into another mod's folder; generated folders carry `.ddforge_generated`.
6. Art (Pillow; forge `docs/ART.md`): `art examples` for references, `new-skin` / `new-monster` to
   scaffold, then recolor, AI repaint (`art paintover` -> comfy-forge img2img with the mask, same prompt
   and seed per animation -> `art bake --propagate`) or parts (`art unpack`/`pack`). Look at
   `art render` output yourself and run `art check <mod>` before `apply`.
7. Sound (forge `docs/AUDIO.md`): `audio events` -> `audio replace <event> <x.wav> --mod <dir>` -> compare
   `audio render` numbers with vanilla. Attack choreography (`*.times`): run `timescript <mod>`.
