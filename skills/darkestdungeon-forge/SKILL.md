---
name: darkestdungeon-forge
description: Use for any Darkest Dungeon (1) modding task - enabling all mods, mod conflicts or crashes, load order, save files, loc2 localization, new hero classes, Workshop upload.
---

Run `ddforge capabilities` (forge root: `ddforge.cmd`) and follow the forge's `AGENTS.md`.
Start with `ddforge doctor`, then `ddforge plan` before any `apply`. Crash triage: crash dump in
`%LOCALAPPDATA%\CrashDumps` plus `_windows/win64/app.log`; asserts appear on screen only.
