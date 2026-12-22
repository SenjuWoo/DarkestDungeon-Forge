# STATE - Darkest Dungeon Forge

Version: 0.4.0, committed locally, not released. Public: github.com/SenjuWoo/DarkestDungeon-Forge. Owner: this repo.
Consumer: Enable All Mods (vendors `src/ddforge` minus cli/art modules; last launcher asset EnableAllMods-0.2.1.zip,
engine unchanged since).

## Last known good
- Release: v0.3.0 (tag on 80d98cf, CI green, 0 alerts).
- 0.4.0: full test run with Pillow and the installed game: 42 passed.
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

- Sprites: the game loads skel+atlas per class+animation (`heroes/%s/anim/%s.sprite.idle.skel` in
  the exe); skin folders give textures only. A body replacer (Overly Sexualized Vestal: 12-layer rig,
  0 region names shared with vanilla) smeared every vanilla-drawn Vestal skin's idle/combat while
  attacks (vanilla atlas) looked right. Rule: texture fits its rig when aspect ratio matches the
  atlas's declared page size (holds for all 2672 vanilla textures; OSV ships 4x). Patched install
  (855 swaps): user saw the visual glitches gone in game (quick check, 2026-12-19).
- 0.2.0's texture swap made skins wear another skin's body (user report: icon changes, body does not).
  0.2.1: one rig per class chosen by vote of non-vanilla skin mods kept whole (tie: mod body over game),
  `[prefer_rigs]` override, skin-only mods with >= half their skins unfit are left out (plan reruns until
  stable). Live: 5 packs left out (OSV, OS Antiquarian, antiquarian foxdemon, duchess NSFW c/e/g, Vixen
  palette C-R), swaps 855 -> 20. Not yet seen in game.
- Arena DLC (`dlc/1117860_arena_mp`) is multiplayer-only: mods' arena copies were mapped to campaign
  paths (818 files) until 0.2.1; `vanilla_files` now prefers base over DLC copies, arena last.
- Spine 2.1.27 binary: meshes always write the hull varint; parser reads 3750/3753 rigs byte-exact
  (failures: broken mod files). Rotated atlas regions packed 90 deg CCW; trim offset y from bottom.
- Art pipeline (0.3.0): paintover renders at texture density (median region px per skeleton unit),
  bake maps painted pixels back per triangle with a draw-order ID buffer; delta bake keeps untouched
  texels bit-exact (verified on vestal 12 anims). comfy-forge img2img (Anima, creativity 0.45, mask)
  on the idle paintover baked and rendered through the rig matches the AI image (scratch evidence).
  Hero animations share ~40% of parts pixel-identical (vestal 34/82, crusader 31/84): propagate.
- Sound (0.4.0): bank layout, the GUID rule and event -> sample walk are in `src/ddforge/audio.py`. Rendered in the
  game's FMOD 2.03.14 offline: four hero/enemy events, a camp skill and one music event with the vanilla sound and with
  a 1234 Hz tone replacing it (tone share 0.04-0.25 before, >0.99 after; 0.58 over the 243 s music event).
  Not confirmed in a fight.
  15 installed mods remap `event:/general/char/death_enemy` (3 different sounds). Which mod wins a remap is untested.
- Timescripts: positions with a `hit` term put struck characters on the attacker's side in game; user confirmed that
  vanilla-shaped expressions fixed it. Exact engine cause not isolated.
- Monster brains: any `raid/ai/*.monster_brains.json` file name loads (mods ship their own).
- Roster saves embed each hero as DSON inside `raw_data` (`heroClass` field); read by
  `campaign_hero_classes`.
- Local install: `%USERPROFILE%\bin\ddforge(.cmd)` shims, `DDFORGE_ROOT` (HKCU), skill
  `~/.claude/skills/darkestdungeon-forge`, row in the profile's PROJECTS.md; bundle registry lesson dropped.

## Open
- Art commands not yet tested in game: a `new-skin` letter and a `new-monster` spawn (user works on this PC;
  no game launches over their desktop without asking).
- Skin packs drawn for an unused body are left out, not adapted; an adapter (repaint onto another rig)
  would keep them.
- 11 mods ship a texture that does not match their own atlas (report-only; mod bugs, e.g. Twilight Knight).
- GitHub social preview image not set (no API): upload docs/presentation/social-preview.png in repo Settings.
- README images are rendered from real CLI output by a scratch script (not in repo); re-render on output changes.
- `new-hero` class loads in game (no class errors in app.log); not yet seen in the recruit UI or
  played in combat.

- `new-hero crusader paladin` + `loc2 build`: 135 files, 175 strings, official compile in 0.4 s;
  loaded with 201 mods to town without errors once camp-skill icons were copied.
- loc2 flag rule: 256 = single-line text, 0 = has line breaks (13329/13330 vanilla strings).

## Dead ends
- Running `localization.exe` from `_windows/win32` with an absolute project path: hangs and holds
  pipes; also must never rewrite the game's own `win32/project_paths.txt`.
- Copying a save into another slot for testing: Steam keeps cache entries; a copied mid-tutorial
  save gave flaky DSON-reader crashes. Test with real UI-created campaigns or the user's own slot.

## Commands
`ddforge.cmd doctor | plan | apply | validate`, `pytest -q`.
