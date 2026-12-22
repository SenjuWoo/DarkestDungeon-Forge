# Sound and combat timescripts

Both work without FMOD Studio and without starting the game. Sound commands run the game's own FMOD
runtime (`_windows/win64/fmodstudio.dll`) offline, so they need Windows and the installed game.

## Give an event your own sound

```
ddforge audio events vestal judgement
ddforge audio render event:/char/ally/vestal_judgement -o vanilla.wav
ddforge audio replace event:/char/ally/vestal_judgement new.wav --mod "<your mod>"
ddforge audio render event:/char/ally/vestal_judgement -o mine.wav --mod "<your mod>"
```

- `events` lists id, GUID, length and bank of all vanilla and DLC events. `render` writes what the event
  plays and measures it (peak, RMS, first and last audible moment), so an agent that cannot listen still
  has numbers to compare.
- `replace` takes 16-bit PCM WAV, mono or stereo. It writes `audio/secondary_banks/<name>.bank` and adds the
  mod's `<mod>.<stage>.load_order.json` and `<mod>.<stage>.guid_overrides.json` rows, then renders the
  remapped event to prove the new sound plays.
- The event keeps its vanilla length, volume, pitch variation and effects. A longer sound is cut (the
  result says where); compare the rendered peak with the vanilla one and set the level in the WAV.
- Events with several layers (an impact plus a shared swell) get the sound on the longest layer and the
  others go silent; `--layer <sample name>` picks another. Playlists get the same sound in every slot.
- `--stage` is when the game loads the bank: `campaign` (default), `raid`, `heroes` and the others the
  game's own `audio/*.load_order.json` files use.
- An event that only triggers other events has no sample of its own; replace the one it triggers.

`ddforge audio remaps [words]` lists the events installed mods remap, and the ones several mods point at
different sounds. A shared event such as `event:/general/char/death_enemy` is often remapped to silence by
class mods, so check it before blaming your own bank.

### Why a clone

A mod can only add banks and point event ids at other GUIDs. FMOD resolves every object by GUID across all
loaded banks, so the clone needs new GUIDs on everything it defines (events, timelines, instruments,
waveforms, effects), or it plays the vanilla sample. Parameters keep theirs, because the game drives them.
Loading the same event GUID twice fails with FMOD result 70. The sample names in a bank do not say which
event uses them (`crit_hero` plays `char_share_crit_enemy`), so the forge follows the GUIDs instead.

## Timescripts

`scripts/timescript/*.times` choreograph an attack. A tween on an `area_pos` track with `.expr` places
fighters, and only the expression shapes vanilla uses are known to work: a `hit` term inside one put struck
characters on the attacker's side, with no error in `app.log`; going back to vanilla shapes fixed it.

```
ddforge timescript "<your mod>"
```

lists every position expression whose shape the installed game never uses (numbers and target slots may
differ) next to the shapes it does use. Exit code 1 when it finds one.
