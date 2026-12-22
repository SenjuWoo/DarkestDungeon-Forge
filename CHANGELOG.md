# Changelog

## 0.4.0 - 2026-12-22

- New: replace any game sound with your own WAV, without FMOD Studio. `audio replace <event> <x.wav> --mod <dir>`
  clones the vanilla bank under new ids, puts your sound in it, remaps the event and checks the result by
  rendering it in the game's own FMOD runtime. `audio events` lists all 3000 events with length and bank,
  `audio render` writes any event to a WAV and measures it. The game is not started.
- New: `audio remaps` lists the sound events installed mods remap and the ones they fight over.
- New: `timescript <mod>` finds position expressions in combat timescripts that the game never uses. Such an
  expression moved struck characters to the attacker's side without any error.
- Changed: a wrong argument or mistyped command names the command to look at instead of the general list.
- Changed: piped JSON is compact, as documented, so listings hold more within 8 KB.
- Changed: `doctor` warns when an installed copy of the agent skill is missing or older than this version.
- Guide: `docs/AUDIO.md`.

## 0.3.0 - 2026-12-19

- New: `art` commands for hero, monster and environment art, built on a Spine 2.1 reader that parses
  every rig of the game and a 226-mod install except 3 broken mod files:
  `info`, `render` (pose, frame sheet, GIF, every skin side by side), `unpack`/`pack` (one upright PNG
  per part, exact round trip, shared parts synced across animations, alpha restored on opaque AI output),
  `recolor` (hue band), `check` (texture vs the rig it will meet, empty parts, layer sizes, loc2),
  `examples` (what installed mods already do, by kind).
- New: AI repaint route. `art paintover` renders a pose at texture resolution with a mask, and `art bake`
  maps the repainted image back onto the textures through the game's own triangles. It is a delta bake,
  so untouched texels stay bit-exact and alpha is kept. `--propagate` carries repainted parts to the
  other animations. Shown end to end with an img2img repaint through Comfy Forge.
- New: `new-skin <class|monster|dungeon>` (first free skin letter, optional recolor, rendered preview
  icon) and `new-monster <base> <new_id>`, which clones rig, variants, AI brains and strings, builds the
  loc2 and can add spawns to a dungeon's encounter tables.
- Art commands need Pillow (`pip install pillow`, extra `art`); everything else stays standard library.
- Guide: `docs/ART.md`.

## 0.2.1 - 2026-12-19

- Fixed: skins showed another skin's body under their own portrait. 0.2.0 swapped textures that could not
  fit the body in use for another skin's texture. Now, when several mods ship a body (rig) for a class,
  the one that keeps the most skin mods whole is used (ties: the mod's body over the game's;
  `[prefer_rigs]` picks one per class), and skin-only mods whose skins still cannot show their own art
  are left out of the profile, with the report naming the `[prefer_rigs]` line that keeps them.
- Fixed: files in a mod's `dlc/1117860_arena_mp/` (the multiplayer arena) were repaired into campaign
  paths (818 files on the live install, among them a crusader rig and 624 skin textures).
- Fixed: the vanilla index preferred DLC and arena copies over base-game files.
- Dungeon encounter tables (`*.mash.darkest`) merge when several mods ship one, so every mod's
  monsters can spawn.

## 0.2.0 - 2026-12-19

- Sprite rig check: every skin texture must fit the Spine atlas the game loads. A body-replacer mod
  changes the rig for all skins of a class; skins drawn for another rig rendered smeared (idle and
  combat poses while attacks looked fine). Misfits get a fitting texture in the patch; an atlas and
  its skeleton always come from one mod; `[vanilla_rigs]` keeps the game's rig for listed classes.
  Live install: 855 textures fixed in 6 hero classes and 2 monsters; 11 mods whose own texture does not
  match their own atlas are reported, not changed.
- `plan` lists `sprites`; the report has a SPRITES FIXED section; summary `sprite_textures_fixed`.
- Monster AI brain check: a monster whose brain no installed file defines (an add-on without its base
  mod) is reported under NEEDS ATTENTION; the game asserts when it spawns.
- Save check: played campaigns whose roster holds heroes of a class no enabled mod defines are listed
  (`save_risks`, report CAMPAIGNS THAT WOULD CRASH ON LOAD) before the game is launched.
- Summary splits `broken_references_removed` (fixed) from `needs_attention` (reported only).
- Agent install: `uabs-companion.json` manifest; the skill covers sprites and crash triage.
- Repaired files keep their mod's name internally, so per-mod pairing works for mis-packaged mods.

## 0.1.0 - 2026-12-19

- Enable All Mods engine: scan local, Vortex and Workshop mods; duplicate detection; repair of
  mis-packaged mods; load order tiers; merge of JSON, loc2 and effects/colours `.darkest` files;
  `-mod_profile` output.
- README with real-output screenshots, GitHub CI (Windows + Linux, Python 3.11 and 3.14).
- Plot quests set in a dungeon the campaign lacks are dropped (fixes a campaign-load crash).
- Every CLI failure is a JSON envelope (missing file = exit 3); listings bounded to 8 KB.
- Save backups go to Documents/ddforge/save_backups, outside the Steam Cloud folder.
- Cross-mod reference validation (quirk/trinket buffs, damage-over-time effects, loot items) with
  per-campaign DLC features; fixed copies go into the compatibility patch.
- DSON save codec (byte-exact round trip) and applied-mods editing.
- loc2 codec, merge and compiler; `loc2 build` wraps the game's localization.exe.
- CLI: doctor, plan, apply, mods, conflicts, validate, save, loc2, new-mod, new-hero, upload,
  launch, merge.
