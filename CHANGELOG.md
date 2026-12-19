# Changelog

## 0.1.0 - unreleased

- Enable All Mods engine: scan local, Vortex and Workshop mods; duplicate detection; repair of
  mis-packaged mods; load order tiers; merge of JSON, loc2 and effects/colours `.darkest` files;
  `-mod_profile` output.
- Cross-mod reference validation (quirk/trinket buffs, damage-over-time effects, loot items) with
  per-campaign DLC features; fixed copies go into the compatibility patch.
- DSON save codec (byte-exact round trip) and applied-mods editing.
- loc2 codec, merge and compiler; `loc2 build` wraps the game's localization.exe.
- CLI: doctor, plan, apply, mods, conflicts, validate, save, loc2, new-mod, new-hero, upload,
  launch, merge.
