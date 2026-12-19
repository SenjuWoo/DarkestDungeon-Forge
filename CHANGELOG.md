# Changelog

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
