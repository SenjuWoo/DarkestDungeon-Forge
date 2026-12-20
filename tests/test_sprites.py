"""Skin textures must fit the rig the game loads (Spine atlas page size by aspect ratio)."""
import struct
import zlib

from ddforge import sprites


def png(path, w, h):
    raw = b"".join(b"\x00" + b"\x00\x00\x00\x00" * w for _ in range(h))
    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
                     + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))
    return path


def atlas(path, w, h, page="vestal.sprite.idle.png"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"\n{page}\nsize: {w},{h}\nformat: RGBA8888\nfilter: Linear,Linear\nrepeat: none\n"
                    "part\n  rotate: false\n  xy: 0, 0\n  size: 4, 4\n  orig: 4, 4\n  offset: 0, 0\n  index: -1\n")
    return path


def setup(tmp_path):
    v = {}
    A, P = "heroes/vestal/anim/vestal.sprite.idle.atlas", "vestal.sprite.idle.png"
    v[A] = [(atlas(tmp_path / "base" / A, 40, 4), "base"),            # vanilla rig 40x4
            (atlas(tmp_path / "body" / A, 8, 16), "BodyMod")]          # body replacer rig 8x16
    for skin, owner, size in (("vestal_a", "base", (40, 4)), ("vestal_a", "BodyMod", (32, 64)),
                              ("vestal_o", "SkinO", (40, 4))):
        rel = f"heroes/vestal/{skin}/anim/{P}"
        v.setdefault(rel, []).append((png(tmp_path / owner / rel, *size), owner))
    return v


def test_skin_for_other_rig_gets_rig_owner_texture(tmp_path):
    r = sprites.run(setup(tmp_path))
    o = "heroes/vestal/vestal_o/anim/vestal.sprite.idle.png"
    assert o in r.place and "BodyMod" in str(r.place[o])          # smeared skin O -> body mod's texture
    assert "heroes/vestal/vestal_a/anim/vestal.sprite.idle.png" not in r.place  # 4x texture fits 8x16
    assert [f.file for f in r.findings] == [o]


def test_vanilla_rigs_keeps_game_rig(tmp_path):
    r = sprites.run(setup(tmp_path), {"vestal"})
    assert "heroes/vestal/anim/vestal.sprite.idle.atlas" in r.place          # vanilla atlas back
    a = "heroes/vestal/vestal_a/anim/vestal.sprite.idle.png"
    assert "base" in str(r.place[a])                                         # body mod texture -> vanilla
    assert "heroes/vestal/vestal_o/anim/vestal.sprite.idle.png" not in r.place  # skin O fits again


def test_mods_own_mismatch_is_reported_not_changed(tmp_path):
    v = {"monsters/m/anim/m.sprite.idle.atlas": [(atlas(tmp_path / "x.atlas", 513, 361, "m.sprite.idle.png"), "M")],
         "monsters/m/anim/m.sprite.idle.png": [(png(tmp_path / "x.png", 652, 361), "M")]}
    r = sprites.run(v)
    assert not r.place and len(r.findings) == 1 and r.findings[0].fixed_with is None


def test_fit_rule():
    assert sprites.fits((1024, 2048), (256, 512)) and sprites.fits((1944, 185), (1944, 185))
    assert not sprites.fits((1944, 185), (256, 512))


def test_skel_without_atlas_is_paired_and_reported(tmp_path):
    A, S = "heroes/vestal/anim/vestal.sprite.idle.atlas", "heroes/vestal/anim/vestal.sprite.idle.skel"
    s_base, s_mod = tmp_path / "b.skel", tmp_path / "m.skel"
    s_base.write_bytes(b"base"); s_mod.write_bytes(b"mod")
    v = {A: [(atlas(tmp_path / "base" / A, 40, 4), "base")], S: [(s_base, "base"), (s_mod, "SkelOnly")]}
    r = sprites.run(v)
    assert r.place[S] == s_base
    assert [(f.file, f.owner) for f in r.findings] == [(S, "SkelOnly")]


def test_rig_most_skin_mods_need_wins_and_body_skins_are_broken(tmp_path):
    v = setup(tmp_path)
    rel = "heroes/vestal/vestal_p/anim/vestal.sprite.idle.png"   # a second vanilla-body skin mod
    v[rel] = [(png(tmp_path / "SkinP" / rel, 40, 4), "SkinP")]
    v["heroes/vestal/anim/vestal.sprite.idle.skel"] = [(tmp_path / "b.skel", "base"), (tmp_path / "m.skel", "BodyMod")]
    r = sprites.run(v)
    assert r.rig_choices[0]["used"] == "base" and r.rig_owner["heroes/vestal/anim/vestal.sprite.idle.atlas"] == "base"
    assert r.skins["BodyMod"]["heroes/vestal/vestal_a"]            # body mod's skin cannot show: broken
    assert not r.skins["SkinO"]["heroes/vestal/vestal_o"] and not r.skins["SkinP"]["heroes/vestal/vestal_p"]


def test_prefer_rigs_overrides_the_vote(tmp_path):
    v = setup(tmp_path)
    rel = "heroes/vestal/vestal_p/anim/vestal.sprite.idle.png"
    v[rel] = [(png(tmp_path / "SkinP" / rel, 40, 4), "SkinP")]
    v["heroes/vestal/anim/vestal.sprite.idle.skel"] = [(tmp_path / "b.skel", "base"), (tmp_path / "m.skel", "BodyMod")]
    r = sprites.run(v, prefer_rigs={"vestal": "bodymod"})
    assert r.rig_choices[0]["used"] == "BodyMod" and r.skins["SkinO"]["heroes/vestal/vestal_o"]


def test_mash_merge_keeps_every_mods_encounters():
    from ddforge import merge
    a = b"hall: .chance 2 .types x_A x_A\nhall: .chance 1 .types y_A\n"
    b = b"hall: .chance 2 .types x_A x_A\nhall: .chance 1 .types new_A new_A\nhall: .chance 1 .types y_A\nhall: .chance 1 .types y_A\n"
    out = merge.merge_mash([a, b]).decode().splitlines()
    assert out.count("hall: .chance 1 .types y_A") == 2 and "hall: .chance 1 .types new_A new_A" in out and len(out) == 4


def test_prefer_base_means_the_game_body_only():
    assert sprites._label_match("base", "base") and not sprites._label_match("Database Mod [local x]", "base")
    assert sprites._label_match("Overly Sexualized Vestal [local OSV]", "overly sexualized vestal")
