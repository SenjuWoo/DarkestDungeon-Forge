# Darkest Dungeon Forge

Command-line modding toolkit for Darkest Dungeon (1). Python 3.11+, standard library only.

- **Enable all mods**: scans the game's `mods` folder (Nexus/Vortex installs included) and the Steam
  Workshop, drops duplicate copies, repairs mis-packaged mods, merges files several mods replace,
  removes references to things no installed file defines (the usual crash/assert cause), and writes a
  `-mod_profile` file so every campaign loads with every mod on.
- **Saves**: decode, inspect and edit the binary DSON save files (`persist.*.json`), byte-exact.
- **Localization**: decode `.loc2`, build mod string tables with the game's own compiler, or compile
  plain text without it.
- **New content**: scaffold a mod, or clone a vanilla hero class into a new class mod
  (skills, upgrades, camping skills, strings).
- **Workshop**: upload with the game's own uploader.

```
ddforge doctor
ddforge plan
ddforge apply
ddforge new-hero crusader paladin --title "Paladin Class"
ddforge loc2 build "<mod folder>"
ddforge save mods 0
```

All output is JSON. `ddforge capabilities` lists every command.

Licence: MIT. Author: SenjuWoo.
