# Art: skins, monsters, environments

The art commands read Darkest Dungeon's Spine 2.1 rigs directly, so you (or an agent) can see a skin,
repaint it and check it without launching the game. They need Pillow: `python -m pip install pillow`.
Everything else in the forge stays standard-library only.

## Where art lives

| What | Files | Notes |
|---|---|---|
| Hero body (rig) | `heroes/<c>/anim/<c>.sprite.<anim>.skel` + `.atlas` | one per class and animation, shared by every skin |
| Hero skin | `heroes/<c>/<c>_<X>/anim/<c>.sprite.<anim>.png`, `<c>_portrait_roster.png` | `X` is one letter; the game finds new letters by itself |
| Hero effects | `heroes/<c>/fx/*.skel/.atlas/.png` | skill effects, one rig each |
| Monster | `monsters/<m>/anim/*.skel/.atlas/.png` | rig and texture together; `<m>_A`, `_B`... hold stats only |
| Monster AI | `raid/ai/<name>.monster_brains.json` | any file name; `monster_brain: .id` in the info file names it |
| Spawns | `dungeons/<d>/<d>.<level>.mash.darkest` | `hall:`/`room:`/`boss:` lines; Enable All Mods merges these across mods |
| Environment | `dungeons/<d>/<d>.*.png` | background layers drawn at their own pixel size |

A texture fits a rig when its aspect ratio matches the atlas page size (2x or 4x for HD is fine). A
texture drawn for another body renders smeared, which is why skins must be painted on the rig the
game will load.

## Look first

```
ddforge art examples                       # what installed mods already do, by kind
ddforge art examples hero-skins vestal     # kinds: hero-skins bodies new-classes monster-skins
                                           #        new-monsters environments ui
ddforge art info vestal                    # animations, regions, page sizes, skins found
ddforge art render vestal --skin all --anim idle -o vestal_skins.png
ddforge art render vestal --skin A --anim all -o vestal_A.png
ddforge art render vestal --skin O --anim walk --frames 12 -o walk.gif
ddforge art render cultist_brawler --anim all -o brawler.png
```

`--skin` takes a letter, `all`, or a skin folder; `--mod <folder>` (repeatable) searches a mod
before the game. Skins that installed mods add are found automatically.

## Make a skin

```
ddforge new-skin vestal --title "Vestal Blue Robe"           # copies skin A to the first free letter
ddforge new-skin vestal --from O --letter W                  # start from an installed mod's skin
ddforge new-skin cultist_brawler --title "Brawler Green"     # monster: replaces its textures
ddforge new-skin crypts --title "Darker Crypts" --val 0.8    # dungeon background layers
```

`--hue/--sat/--val` recolor while copying (`--band 300,40` limits the change to those hues; portraits are
left alone unless `--portraits`). The mod gets a `project.xml` and a 512 px preview icon rendered from
the new skin. Then change the art one of three ways, and check it:

### 1. Recolor (exact, instant)

```
ddforge art recolor "<mod>/heroes/vestal/vestal_E" --hue 200 --band 15,50 --sat 1.2
```

All animations shift the same way, so the skin stays consistent.

### 2. AI repaint of the posed character (best quality)

The paintover renders the character in a pose at texture resolution; you repaint that image; the bake
maps every repainted pixel back onto the texture through the same triangles the game draws.

```
ddforge art paintover vestal --skin "<mod>/heroes/vestal/vestal_E" --anim all -o work
# repaint work/<anim>/paintover.png for each animation -> painted/<anim>.png
ddforge art bake work painted -o "<mod>/heroes/vestal/vestal_E/anim" --propagate
```

With [Comfy Forge](https://github.com/SenjuWoo/comfy-forge) (or any img2img tool), keep the size and use the mask so
only the character is repainted (`art paintover` prints each paintover's `size`; pass it on, e.g. 640 x 1024):

```
image-stack.ps1 generate -InitImage work\idle\paintover.png -Mask work\idle\paintover_mask.png `
  -Width <size[0]> -Height <size[1]> -Creativity 0.45 -Seed 1234 `
  -Prompt "darkest dungeon art style, gothic hand-inked illustration, <what changes>, heavy black ink outlines, grim muted palette, full body, plain grey background"
```

- Use the same prompt and seed for every animation so the skin stays consistent.
- Creativity 0.3 to 0.5 keeps the pose; higher drifts off the rig.
- The bake is a delta bake: texels the painter left alone stay bit-exact. Alpha always stays the
  original, so the silhouette cannot change (change shapes with the parts route or a new rig).
- Texels hidden in that pose keep their old paint. Paint another moment (`--time 0.5`) and bake into the
  same folder; bakes accumulate. Tinted and additive slots (glows) are skipped and reported.
- `--propagate` copies repainted parts into other animations where the original part is the same
  picture.

### 3. Paint by parts

```
ddforge art unpack vestal --skin "<skin folder>" --anim all -o parts     # upright PNG per part
cp -r parts parts_orig
# edit parts/<anim>/*.png (keep the canvas size, or its aspect ratio)
ddforge art pack parts -o "<skin folder>/anim" --sync --alpha-from parts_orig
```

`--sync` copies an edited part to its identical twins in other animations (`parts_index.json`);
`--alpha-from` puts the original alpha back on parts an AI returned opaque.

### Check

```
ddforge art check "<mod>"
```

This checks every texture against the rig it will meet: its own, else the game's, else the installed
mod that adds the class. It also checks that rigs parse, parts are not empty, environment layers keep
their size, and that the mod has `project.xml` and a compiled `.loc2`. Then `ddforge plan` shows the whole loadout and
`ddforge apply` (or a launch through Enable All Mods) loads it.

## New monster

```
ddforge new-monster cultist_brawler cult_bruiser --name "Cult Bruiser" --dungeon crypts --levels 1,3,5
```

This clones the monster (rig, variants, effects, AI brains renamed to the new ids) and its name strings, and builds the
`.loc2`. It also adds `hall:`/`room:` spawn lines to the dungeon's encounter tables. Then:

- stats and skills: `monsters/cult_bruiser/cult_bruiser_A/cult_bruiser_A.info.darkest`;
- behaviour: `raid/ai/cult_bruiser.monster_brains.json`;
- look: `ddforge art paintover cult_bruiser --mod <mod> --anim all -o work`, repaint, then
  `ddforge art bake work painted -o <mod>/monsters/cult_bruiser/anim --propagate --mod <mod>`.

## New hero class

`ddforge new-hero crusader paladin` clones a class with skills, upgrades, camping skills, icons and
strings. Its art is a copy of the base class; give it a look with the paintover or parts route on
`paladin` (pass `--mod <mod>`).
