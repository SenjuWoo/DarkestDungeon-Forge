"""Sound replacement on a synthetic bank (no game), and end to end in the game's own FMOD runtime where the
game is installed."""
import array
import json
import math
import os
import struct
import uuid
import wave

import pytest

from ddforge import audio, paths, timescript

EVENT, TIMELINE, HIT, TAIL, W0, W1, W2 = (uuid.uuid5(uuid.NAMESPACE_URL, n) for n in "abcdefg")


def g4(u):
    """A version-4 GUID, the kind FMOD Studio writes."""
    return uuid.UUID(bytes=u.bytes, version=4).bytes_le


def chunk(cid, body):
    return cid.encode() + struct.pack("<I", len(body)) + body + b"\0" * (len(body) & 1)


def lst(kind, *chunks):
    return chunk("LIST", kind.encode() + b"".join(chunks))


def make_bank(names=("crit", "tail", "other")):
    """One event -> timeline -> two instruments (samples 0 and 1); sample 2 belongs to something else."""
    pcm = {i: (b"\1\0" * 480 * (i + 1), 1, 48000) for i in range(3)}
    table = b"".join(struct.pack("<I", 12 + sum(len(n) + 1 for n in names[:i])) for i in range(3))
    table += b"".join(n.encode() + b"\0" for n in names)
    fsb = audio.build_fsb({"samples": [{"loop": False}] * 3, "nametable": table}, pcm, b"I" * 16)
    wav = [chunk("WAV ", g4(w) + struct.pack("<4H2H", 12, 0, 0, i, 0, 0)[:14]) for i, w in enumerate((W0, W1, W2))]
    owned = sorted([g4(EVENT), g4(TIMELINE), g4(HIT), g4(TAIL)])
    head = lst("PROJ",
               lst("EVTS", lst("EVNT", chunk("EVTB", g4(EVENT) + g4(TIMELINE)))),
               lst("TLNS", lst("TMLN", chunk("TLNB", g4(TIMELINE) + g4(HIT) + g4(TAIL)))),
               lst("WAIS", lst("WAIT", chunk("WAIB", g4(HIT) + g4(W0))), lst("WAIT", chunk("WAIB", g4(TAIL) + g4(W1)))),
               lst("WAVS", *wav),
               chunk("HASH", b"\x14\0\0\0" + b"".join(g + struct.pack("<I", i) for i, g in enumerate(owned))),
               chunk("SNDH", struct.pack("<3I", 0x80003, 0, 0)))
    body = b"FEV " + head
    pad = -(len(body) + 8 + 8) % 32
    at = 8 + len(body) + 8 + pad
    body = body.replace(struct.pack("<3I", 0x80003, 0, 0), struct.pack("<3I", 0x80003, at, len(fsb)))
    body += b"SND " + struct.pack("<I", pad + len(fsb)) + b"\0" * pad + fsb
    return b"RIFF" + struct.pack("<I", len(body)) + body


def text(u):
    return "{%s}" % uuid.UUID(bytes_le=g4(u))


def test_event_reaches_only_its_own_samples_layer_by_layer():
    bank = audio.Bank(make_bank())
    assert bank.samples_of(text(EVENT)) == {"layers": [[(0, 0)], [(0, 1)]], "nested_events": 0}
    with pytest.raises(audio.AudioError):
        bank.samples_of("{%s}" % uuid.uuid4())


def test_clone_gets_fresh_guids_and_the_new_sound():
    src = make_bank()
    bank = audio.Bank(src)
    orig = audio.parse_fsb(src[bank.blocks[0][0]:])
    assert [s["name"] for s in orig["samples"]] == ["crit", "tail", "other"]
    new = b"\5\0" * 700
    data, mapping = bank.clone([audio.build_fsb(orig, {0: (new, 1, 48000)}, b"N" * 16)], [text(EVENT)], "mod")
    clone = audio.Bank(data)
    # A GUID left over from vanilla makes FMOD play the vanilla sound (or refuse the bank).
    assert not any(g in data for g in bank.objects)
    assert clone.samples_of(mapping[text(EVENT)])["layers"] == [[(0, 0)], [(0, 1)]]
    off, size = clone.blocks[0]
    assert off % 32 == 0 and off + size == len(data) == struct.unpack_from("<I", data, 4)[0] + 8
    fsb = audio.parse_fsb(data[off:])
    assert [s["frames"] for s in fsb["samples"]] == [700, 32, 32] and new in data[off:]
    o, s = clone.hash
    rows = [data[i:i + 16] for i in range(o + 12, o + 8 + s, 20)]
    assert rows == sorted(rows)


def test_remaps_name_the_events_mods_fight_over(tmp_path):
    def mod(name, *rows):
        (tmp_path / name / "audio").mkdir(parents=True)
        (tmp_path / name / "audio" / f"{name}.campaign.guid_overrides.json").write_text(json.dumps(
            {"event_guid_overrides": [{"event_id": e, "guid_override": g} for e, g in rows]}))
        return name, tmp_path / name
    r = audio.remaps([mod("a", ("event:/x", "{1}"), ("event:/y", "{1}")), mod("b", ("event:/x", "{2}"), ("event:/y", "{1}"))])
    assert [c["event"] for c in r["clashes"]] == ["event:/x"] and r["events"] == ["event:/x", "event:/y"]


def test_timescript_flags_positions_vanilla_never_uses(tmp_path):
    game = tmp_path / "game" / "scripts" / "timescript"
    game.mkdir(parents=True)
    line = 'tween: target1_area_pos,x .start 0.1 .duration 0.2 .expr "{}"\n'
    (game / "melee.times").write_text(line.format("centre - (offset * 0.3) - skill_area_pos_offset_x"))
    mod = tmp_path / "mod.times"
    mod.write_text(line.format("centre - (offset * 1.25) - skill_area_pos_offset_x"))
    assert timescript.check(tmp_path / "game", mod)["ok"]
    mod.write_text(line.format("centre - offset * hit"))
    assert timescript.check(tmp_path / "game", mod)["unproven_positions"][0]["expr"] == "centre - offset * hit"


def _tone_share(path, freq):
    data, ch, rate = audio.read_wav(path)
    x = array.array("h", data)[::ch]

    def power(f):
        c, a, b = 2 * math.cos(2 * math.pi * f / rate), 0.0, 0.0
        for v in x:
            a, b = v + c * a - b, a
        return math.sqrt(max(a * a + b * b - c * a * b, 0))
    return power(freq) / (sum(power(f) for f in (300, 700, freq, 2100, 3500)) + 1e-9)


def _game():
    try:
        return paths.discover().game if os.name == "nt" else None
    except Exception:  # no Steam or no game on this machine
        return None


@pytest.mark.skipif(not (_game() and (_game() / "_windows/win64/fmodstudio.dll").is_file()), reason="needs the installed game")
def test_replaced_event_plays_the_new_sound_in_the_games_fmod(tmp_path):
    tone = array.array("h", (int(12000 * math.sin(2 * math.pi * 1234 * i / 48000)) for i in range(48000)))
    with wave.open(str(tmp_path / "tone.wav"), "wb") as w:
        w.setparams((1, 2, 48000, 0, "NONE", ""))
        w.writeframes(tone.tobytes())
    event = "event:/char/ally/vestal_judgement"
    audio.render(_game(), event, tmp_path / "before.wav")
    r = audio.replace(_game(), event, tmp_path / "tone.wav", tmp_path / "Mod")
    assert r["ok"] and r["samples_replaced"] == ["char_al_vst_judgement"]
    audio.render(_game(), event, tmp_path / "after.wav", tmp_path / "Mod")
    assert _tone_share(tmp_path / "before.wav", 1234) < 0.5 < 0.95 < _tone_share(tmp_path / "after.wav", 1234)
