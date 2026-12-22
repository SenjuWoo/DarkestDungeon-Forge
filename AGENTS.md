# Darkest Dungeon Forge agent contract

Modding forge for Darkest Dungeon (1). Python 3.11+, stdlib only. Entry from any shell:
`python <forge root>/ddforge-cli.py <command>` (`ddforge.cmd` only for an interactive prompt: cmd.exe
breaks quoting when the path and an argument both hold spaces). Every command prints JSON (compact
when piped), accepts `--json`, and listings stay under 8 KB unless `--full`.

Exit codes: 0 ok, 1 failed, 2 usage, 3 game or file not found. Every failure is one JSON envelope
(`ok/error/fix/next`) on stdout, stderr empty. `--help`/`--version` print plain text, start nothing.

## Start here

- `ddforge doctor`: game, Workshop, Vortex staging, save slots, mod counts, official tools.
- `ddforge plan`: what Enable All Mods would do (load order, duplicates, merges, whole-file
  overrides, broken references, DLC requirements). Read-only.
- `ddforge apply`: builds `mods/zz_EnableAllMods_Patch` and `mods/zz_EnableAllMods_Repaired`
  and writes a `-mod_profile` file that enables every mod.
- `ddforge capabilities`: every command.

Verify: `uv run --no-project --with pytest --with pillow pytest -q` (without Pillow the art tests are
skipped; with the game installed one test renders a replaced sound).

## What the game does (verified on the live build, see STATE.md)

- `Darkest.exe -mod_profile "<file>"` with `{"version":1,"mods":[{"name","source"}]}` enables
  that loadout when a campaign loads or is created. First entry = highest priority.
- Local mods are named by their `project.xml` `<Title>`, source `mod_local_source`; Workshop
  mods by id, source `Steam`. A local mod without `project.xml` is not installed.
- Two mods shipping the same path: the higher one replaces the whole file. The patch merges
  JSON (record arrays by id), `.loc2`, and `effects`/`colours` `.darkest` files instead.
- Dangling references crash or assert: a loot entry for an item no loaded file defines
  crashes in town; quirks/trinkets naming missing buffs assert. `validate` removes them
  per the campaign DLC features (`dlc_features` in the ini).
- Saves: `persist.*.json` are DSON binary (`dson.py`, byte-exact round trip) once played;
  a fresh campaign is plain JSON. Saves live in Steam userdata `remote/profile_N` and sync
  through Steam Cloud: edit them only with the game closed.
- Sprites: skeleton + atlas are per class and animation (`heroes/<c>/anim/`); skin folders only
  give the texture. spine-c maps regions by the atlas's declared page size, so a texture fits when
  its aspect ratio matches (2x/4x is fine). A texture drawn for another rig renders smeared;
  `sprites.py` picks per class the body (rig) most skin mods need (`[prefer_rigs]` overrides) and
  leaves out skin-only mods that cannot show with it. Mods' `dlc/*arena*` files are arena-only.
- Localization: the game reads only `localization/*.loc2`. A mod file named `english.loc2` would
  replace the game's own; mods use `<prefix>_<language>.loc2`. `loc2 build <mod>` runs the game's
  `localization.exe` from the mod's `localization` folder (its .bat convention, `project_paths.txt`
  = `..`; run from `win32` with an absolute path it hangs) and renames the output. `loc2 compile`
  is the stdlib fallback: byte-identical for plain text, not for colour/icon tags.

## Art (needs Pillow; guide: docs/ART.md)

- Look: `art examples [kind]`, `art info <class|monster>`, `art render <t> --skin X|all|<dir> --anim A|all`.
- Make: `new-skin <class|monster|dungeon>` (free letter, `--hue/--band` recolor), `new-monster <base> <id>
  [--dungeon d --levels 1,3,5]` (rig, variants, brains, strings, loc2, spawn lines).
- Repaint: `art paintover <t> --skin <dir> --anim all -o work` -> img2img each `paintover.png` with its
  mask, same prompt and seed, creativity 0.3-0.5 -> `art bake work <painted dir> -o <skin>/anim
  --propagate`. Delta bake: untouched texels stay exact, alpha is kept, hidden texels need another
  `--time`. Or `art unpack`/`pack --sync --alpha-from`, or `art recolor`.
- Always `art check <mod>` and look at an `art render` before `apply`.

## Sound and timescripts (guide: docs/AUDIO.md)

- `audio events [words]`, `audio render <event> -o x.wav [--mod d]`, `audio replace <event> <x.wav> --mod d`,
  `audio remaps`: replace a game sound without FMOD Studio, proven by an offline render and its levels.
- `timescript <mod>`: position expressions vanilla never uses (they misplace fighters without an error).

## Making mods

`new-mod <name>`, `new-hero <base_class> <new_id>` (clones a vanilla class with skills,
upgrades, class camping skills and icons, strings, compiled loc2; loaded live without errors), `merge`, `loc2`, `save`, `upload <mod> --yes`
(game's own Workshop uploader; publishing is the user's call).

## Rules

- Never write into another mod's folder except the documented `project.xml` repair; generated
  folders carry `.ddforge_generated` and are the only ones `apply` deletes.
- Saves: back up before any write (`save set-mods` does); never with the game running.
- Crash triage: `%LOCALAPPDATA%\CrashDumps\Darkest.exe.*.dmp` + `_windows/win64/app.log`
  (asserts show on screen only, not in the log). Record findings in STATE.md.
- Public text names only `SenjuWoo`; `tests/test_public_text.py` guards it.
- Read `lesson-inbox/` first; close lessons with the bundle's `lesson.py done`. What you learn
  about another owner's tool goes to that owner with `lesson.py drop`.

## Release

Bump `VERSION.txt`, `src/ddforge/__init__.py` and `pyproject.toml`, update `CHANGELOG.md`, run the tests, commit,
push `main`, wait for green CI on that commit, then `gh release create vX.Y.Z`
and `git fetch --tags` (the tag is made on GitHub).
Repository: https://github.com/SenjuWoo/DarkestDungeon-Forge (public).
