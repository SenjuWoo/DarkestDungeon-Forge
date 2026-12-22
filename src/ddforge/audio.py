"""Game audio without FMOD Studio: list and render events, replace one with a WAV, find remap clashes.

A mod can only add banks (`audio/<name>.<stage>.load_order.json`) and point event ids at other GUIDs
(`audio/<name>.<stage>.guid_overrides.json`). So a replacement is the vanilla bank cloned under fresh
GUIDs with a PCM16 sample block, plus one remap. Everything is checked in the game's own FMOD runtime
(`fmod.dll`/`fmodstudio.dll` through ctypes, offline output, no audio device, no game launch).

Bank layout (RIFF `FEV `): `SNDH` = u32 flags, then u32 offset + u32 size per sample block; each block is
an FSB5 inside a `SND ` chunk, 32-byte aligned. `WAV ` = object GUID, u16 flags, u16 block, u16 pad,
u16 sample index. `HASH` = (GUID, u32) rows sorted by GUID bytes.
"""
from __future__ import annotations

import array
import ctypes
import json
import math
import os
import re
import struct
import sys
import tempfile
import uuid
import wave
from pathlib import Path

NOSOUND_NRT, WAVWRITER_NRT = 4, 5
# Objects a bank defines. FMOD resolves by GUID across every loaded bank, so a clone that kept one of
# these would play the vanilla sound. Parameters (PRMB) keep theirs: the game drives them.
OWNED = {"EVTB", "TLNB", "WAIB", "MUIB", "EVIB", "WAV ", "PMLB", "MODB", "IBSB", "GBSB", "MBSB", "BEFB", "SEFB",
         "CTRL", "CURV", "MAP "}
FREQ = {8000: 1, 11000: 2, 11025: 3, 16000: 4, 22050: 5, 24000: 6, 32000: 7, 44100: 8, 48000: 9}
NS = uuid.UUID("2f0c6f0e-7f0b-4d0e-9d55-6b1f6c1a90dd")
STAGES = ("campaign", "raid", "heroes", "dungeon", "town", "narration", "app", "system")  # audio/base.*.load_order.json


class AudioError(ValueError):
    def __init__(self, msg: str, fix: str = ""):
        super().__init__(msg)
        self.fix = fix


# ---- the game's FMOD runtime ---------------------------------------------------

class _GUID(ctypes.Structure):
    _fields_ = [("raw", ctypes.c_ubyte * 16)]

    def text(self) -> str:
        return "{%s}" % uuid.UUID(bytes_le=bytes(self.raw))


def guid_bytes(text: str) -> bytes:
    return uuid.UUID(text.strip("{}")).bytes_le


class Studio:
    """One offline FMOD Studio system. `wav` records everything played; None renders to nowhere."""

    def __init__(self, game: Path, wav: Path | None = None, rate: int = 48000):
        win = Path(game) / "_windows" / "win64"
        if os.name != "nt" or not (win / "fmodstudio.dll").is_file():
            raise AudioError(f"the game's FMOD runtime is not usable here ({win / 'fmodstudio.dll'})",
                             "run on Windows with the game installed (DD_GAME)")
        self._dir = os.add_dll_directory(str(win))
        self.core, self.dll = ctypes.CDLL(str(win / "fmod.dll")), ctypes.CDLL(str(win / "fmodstudio.dll"))
        self.game, self.rate, self.sys = Path(game), rate, ctypes.c_void_p()
        # The header version has to match the runtime: ask a throwaway core system for it.
        probe, ver, build = ctypes.c_void_p(), ctypes.c_uint(0x00020300), ctypes.c_uint()
        self._ck(self.core.FMOD_System_Create(ctypes.byref(probe), ver), "core create")
        self.core.FMOD_System_GetVersion(probe, ctypes.byref(ver), ctypes.byref(build))
        self.core.FMOD_System_Release(probe)
        self._ck(self.dll.FMOD_Studio_System_Create(ctypes.byref(self.sys), ver), "studio create")
        core = ctypes.c_void_p()
        self._ck(self.dll.FMOD_Studio_System_GetCoreSystem(self.sys, ctypes.byref(core)), "core system")
        self._ck(self.core.FMOD_System_SetOutput(core, WAVWRITER_NRT if wav else NOSOUND_NRT), "output")
        self._ck(self.core.FMOD_System_SetSoftwareFormat(core, rate, 3, 0), "format")  # 3 = stereo
        self._ck(self.dll.FMOD_Studio_System_Initialize(self.sys, 64, 4, 0, str(wav).encode() if wav else None), "init")
        block, count = ctypes.c_uint(), ctypes.c_int()
        self._ck(self.core.FMOD_System_GetDSPBufferSize(core, ctypes.byref(block), ctypes.byref(count)), "buffer size")
        self.block = block.value

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        if self.sys:
            self.dll.FMOD_Studio_System_Release(self.sys)
            self.sys = None

    @staticmethod
    def _ck(result: int, what: str) -> None:
        if result:
            raise AudioError(f"FMOD {what}: result {result}" + (" (an event GUID is already loaded)" if result == 70 else ""))

    def load(self, path: Path, samples: bool = False):
        bank = ctypes.c_void_p()
        self._ck(self.dll.FMOD_Studio_System_LoadBankFile(self.sys, str(path).encode("utf-8"), 0, ctypes.byref(bank)),
                 f"load {path.name}")
        if samples:
            self._ck(self.dll.FMOD_Studio_Bank_LoadSampleData(bank), "sample data")
            self._ck(self.dll.FMOD_Studio_System_FlushSampleLoading(self.sys), "flush")
        return bank

    def load_masters(self) -> None:
        for p in sorted((self.game / "audio" / "master_banks").glob("*.bank"), key=lambda p: "strings" not in p.name):
            self.load(p)

    def bank_id(self, bank) -> str:
        g = _GUID()
        self._ck(self.dll.FMOD_Studio_Bank_GetID(bank, ctypes.byref(g)), "bank id")
        return g.text()

    def events(self, bank) -> list[dict]:
        n = ctypes.c_int()
        self._ck(self.dll.FMOD_Studio_Bank_GetEventCount(bank, ctypes.byref(n)), "event count")
        arr = (ctypes.c_void_p * max(n.value, 1))()
        self._ck(self.dll.FMOD_Studio_Bank_GetEventList(bank, arr, n.value, ctypes.byref(n)), "event list")
        out = []
        for i in range(n.value):
            d, g, ms, buf, used = ctypes.c_void_p(arr[i]), _GUID(), ctypes.c_int(), ctypes.create_string_buffer(512), ctypes.c_int()
            self.dll.FMOD_Studio_EventDescription_GetID(d, ctypes.byref(g))
            self.dll.FMOD_Studio_EventDescription_GetLength(d, ctypes.byref(ms))
            self.dll.FMOD_Studio_EventDescription_GetPath(d, buf, 512, ctypes.byref(used))
            out.append({"event": buf.value.decode("utf-8", "replace"), "guid": g.text(), "ms": ms.value})
        return out

    def play(self, guid: str, seconds: float) -> None:
        desc, inst = ctypes.c_void_p(), ctypes.c_void_p()
        g = _GUID.from_buffer_copy(guid_bytes(guid))
        self._ck(self.dll.FMOD_Studio_System_GetEventByID(self.sys, ctypes.byref(g), ctypes.byref(desc)), f"event {guid}")
        self._ck(self.dll.FMOD_Studio_EventDescription_CreateInstance(desc, ctypes.byref(inst)), "instance")
        self._ck(self.dll.FMOD_Studio_EventInstance_Start(inst), "start")
        self._ck(self.dll.FMOD_Studio_System_FlushSampleLoading(self.sys), "flush")
        for _ in range(int(seconds * self.rate / self.block) + 1):
            self._ck(self.dll.FMOD_Studio_System_Update(self.sys), "update")


# ---- bank and FSB5 bytes -------------------------------------------------------

def riff(data: bytes, start: int = 12, end: int | None = None, path: str = "", up: int = -1,
         out: list | None = None) -> list[tuple[str, int, int, int]]:
    """Flat (path, offset, size, index of the enclosing LIST or -1) for every chunk."""
    out = [] if out is None else out
    end = len(data) if end is None else end
    pos = start
    while pos + 8 <= end:
        cid, size = data[pos:pos + 4].decode("latin1"), struct.unpack_from("<I", data, pos + 4)[0]
        if pos + 8 + size > len(data):
            raise AudioError("damaged bank: a chunk runs past the end of the file")
        if cid == "LIST":
            kind = data[pos + 8:pos + 12].decode("latin1")
            out.append((f"{path}/LIST:{kind}", pos, size, up))
            riff(data, pos + 12, pos + 8 + size, f"{path}/{kind}", len(out) - 1, out)
        else:
            out.append((f"{path}/{cid}", pos, size, up))
        pos += 8 + size + (size & 1)
    return out


def parse_fsb(b: bytes) -> dict:
    if b[:4] != b"FSB5":
        raise AudioError("sample block is not FSB5")
    ver, n, heads, names, _data, mode = struct.unpack_from("<6I", b, 4)
    base = 60 if ver == 1 else 64
    pos, samples = base, []
    for _ in range(n):
        raw = struct.unpack_from("<Q", b, pos)[0]
        pos += 8
        more, loop = raw & 1, False
        while more:
            c = struct.unpack_from("<I", b, pos)[0]
            more, size, kind = c & 1, (c >> 1) & 0xFFFFFF, (c >> 25) & 0x7F
            loop = loop or kind == 3
            pos += 4 + size
        samples.append({"loop": loop, "frames": (raw >> 34) & 0x3FFFFFFF})
    if pos != base + heads:
        raise AudioError("FSB5 sample headers do not add up")
    table = b[pos:pos + names]
    for i, s in enumerate(samples):
        o = struct.unpack_from("<I", table, 4 * i)[0] if names else 0
        s["name"] = table[o:table.index(b"\0", o)].decode("latin1") if names else f"sample_{i}"
    return {"samples": samples, "nametable": table, "mode": mode}


def build_fsb(orig: dict, pcm: dict[int, tuple[bytes, int, int]], identity: bytes) -> bytes:
    """PCM16 FSB5 with the original's sample count, order and names. pcm = {index: (bytes, channels, rate)};
    every other sample becomes a 32-frame silent stub (its event is never played from the clone)."""
    heads, data = bytearray(), bytearray()
    for i, s in enumerate(orig["samples"]):
        body, ch, rate = pcm.get(i, (b"\0" * 64, 1, 48000))
        frames = len(body) // (2 * ch)
        heads += struct.pack("<Q", int(s["loop"]) | (FREQ[rate] << 1) | ((ch - 1) << 5) | ((len(data) // 32) << 7) | (frames << 34))
        if s["loop"]:
            heads += struct.pack("<III", (8 << 1) | (3 << 25), 0, frames - 1)
        data += body + b"\0" * (-len(body) % 32)
    names = orig["nametable"]
    names += b"\0" * (-(60 + len(heads) + len(names)) % 32)
    # 16 reserved bytes stay zero (garbage there decodes as noise), then the block's own identity.
    return (b"FSB5" + struct.pack("<6I", 1, len(orig["samples"]), len(heads), len(names), len(data), 2)
            + b"\0" * 16 + identity + bytes(heads) + names + bytes(data))


def _random_guid(g: bytes) -> bool:
    return len(g) == 16 and g[7] >> 4 == 4 and g[8] >> 6 == 2


class Bank:
    def __init__(self, data: bytes):
        self.data, self.tree = data, riff(data)
        at = {p: (o, s) for p, o, s, _ in self.tree}
        if "/PROJ/SNDH" not in at or "/SND " not in at:
            raise AudioError("this bank holds no samples")
        self.sndh, size = at["/PROJ/SNDH"]
        words = struct.unpack_from(f"<{size // 4}I", data, self.sndh + 8)
        self.flags, self.blocks = words[0], list(zip(words[1::2], words[2::2]))
        self.hash = at.get("/PROJ/HASH")
        self.head_end = next(o for p, o, _, _ in self.tree if p == "/SND ")
        # object GUID -> (kind, start, end of the bytes that belong to it)
        self.objects: dict[bytes, tuple[str, int, int]] = {}
        for p, o, s, up in self.tree:
            kind = p.rsplit("/", 1)[1]
            g = data[o + 8:o + 24]
            if kind in OWNED and _random_guid(g):
                if kind in ("WAV ", "CTRL", "CURV", "MAP "):
                    self.objects[g] = (kind, o, o + 8 + s)
                else:
                    _, lo, ls, _ = self.tree[up]
                    self.objects[g] = (kind, lo, lo + 8 + ls)

    def samples_of(self, event_guid: str) -> dict:
        """The samples an event reaches. `layers`: one list of (block, index) per instrument on its
        timeline; a layer with several samples is a playlist that picks one of them."""
        start = guid_bytes(event_guid)
        if start not in self.objects:
            raise AudioError(f"event {event_guid} is not defined in this bank")
        seen, nested, layers = {start}, 0, []

        def walk(g: bytes, layer: list | None) -> None:
            nonlocal nested
            kind, a, b = self.objects[g]
            if kind == "WAV ":
                _flags, block, _pad, index = struct.unpack_from("<4H", self.data, a + 24)
                if layer is None:
                    layers.append(layer := [])
                layer.append((block, index))
                return
            nested += kind == "EVIB"
            body = self.data[a:b]
            for _, o in sorted((body.find(o), o) for o, (k, _, _) in self.objects.items()
                               if k in ("EVTB", "TLNB", "WAIB", "MUIB", "EVIB", "WAV ", "PMLB") and o not in seen and o in body):
                if o in seen:
                    continue
                seen.add(o)
                if layer is None and self.objects[o][0] in ("WAIB", "MUIB"):
                    layers.append([])
                    walk(o, layers[-1])
                else:
                    walk(o, layer)

        walk(start, None)
        return {"layers": [x for x in layers if x], "nested_events": nested}

    def clone(self, fsbs: list[bytes], known: list[str], salt: str) -> tuple[bytes, dict[str, str]]:
        """The bank with new sample blocks and a fresh GUID on every object it defines."""
        head, mapping = bytearray(self.data[:self.head_end]), {}
        for g in dict.fromkeys([guid_bytes(k) for k in known] + list(self.objects)):
            new = uuid.UUID(bytes=uuid.uuid5(NS, salt + g.hex()).bytes, version=4)  # v4 like Studio's own
            if g not in head:
                raise AudioError(f"GUID {uuid.UUID(bytes_le=g)} not found in the bank")
            head = head.replace(g, new.bytes_le)
            mapping["{%s}" % uuid.UUID(bytes_le=g)] = "{%s}" % new
        if self.hash:
            o, s = self.hash
            body = bytes(head[o + 12:o + 8 + s])
            head[o + 12:o + 8 + s] = b"".join(sorted(body[i:i + 20] for i in range(0, len(body), 20)))
        out, words = bytearray(head), [self.flags]
        for fsb in fsbs:
            pad = -(len(out) + 8) % 32
            out += b"SND " + struct.pack("<I", pad + len(fsb)) + b"\0" * pad
            words += [len(out), len(fsb)]
            out += fsb
        struct.pack_into(f"<{len(words)}I", out, self.sndh + 8, *words)
        struct.pack_into("<I", out, 4, len(out) - 8)
        return bytes(out), mapping


# ---- WAV in and out ------------------------------------------------------------

def read_wav(path: Path) -> tuple[bytes, int, int]:
    fix = f'ffmpeg -i "{path}" -ac 2 -ar 48000 -c:a pcm_s16le out.wav'
    try:
        with wave.open(str(path), "rb") as w:
            if w.getsampwidth() != 2 or w.getnchannels() > 2 or w.getframerate() not in FREQ:
                raise AudioError(f"{path.name}: needs 16-bit PCM, mono or stereo, at one of {sorted(FREQ)} Hz "
                                 f"(it is {8 * w.getsampwidth()}-bit, {w.getnchannels()} ch, {w.getframerate()} Hz)", fix)
            data, ch, rate = w.readframes(w.getnframes()), w.getnchannels(), w.getframerate()
    except (wave.Error, EOFError) as e:
        raise AudioError(f"{path.name}: not a PCM WAV ({e})", fix) from e
    if len(data) < 64:
        raise AudioError(f"{path.name}: empty sound")
    return data, ch, rate


def measure(data: bytes, ch: int, rate: int) -> dict:
    """Peak, loudness and audible length: how an agent that cannot listen checks a sound."""
    x = array.array("h", data)
    if sys.byteorder == "big":
        x.byteswap()
    peak = max(map(abs, x), default=0)
    floor = max(peak * 0.01, 8)
    loud = [i for i in range(0, len(x), ch) if abs(x[i]) > floor] or [0]
    db = lambda v: round(20 * math.log10(v / 32768), 1) if v else None
    return {"seconds": round(len(x) / ch / rate, 3), "peak_db": db(peak),
            "rms_db": db(math.sqrt(sum(v * v for v in x) / max(len(x), 1))),
            "sound_from_s": round(loud[0] / ch / rate, 3), "sound_to_s": round(loud[-1] / ch / rate, 3)}


# ---- commands ------------------------------------------------------------------

def _banks(game: Path) -> list[Path]:
    return sorted((game / "audio" / "secondary_banks").glob("*.bank")) + \
        sorted((game / "dlc").glob("*/audio/secondary_banks/*.bank"))


def list_events(game: Path, query: str = "") -> list[dict]:
    """Every vanilla event (base game and DLC) whose id contains all words of query, with its bank."""
    words, rows, seen = query.lower().split(), [], set()
    with Studio(game) as st:
        st.load_masters()
        for path in _banks(game):
            try:
                bank = st.load(path)
            except AudioError:
                continue  # a DLC bank that repeats an already loaded one
            for e in st.events(bank):
                if e["guid"] not in seen and all(w in e["event"].lower() for w in words):
                    seen.add(e["guid"])
                    rows.append({**e, "bank": path.relative_to(game).as_posix()})
    return sorted(rows, key=lambda r: r["event"])


def find_event(game: Path, event: str) -> dict:
    rows = list_events(game, event)
    hit = [r for r in rows if r["event"] == event] or (rows if len(rows) == 1 else [])
    if not hit:
        raise AudioError(f"no single event matches {event!r}" + (f"; close: {', '.join(r['event'] for r in rows[:8])}" if rows else ""),
                         "ddforge audio events <words> lists event ids")
    return hit[0]


def _overrides(folder: Path) -> list[tuple[str, str, str]]:
    """(stage, event id, GUID) of every remap file directly under folder/audio."""
    out = []
    for f in sorted((folder / "audio").glob("*.guid_overrides.json")):
        try:
            rows = json.loads(f.read_text(encoding="utf-8-sig"))["event_guid_overrides"]
            out += [(f.name.split(".")[-3], r["event_id"], r["guid_override"].lower()) for r in rows]
        except (ValueError, KeyError, TypeError, AttributeError, IndexError):
            out.append(("unreadable", f.name, ""))
    return out


def render(game: Path, event: str | dict, out: Path, mod: Path | None = None) -> dict:
    """Play one event offline into a WAV and measure it: vanilla, or what a mod's remap plays instead."""
    e = event if isinstance(event, dict) else find_event(game, event)
    guid, banks = e["guid"], [game / e["bank"]]
    if mod:
        new = [g for _, ev, g in _overrides(mod) if ev == e["event"]]
        if not new:
            raise AudioError(f"{mod.name} does not remap {e['event']}", "ddforge audio remaps lists what installed mods remap")
        guid = new[-1]
        banks += sorted((mod / "audio").rglob("*.bank"))
    out.parent.mkdir(parents=True, exist_ok=True)
    with Studio(game, wav=out) as st:
        st.load_masters()
        ms = e["ms"]
        for b in banks:
            bank = st.load(b, samples=b != banks[0] or not mod)
            ms = next((x["ms"] for x in st.events(bank) if x["guid"] == guid), ms)
        st.play(guid, ms / 1000 + 0.6)
    return {"event": e["event"], "guid": guid, "bank": e["bank"], "event_seconds": ms / 1000, "wav": str(out), **measure(*read_wav(out))}


def replace(game: Path, event: str, sound: Path, mod: Path, stage: str = "campaign", layer: str = "") -> dict:
    """Give a mod its own sound for one vanilla event: clone the bank, swap the sample, remap the event."""
    pcm = read_wav(sound)
    e = find_event(game, event)
    bank = Bank((game / e["bank"]).read_bytes())
    reach = bank.samples_of(e["guid"])
    if not reach["layers"]:
        raise AudioError(f"{e['event']} plays no sample of its own bank ({reach['nested_events']} nested events)",
                         "replace the event it triggers instead (ddforge audio events)")
    fsbs = [parse_fsb(bank.data[o:o + s]) for o, s in bank.blocks]
    # The new sound takes one layer (the longest, or the one that plays sample `layer`); the others go
    # silent, or it would play once per layer.
    names = lambda group: [fsbs[b]["samples"][i]["name"] for b, i in group]
    pick = [group for group in reach["layers"] if layer in names(group)] if layer else reach["layers"]
    if not pick:
        raise AudioError(f"{e['event']} has no layer that plays {layer!r}",
                         "layers: " + " | ".join(", ".join(names(group)) for group in reach["layers"]))
    main = max(pick, key=lambda group: max(fsbs[b]["samples"][i]["frames"] for b, i in group))
    name = re.sub(r"[^a-z0-9_]+", "_", f"{mod.name}_{e['event'].split('/', 1)[1]}".lower()).strip("_")
    salt = name + e["bank"]
    new = [build_fsb(f, {i: pcm for b, i in main if b == n}, uuid.uuid5(NS, f"{salt}{n}").bytes)
           for n, f in enumerate(fsbs)]
    with Studio(game) as st:
        st.load_masters()
        loaded = st.load(game / e["bank"])
        known = [st.bank_id(loaded)] + [x["guid"] for x in st.events(loaded)]
    data, mapping = bank.clone(new, known, salt)
    guid = mapping[e["guid"]]
    folder = mod / "audio" / "secondary_banks"
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"{name}.bank"
    target.write_bytes(data)
    for kind, key, row, same in (
            ("load_order", "load_order", f"secondary_banks/{target.name}", lambda r: r == f"secondary_banks/{target.name}"),
            ("guid_overrides", "event_guid_overrides", {"event_id": e["event"], "guid_override": guid},
             lambda r: r.get("event_id") == e["event"])):
        f = mod / "audio" / f"{re.sub(r'[^a-z0-9_]+', '_', mod.name.lower())}.{stage}.{kind}.json"
        doc = json.loads(f.read_text(encoding="utf-8-sig")) if f.is_file() else {key: []}
        doc[key] = [r for r in doc[key] if not same(r)] + [row]
        f.write_text(json.dumps(doc, indent=4) + "\n", encoding="utf-8")
    with tempfile.TemporaryDirectory(prefix="ddforge-audio-") as td:
        heard = render(game, e, Path(td) / "check.wav", mod)
    want, res = measure(*pcm), {}
    if heard["peak_db"] is None:
        res["problem"] = "the remapped event rendered silent"
    elif want["sound_to_s"] > heard["sound_to_s"] + 0.25:
        res["note"] = (f"the event stops at {heard['sound_to_s']} s and cuts the rest of the {want['sound_to_s']} s sound: "
                       "an event keeps its vanilla length")
    if not (mod / "project.xml").is_file():
        res["next"] = f"no project.xml in {mod}: the game will not list it (ddforge new-mod makes a complete folder)"
    return {"ok": "problem" not in res, "event": e["event"], "stage": stage, "bank": str(target), "bank_bytes": len(data),
            "samples_replaced": names(main),
            "layers_silenced": [n for group in reach["layers"] if group is not main for n in names(group)],
            "input": want, "rendered": {k: heard[k] for k in ("event_seconds", "peak_db", "rms_db", "sound_from_s", "sound_to_s")},
            **res}


def remaps(mod_list, query: str = "") -> dict:
    """Which installed mods point an event at another GUID, and the events several of them claim."""
    by_event: dict[str, list[dict]] = {}
    unreadable = []
    for label, folder in mod_list:
        for stage, ev, guid in _overrides(folder):
            if stage == "unreadable":
                unreadable.append(f"{label}: {ev}")
            elif query.lower() in ev.lower():
                by_event.setdefault(ev, []).append({"mod": label, "stage": stage, "guid": guid})
    clashes = [{"event": ev, "claims": len(c), "different_sounds": len({x["guid"] for x in c}), "mods": sorted({x["mod"] for x in c})}
               for ev, c in by_event.items() if len({x["guid"] for x in c}) > 1]
    return {"events_remapped": len(by_event), "clashes": sorted(clashes, key=lambda c: -c["claims"]),
            "events": sorted(by_event), "unreadable": unreadable}
