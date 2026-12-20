# Changelog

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
