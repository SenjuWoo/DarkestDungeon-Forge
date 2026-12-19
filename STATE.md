# STATE - Darkest Dungeon Forge

Version: 0.1.0 (unreleased, local only). Owner: this repo. Consumer: Enable All Mods (vendors `src/ddforge`).

## Last known good
- `pytest -q` green on the working tree (see its output).
- Live game, full mod list (200 entries) through the Enable All Mods launcher: "applied 200 mods",
  campaign (Crimson Court off) loads to town, no assert, no crash.

## Verified facts (live build, Dec 2026)
- `-mod_profile <json>` (`{"version":1,"mods":[{"name","source"}]}`): applied when a campaign loads
  or is created; first entry wins on same path; quoted paths with spaces work; cmdline limit 511 bytes.
- Local mod id = project.xml `<Title>` (source `mod_local_source`); Workshop = id (`Steam`).
- Files written from this app under `%LOCALAPPDATA%` are app-virtualized; the game cannot read them.
- New campaigns save plain-JSON `persist.game.json` (no DLC list) until first save; played saves are DSON.
- Asserts appear only on screen ("ESC to skip"), never in app.log. Crash dumps land in
  `%LOCALAPPDATA%\CrashDumps`; label frames by nearby string refs (fault fn strings name the subsystem).
- Crashes seen and their causes: loot table item missing for the campaign's DLC (crash in town load,
  `Darkest.exe+0x5df442`); mod copying a Color of Madness building at a base path crashes campaigns
  with COM off; `-skipfeflow` new campaigns get almost no DLC, so they are not a faithful test.
- A plot quest whose dungeon the campaign lacks (dungeon = `dungeons/<d>/<d>.dungeon.json`, DLC
  feature off) destroys the campaign during load: use-after-free `Campaign::Current`
  (`Darkest.exe+0x51f5df`, freed-heap `0xfeeefeee` in registers) in roster setup. `validate` drops
  such quests and their dependents. Include-half bisects mislead here: an add-on without its base
  mod fails the same way.
- `localization.exe` (game `_windows/win32`) compiles string tables from the folder named in its
  `project_paths.txt`; it converts `{colour_start|x}` tags into binary codes, so the stdlib compiler
  only matches it for plain strings (8534/9435 vanilla entries identical).

## Open
- `loc2 build` (localization.exe wrapper) not yet run live.
- `new-hero` scaffold not yet loaded in game.

## Dead ends
- Copying a save into another slot for testing: Steam keeps cache entries; a copied mid-tutorial
  save gave flaky DSON-reader crashes. Test with real UI-created campaigns or the user's own slot.

## Commands
`ddforge.cmd doctor | plan | apply | validate`, `pytest -q`.
