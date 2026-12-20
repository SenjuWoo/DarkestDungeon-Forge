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
