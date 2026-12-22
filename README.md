<div align="center">

![Darkest Dungeon Forge: a torch mark on a dark red card, with the tagline 'Turn on every mod, merge what collides and strip the references that crash the game. Then make your own.' and the chips -mod_profile, JSON/loc2 merge, crash validator, hero cloning and DSON saves](docs/presentation/hero.png)

[![CI](https://github.com/SenjuWoo/DarkestDungeon-Forge/actions/workflows/ci.yml/badge.svg)](https://github.com/SenjuWoo/DarkestDungeon-Forge/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/SenjuWoo/DarkestDungeon-Forge?label=release&color=7a1c18&labelColor=0d1117)](https://github.com/SenjuWoo/DarkestDungeon-Forge/releases/latest)
[![Python](https://img.shields.io/badge/python-3.11%2B-4f8fd6)](pyproject.toml)
[![Dependencies](https://img.shields.io/badge/dependencies-none%20(stdlib)-2ea043)](pyproject.toml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Status: early](https://img.shields.io/badge/status-early-orange)](QUALITY.md)

**[Install](#install)** · **[Tour](#a-two-minute-tour)** · **[Commands](#commands)** · **[How it works](#how-it-works)** · **[For AI agents](#for-ai-agents)** · **[Changelog](CHANGELOG.md)**

</div>

Darkest Dungeon Forge is a local command-line workbench for **Darkest Dungeon (1)** mods, built for AI agents and the
people who drive them. It reads the game you have installed, every mod in its `mods` folder (Nexus and Vortex installs
included) and your Steam Workshop subscriptions, and turns a big pile of mods into one loadout that starts without
crashing. Then it helps you make your own: clone a hero class, build its strings with the game's own compiler,
edit saves, upload to the Workshop.

No service, account, API key or install step. Python 3.11+ and the standard library; the game's own tools do the rest.

## What you get

- **Every mod on, every campaign.** The game's mod menu wants one click per mod per save. `apply` writes a
  `-mod_profile` file that the game applies on campaign load and creation: 200 mods, zero clicks.
- **Conflicts merged, not lost.** When several mods replace the same file, JSON record arrays are merged by id,
  `.loc2` string tables and `effects`/`colours` `.darkest` files are combined, and the rest follow a clear priority.
  The merged files go into one generated patch mod; no mod's own folder is touched.
- **Crashes found before the game finds them.** `validate` follows cross-mod references the way the game resolves
  them (quirk and trinket buffs, damage-over-time effects, loot items, plot-quest dungeons) against the DLC your
  campaigns actually have, and removes the dangling ones that crash in town or on campaign load.
- **No smeared sprites.** The game loads one skeleton and atlas per class and animation; skins only
  swap the texture. When a body-replacer mod changes a class's rig, every skin drawn for the old rig
  renders smeared. The forge checks every texture against the rig in use and puts a fitting one in
  the patch. Where mods disagree on the body, the one most skin mods were drawn for wins
  (`[prefer_rigs]` picks another), and skin packs that cannot show with it are left out and named in
  the report, so no skin wears another skin's body.
- **Problems that cannot be patched are named before you play.** A monster whose AI brain no
  installed mod defines (an add-on without its base mod), or a saved campaign holding heroes of a
  class you no longer have, is listed under NEEDS ATTENTION instead of crashing mid-run.
- **Broken packaging repaired.** Mods zipped one folder too deep, duplicates installed from Workshop and Nexus at
  once, and mods with no loadable files are detected; the repair is a generated mod, the originals stay as they are.
- **Skins, monsters and environments, with AI in the loop.** The forge reads the game's Spine rigs, so it
  can render any hero or monster in any skin and pose. Its paintover renders a pose for an AI (or you) to
  repaint, and a bake maps the repainted pixels back onto the textures through the game's own triangles.
  `new-skin` and `new-monster` scaffold the mod; `art check` proves every texture fits the body it will
  meet. Guide: [docs/ART.md](docs/ART.md).
- **New heroes in under a second.** `new-hero crusader templar` clones a vanilla class with its skills, upgrades,
  class camping skills, icons and 175 strings, compiled into a `.loc2` by the game's own `localization.exe`.
- **Your own sounds, no FMOD Studio.** `audio replace <event> <file.wav>` clones the game's sound bank with your
  sound in it, points the event at it and renders the result through the game's own FMOD runtime to prove it
  plays. `audio remaps` shows which installed mods fight over an event. Guide: [docs/AUDIO.md](docs/AUDIO.md).
- **Saves you can read.** A byte-exact codec for the binary DSON `persist.*.json` saves: decode, inspect the applied
  mod list, rewrite it (with a backup kept outside the Steam Cloud folder).
- **JSON everywhere.** Every command prints one JSON object; every failure is one envelope with `error`, `fix` and
  `next`, and stable exit codes. Built for scripts and agents.

![A campaign loading the Old Road through the forge's mod profile with 200 mods enabled; the game runs past campaign load with no assert and no crash](docs/presentation/screenshot-ingame.jpg)
<sub>A campaign started through the generated `-mod_profile` with 200 mods (Workshop, local and Vortex). Before the
validator this load crashed in roster setup; after it, no assert and no crash.</sub>

## A two-minute tour

`doctor` finds the game, the Workshop folder, Vortex staging and the save slots; `plan` is a dry run of the whole
loadout. Nothing is written until `apply`.

![Terminal: ddforge doctor reports 137 local and 90 Workshop mods, 18 without loadable files, the generated patch and repair mods, three save slots in DSON and JSON format, the game's localization and Workshop tools present and no problems; ddforge plan reports 225 installed, 198 enabled, 9 duplicates dropped, 30 files merged, 573 whole-file overrides, 1137 files repaired and 12 broken references removed](docs/presentation/screenshot-doctor-plan.png)

`validate` explains every fix it makes, naming the mod it came from. Each of these crashed or asserted the game on
a real 225-mod install:

![Terminal: ddforge validate lists the campaign DLC features and one finding per kind: a loot table dropping a Crimson Court item the campaign lacks, a damage-over-time entry naming an undefined effect, a trinket naming an undefined buff, and a plot quest set in a dungeon the campaign does not have, each marked fixed](docs/presentation/screenshot-validate.png)

Making content starts from something that already works in the game:

![Terminal: ddforge new-hero crusader templar copies 135 files, creates four class camping skills, writes 175 strings and compiles templarclass_english.loc2 with the game's localization tool, then lists the next steps](docs/presentation/screenshot-new-hero.png)

An AI repaint of the Vestal: the paintover (left) goes through img2img (middle) and is baked back onto
the skin's textures, which the game's own rig then draws (right) in every frame of the animation:

![Three panels: the vanilla Vestal posed by the forge, the same pose repainted by an image model in blue robes with silver armour, and the baked skin rendered through the game's skeleton matching the repaint](docs/presentation/art-pipeline.png)

## Install

```powershell
git clone https://github.com/SenjuWoo/DarkestDungeon-Forge
cd DarkestDungeon-Forge
python ddforge-cli.py doctor
```

Or `pip install .` for a `ddforge` command on PATH. Windows with the Steam version of Darkest Dungeon on the build
that has the official DD1 Mod Manager (`-mod_profile`). The game is found through Steam's library folders; set
`DD_GAME` to point at another install.

Typical loadout:

```powershell
python ddforge-cli.py plan                 # read-only: what would happen
python ddforge-cli.py apply                # build the patch + repair mods, write the profile
python ddforge-cli.py launch               # start the game with that profile
```

The profile goes to `Documents\ddforge\all_mods.mod_profile.json` unless `--profile` says otherwise. Settings come
from an ini passed with `--config` (template: `DEFAULT_CONFIG` in [engine.py](src/ddforge/engine.py)): exclude mods,
force a priority order, choose the DLC features to validate against (`dlc_features = auto` uses the ones every one
of your campaigns has).

## Commands

| Command | What it does |
|---|---|
| `doctor` | game, Workshop, Vortex and save locations; mod counts; generated mods; official tools |
| `plan` | dry run: load order, duplicates, merges, overrides, broken references, DLC needs |
| `apply` | build `zz_EnableAllMods_Patch` / `zz_EnableAllMods_Repaired` and the `-mod_profile` file |
| `launch` | start the game with a profile (`--profile`, `--slot`) |
| `mods` | installed mods with source, kind and file counts |
| `conflicts` | files several enabled mods replace, and how each is resolved |
| `validate` | dangling buff, effect, item and plot-quest references in the effective file set |
| `merge` | merge one game file from several versions, low to high priority |
| `save` | `info` · `decode <file>` · `mods <slot>` · `set-mods <slot> <profile.json>` |
| `loc2` | `decode <file.loc2>` · `build <mod>` (game's compiler) · `compile <xml...> -o out` |
| `new-mod` | scaffold a mod folder: `project.xml`, preview icon, localization template |
| `new-hero` | clone a vanilla hero class into a new class mod |
| `new-skin` | new skin mod for a hero (free letter), a monster or a dungeon; optional recolor |
| `new-monster` | clone a monster with its AI brains and strings; optional dungeon spawns |
| `art` | `info` · `render` · `unpack` · `pack` · `recolor` · `check` · `examples` · `paintover` · `bake` (Pillow) |
| `audio` | `events [words]` · `render <event> -o x.wav` · `replace <event> <x.wav> --mod <dir>` · `remaps` |
| `timescript` | combat timescript positions the game never uses, which misplace fighters |
| `upload` | publish through the game's own `steam_workshop_upload.exe` (needs `--yes`) |
| `capabilities` | the list above, as JSON |

Exit codes: 0 ok, 1 failed, 2 usage, 3 game or file not found. Output is pretty at a terminal and compact in a pipe;
listings stay under 8 KB unless `--full`.

## How it works

```mermaid
flowchart LR
    A[Workshop mods] --> S[scan + classify]
    B[mods folder<br/>local / Vortex] --> S
    S --> D[duplicates<br/>dropped]
    S --> R[mis-packaged<br/>repaired]
    S --> M[shared files<br/>merged]
    G[game + DLC files] --> V
    D --> V[effective file set<br/>validated]
    R --> V
    M --> V
    V --> P[zz_EnableAllMods_Patch<br/>zz_EnableAllMods_Repaired]
    V --> F[-mod_profile JSON]
    F --> X[Darkest.exe]
    P --> X
```

What the game does, as measured on the live build (details in [STATE.md](STATE.md)):

- `Darkest.exe -mod_profile "<file>"` with `{"version":1,"mods":[{"name","source"}]}` enables that loadout when a
  campaign loads or is created. The first entry has the highest priority.
- Two mods shipping the same path: the higher one replaces the whole file. That is why the patch merges JSON,
  `.loc2` and `effects`/`colours` files instead of letting one mod erase another.
- A loot entry for an item no loaded file defines crashes in town; a quirk or trinket naming a missing buff asserts;
  a plot quest in a dungeon the campaign lacks (a DLC turned off) destroys the campaign during load.
- Asserts show on screen only, never in `app.log`. Crash triage: `%LOCALAPPDATA%\CrashDumps\Darkest.exe.*.dmp`
  plus `_windows/win64/app.log`.

## For AI agents

Point an agent at this folder and tell it: **"Read AGENTS.md and use this forge for my Darkest Dungeon mod."**
[AGENTS.md](AGENTS.md) is the contract (under 6 KB), `CLAUDE.md` points at it, and
[skills/darkestdungeon-forge](skills/darkestdungeon-forge/SKILL.md) is a drop-in skill. Start with `doctor`, then
`plan`; read `validate` before blaming a mod; never write into another mod's folder.

## Status and limits

Version 0.4, early. Verified live: the enable-all path with 200 mods, merging, validation, saves, `.loc2` decode and
compile, `loc2 build`, a cloned class loading in game, and the art pipeline offline (render, round trips, an AI
repaint baked and rendered through the rig). Sound replacement is verified in the game's
FMOD runtime, offline. Not yet verified in game: a replaced sound, a new skin or monster made with the art
commands, a cloned class in combat, and `upload`. The forge edits textures, not skeletons: a new silhouette or a
new animation still needs Spine.
Scores and evidence: [QUALITY.md](QUALITY.md).

The forge ships no game files. Generated patch mods are built on your machine from your own install.

## Credits

Darkest Dungeon is made by Red Hook Studios; the forge uses the game's own `localization.exe` and
`steam_workshop_upload.exe` where they exist. Mod names in the screenshots belong to their authors and appear only as
real validator output.

Licence: [MIT](LICENSE). Author: SenjuWoo.
