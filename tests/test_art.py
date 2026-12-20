"""Art pipeline on a synthetic Spine 2.1 rig (no game needed): parse, render, unpack/pack, paintover/bake,
recolor, check."""
import struct
from pathlib import Path

import pytest

PIL = pytest.importorskip("PIL")
from PIL import Image  # noqa: E402

from ddforge import art, artkit, spine  # noqa: E402


def _varint(n):
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        out.append(b | (0x80 if n else 0))
        if not n:
            return bytes(out)


def _s(x):
    return b"\x00" if x is None else _varint(len(x) + 1) + x.encode()


def _f(*xs):
    return b"".join(struct.pack(">f", x) for x in xs)


def _region(x, y, w, h):
    return _s(None) + b"\x00" + _s(None) + _f(x, y, 1, 1, 0, w, h) + struct.pack(">i", -1)


def skel_bytes():
    b = _s("hash") + _s("2.1.27") + _f(100, 200) + b"\x00"
    b += _varint(1) + _s("root") + _varint(0) + _f(0, 0, 1, 1, 0, 0) + b"\x00\x00\x01\x01"
    b += _varint(0)  # ik
    b += _varint(2)
    for name in ("body", "head"):
        b += _s(name) + _varint(0) + struct.pack(">i", -1) + _s(name) + b"\x00"
    b += _varint(2)  # default skin: 2 slots
    b += _varint(0) + _varint(1) + _s("body") + _region(0, 50, 60, 100)
    b += _varint(1) + _varint(1) + _s("head") + _region(0, 125, 40, 40)
    b += _varint(0) + _varint(0)  # named skins, events
    b += _varint(1) + _s("idle") + _varint(0)  # one animation, no slot timelines
    b += _varint(1) + _varint(0) + _varint(1) + bytes([spine.TL_ROTATE]) + _varint(2)
    b += _f(0, 0) + b"\x00" + _f(1, 10)
    b += _varint(0) + _varint(0) + _varint(0) + _varint(0)  # ik, ffd, draw order, events
    return b


ATLAS = """
tst.sprite.idle.png
size: 128,128
format: RGBA8888
filter: Linear,Linear
repeat: none
body
  rotate: false
  xy: 2, 2
  size: 60, 100
  orig: 60, 100
  offset: 0, 0
  index: -1
head
  rotate: true
  xy: 70, 2
  size: 40, 30
  orig: 40, 40
  offset: 0, 5
  index: -1
"""


def texture(scale=1):
    im = Image.new("RGBA", (128 * scale, 128 * scale), (0, 0, 0, 0))
    px = im.load()
    for (x0, y0, w, h) in ((2, 2, 60, 100), (70, 2, 30, 40)):
        for y in range(y0 * scale, (y0 + h) * scale):
            for x in range(x0 * scale, (x0 + w) * scale):
                px[x, y] = ((x * 7) % 256, (y * 5) % 256, ((x + y) * 3) % 256, 255)
    return im


def make_rig(root: Path, cls="tst", skin="A", tex_scale=1):
    anim = root / "heroes" / cls / "anim"
    anim.mkdir(parents=True)
    (anim / f"{cls}.sprite.idle.skel").write_bytes(skel_bytes())
    (anim / f"{cls}.sprite.idle.atlas").write_text(ATLAS.replace("tst", cls), encoding="utf-8")
    sd = root / "heroes" / cls / f"{cls}_{skin}" / "anim"
    sd.mkdir(parents=True)
    texture(tex_scale).save(sd / f"{cls}.sprite.idle.png")
    return anim / f"{cls}.sprite.idle.skel", root / "heroes" / cls / f"{cls}_{skin}"


def target(root):
    return artkit.Target("hero", "tst", [root])


def test_synthetic_skeleton_parses(tmp_path):
    skel, _ = make_rig(tmp_path)
    sk = spine.load(skel)
    assert [b.name for b in sk.bones] == ["root"] and len(sk.slots) == 2
    assert sk.animations[0].name == "idle" and sk.animations[0].duration == 1.0


def test_render_draws_both_parts(tmp_path):
    make_rig(tmp_path)
    t = target(tmp_path)
    s, a = t.rig("idle")
    im = art.render(s, a, t.textures("idle", "A"), None, 0.0, 1.0)
    assert im.getchannel("A").getbbox() is not None
    assert im.height >= 140  # body 100 + head 40 stacked


def test_unpack_pack_round_trip_is_exact(tmp_path):
    make_rig(tmp_path)
    t = target(tmp_path)
    artkit.unpack(t, "A", "idle", tmp_path / "parts")
    assert (tmp_path / "parts" / "head.png").is_file()
    assert Image.open(tmp_path / "parts" / "head.png").size == (40, 40)  # untrimmed, upright
    r = artkit.pack(tmp_path / "parts", tmp_path / "out", None, sync=True)
    assert not r["problems"]
    a = Image.open(tmp_path / "out" / "tst.sprite.idle.png").convert("RGBA")
    assert a.tobytes() == texture().tobytes()


def test_pack_restores_alpha_of_opaque_repaint(tmp_path):
    make_rig(tmp_path)
    t = target(tmp_path)
    artkit.unpack(t, "A", "idle", tmp_path / "orig")
    artkit.unpack(t, "A", "idle", tmp_path / "parts")
    Image.new("RGBA", (40, 40), (200, 10, 10, 255)).save(tmp_path / "parts" / "head.png")  # opaque "AI" output
    r = artkit.pack(tmp_path / "parts", tmp_path / "out", None, False, tmp_path / "orig")
    assert r["alpha_restored"] == 1 and not r["problems"]


def test_paintover_bake_identity_is_bit_exact_and_change_lands(tmp_path):
    _, skin_dir = make_rig(tmp_path)
    t = target(tmp_path)
    artkit.paintover(t, "A", "idle", 0.0, 2.0, tmp_path / "po")
    r = artkit.bake(tmp_path / "po", tmp_path / "po" / "paintover.png", tmp_path / "same", False, None, "A")
    assert sum(r["texels_baked"].values()) == 0
    assert Image.open(tmp_path / "same" / "tst.sprite.idle.png").convert("RGBA").tobytes() == texture().tobytes()
    painted = art.recolor_image(Image.open(tmp_path / "po" / "paintover.png"), hue=120)
    painted.save(tmp_path / "painted.png")
    r = artkit.bake(tmp_path / "po", tmp_path / "painted.png", tmp_path / "new", False, None, "A")
    assert sum(r["texels_baked"].values()) > 3000
    new = Image.open(tmp_path / "new" / "tst.sprite.idle.png").convert("RGBA")
    assert new.getchannel("A").tobytes() == texture().getchannel("A").tobytes()  # alpha never changes
    assert new.tobytes() != texture().tobytes()


def test_recolor_band_leaves_other_hues():
    im = Image.new("RGBA", (2, 1))
    im.putpixel((0, 0), (220, 30, 30, 255))   # red: in band
    im.putpixel((1, 0), (30, 30, 220, 255))   # blue: outside
    out = art.recolor_image(im, hue=120, band=(330, 30))
    assert out.getpixel((1, 0)) == (30, 30, 220, 255)
    assert out.getpixel((0, 0))[1] > 150  # red turned green


def test_check_flags_texture_drawn_for_another_body(tmp_path):
    mod = tmp_path / "mod"
    make_rig(mod)
    assert artkit.check(mod, None)["problems"] == ["no project.xml: the game does not list the mod"]
    Image.new("RGBA", (128, 300)).save(mod / "heroes" / "tst" / "tst_A" / "anim" / "tst.sprite.idle.png")
    probs = artkit.check(mod, None)["problems"]
    assert any("does not fit its own rig page 128x128" in p for p in probs)


def test_free_skin_letter_skips_used(tmp_path):
    make_rig(tmp_path, skin="A")
    make_rig(tmp_path / "m2", skin="E")
    t = artkit.Target("hero", "tst", [tmp_path], [tmp_path / "m2"])
    assert t.skins() == ["A", "E"] and artkit.free_letter(t) == "F"


def test_bake_moves_each_texel_once(tmp_path):
    make_rig(tmp_path)
    t = target(tmp_path)
    artkit.paintover(t, "A", "idle", 0.0, 2.0, tmp_path / "po")
    po = Image.open(tmp_path / "po" / "paintover.png").convert("RGB")
    r, g, b = po.split()
    Image.merge("RGB", (r.point(lambda v: min(255, v + 40)), g, b)).save(tmp_path / "p.png")
    artkit.bake(tmp_path / "po", tmp_path / "p.png", tmp_path / "out", False, None, "A")
    new = Image.open(tmp_path / "out" / "tst.sprite.idle.png").convert("RGBA").getchannel("R")
    old = texture().getchannel("R")
    from PIL import ImageChops
    assert ImageChops.subtract(new, old).getextrema()[1] <= 48  # +40 plus resampling, never doubled on edges
