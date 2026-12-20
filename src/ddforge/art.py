"""Sprite and texture work for Darkest Dungeon art: render, unpack, pack, recolor, check.

Needs Pillow (`pip install pillow`); the rest of the forge stays stdlib-only.

- render: draw a skeleton (Spine 2.1 .skel + .atlas + texture) at an animation time, or a frame sheet /
  animated GIF, so an agent can see a rig or a repaint without launching the game.
- unpack: cut a texture into one upright PNG per atlas region at its original (untrimmed) size,
  plus manifest.json. Paint or generate on those parts; keep each part's canvas size.
- pack: put edited parts back into a page texture the game reads (same layout; --scale 2 for HD).
- recolor: hue/saturation/value shift, optionally only for pixels in a hue band, over one texture,
  a parts folder or a whole skin (all animations stay consistent).
"""
from __future__ import annotations

import colorsys
import json
import math
from pathlib import Path

from . import spine

try:
    from PIL import Image, ImageChops, ImageDraw
except ImportError:  # pragma: no cover - reported by need_pillow()
    Image = None  # type: ignore[assignment]


class ArtError(ValueError):
    pass


def need_pillow() -> None:
    if Image is None:
        raise ArtError("art commands need Pillow: python -m pip install pillow")


# ---- rig lookup --------------------------------------------------------------------

def rig_files(skel: Path) -> tuple[Path, Path]:
    """(skel, atlas) for a .skel, .atlas or texture path of one animation."""
    base = str(skel)
    for ext in (".skel", ".atlas", ".png"):
        if base.lower().endswith(ext):
            base = base[: -len(ext)]
            break
    s, a = Path(base + ".skel"), Path(base + ".atlas")
    if not s.is_file():
        raise ArtError(f"no skeleton {s}")
    if not a.is_file():
        raise ArtError(f"no atlas {a}")
    return s, a


def textures_for(atlas: Path, skin_dir: Path | None = None) -> dict[str, Path]:
    """page name -> texture file: the skin folder's anim/ (heroes) or the atlas folder."""
    pages, _ = spine.read_atlas(atlas.read_text(encoding="utf-8", errors="replace"))
    out: dict[str, Path] = {}
    for p in pages:
        cands = []
        if skin_dir:
            cands += [skin_dir / "anim" / p.name, skin_dir / p.name]
        cands.append(atlas.parent / p.name)
        hit = next((c for c in cands if c.is_file()), None)
        if hit:
            out[p.name] = hit
    return out


# ---- render --------------------------------------------------------------------------

def _affine(dst, src):
    """Coefficients mapping output (dst) pixels to input (src) pixels for Image.transform."""
    (x0, y0), (x1, y1), (x2, y2) = dst
    (u0, v0), (u1, v1), (u2, v2) = src
    det = (x1 - x0) * (y2 - y0) - (x2 - x0) * (y1 - y0)
    if abs(det) < 1e-9:
        return None
    a = ((u1 - u0) * (y2 - y0) - (u2 - u0) * (y1 - y0)) / det
    b = ((u2 - u0) * (x1 - x0) - (u1 - u0) * (x2 - x0)) / det
    d = ((v1 - v0) * (y2 - y0) - (v2 - v0) * (y1 - y0)) / det
    e = ((v2 - v0) * (x1 - x0) - (v1 - v0) * (x2 - x0)) / det
    return a, b, u0 - a * x0 - b * y0, d, e, v0 - d * x0 - e * y0


def _tint(img, rgba: int):
    r, g, b, a = ((rgba >> 24) & 255, (rgba >> 16) & 255, (rgba >> 8) & 255, rgba & 255)
    if (r, g, b, a) == (255, 255, 255, 255):
        return img
    layer = Image.new("RGBA", img.size, (r, g, b, a))
    return ImageChops.multiply(img, layer)


def _triangles(a: spine.Attachment) -> list[tuple[int, int, int]]:
    if a.kind == spine.ATT_REGION:
        return [(0, 1, 2), (0, 2, 3)]
    t = a.triangles
    return [(t[i], t[i + 1], t[i + 2]) for i in range(0, len(t) - 2, 3)]


def draw_items(sk: spine.Skeleton, regions: dict[str, spine.Region], pose: spine.Pose, skin: str = "default"):
    """(slot, attachment, region, world vertices) in draw order."""
    for si in pose.order:
        name = pose.attachments[si]
        if not name:
            continue
        a = sk.attachment(si, name, skin)
        if a is None or a.kind == spine.ATT_BBOX:
            continue
        reg = regions.get(a.path)
        if reg is None:
            continue
        yield si, a, reg, spine.world_vertices(sk, pose, si, a, reg)


def render(skel: Path, atlas: Path, textures: dict[str, Path], anim: str | None = None, t: float = 0.0,
           scale: float = 1.0, bounds=None, background=None):
    """One frame as an RGBA image. bounds=(minx, miny, maxx, maxy) in skeleton units keeps frames aligned."""
    need_pillow()
    sk = spine.load(skel)
    pages, regs = spine.read_atlas(atlas.read_text(encoding="utf-8", errors="replace"))
    regions = {r.name: r for r in regs}
    page_size = {p.name: (p.w, p.h) for p in pages}
    tex = {}
    for name, path in textures.items():
        im = Image.open(path).convert("RGBA")
        pw, ph = page_size.get(name, im.size)
        tex[name] = (im, im.width / pw if pw else 1, im.height / ph if ph else 1)
    an = None
    if sk.animations:
        an = next((x for x in sk.animations if x.name == anim), None) if anim else sk.animations[0]
        if anim and an is None:
            raise ArtError(f"no animation {anim!r}; has {[x.name for x in sk.animations]}")
    ps = spine.pose(sk, an, t)
    items = list(draw_items(sk, regions, ps))
    if bounds is None:
        xs = [x for *_, v in items for x, _ in v] or [0]
        ys = [y for *_, v in items for _, y in v] or [0]
        bounds = (min(xs), min(ys), max(xs), max(ys))
    pad = 8
    W = max(1, int((bounds[2] - bounds[0]) * scale) + 2 * pad)
    H = max(1, int((bounds[3] - bounds[1]) * scale) + 2 * pad)
    canvas = Image.new("RGBA", (W, H), background or (0, 0, 0, 0))
    to_px = lambda x, y: ((x - bounds[0]) * scale + pad, (bounds[3] - y) * scale + pad)
    for si, a, reg, verts in items:
        if reg.page not in tex:
            continue
        img, kx, ky = tex[reg.page]
        uvs = [(u * kx, v * ky) for u, v in spine.region_uvs(a, reg, page_size.get(reg.page, img.size))]
        pts = [to_px(x, y) for x, y in verts]
        color = _mul(sk.slots[si].color if ps.colors[si] is None else ps.colors[si], a.color)
        additive = sk.slots[si].additive
        for i0, i1, i2 in _triangles(a):
            if max(i0, i1, i2) >= len(pts) or max(i0, i1, i2) >= len(uvs):
                continue
            d = (pts[i0], pts[i1], pts[i2])
            minx, miny = int(math.floor(min(p[0] for p in d))), int(math.floor(min(p[1] for p in d)))
            maxx, maxy = int(math.ceil(max(p[0] for p in d))), int(math.ceil(max(p[1] for p in d)))
            w, h = maxx - minx + 1, maxy - miny + 1
            if w <= 0 or h <= 0 or w > 4 * W or h > 4 * H:
                continue
            local = [(x - minx, y - miny) for x, y in d]
            co = _affine(local, (uvs[i0], uvs[i1], uvs[i2]))
            if co is None:
                continue
            piece = img.transform((w, h), Image.AFFINE, co, resample=Image.BILINEAR)
            mask = Image.new("L", (w, h), 0)
            ImageDraw.Draw(mask).polygon(local, fill=255)
            # grow the mask one pixel so neighbouring triangles leave no seams
            ImageDraw.Draw(mask).line(local + [local[0]], fill=255, width=1)
            piece = _tint(piece, color)
            alpha = ImageChops.multiply(piece.getchannel("A"), mask)
            piece.putalpha(alpha)
            if additive:
                base = canvas.crop((minx, miny, minx + w, miny + h))
                rgb = ImageChops.multiply(piece.convert("RGB"), Image.merge("RGB", [alpha] * 3))
                base = Image.merge("RGBA", (*ImageChops.add(base.convert("RGB"), rgb).split(), base.getchannel("A")))
                canvas.paste(base, (minx, miny))
            else:
                canvas.alpha_composite(piece, (max(minx, 0), max(miny, 0)),
                                       (max(0, -minx), max(0, -miny)))
    return canvas


def _mul(c1: int, c2: int) -> int:
    out = 0
    for sh in (24, 16, 8, 0):
        out |= (((c1 >> sh) & 255) * ((c2 >> sh) & 255) // 255) << sh
    return out


def animation_info(skel: Path) -> dict:
    sk = spine.load(skel)
    return {"version": sk.version, "bones": len(sk.bones), "slots": len(sk.slots),
            "skins": list(sk.skins), "attachments": sum(len(d) for s in sk.skins.values() for d in s.values()),
            "animations": [{"name": a.name, "duration": round(a.duration, 3)} for a in sk.animations]}


def frame_bounds(skel: Path, atlas: Path, anim: str | None, times: list[float]):
    sk = spine.load(skel)
    _, regs = spine.read_atlas(atlas.read_text(encoding="utf-8", errors="replace"))
    regions = {r.name: r for r in regs}
    an = next((x for x in sk.animations if x.name == anim), None) if anim else (sk.animations[0] if sk.animations else None)
    xs, ys = [], []
    for t in times:
        for *_, v in draw_items(sk, regions, spine.pose(sk, an, t)):
            xs += [p[0] for p in v]
            ys += [p[1] for p in v]
    if not xs:
        return (0, 0, 1, 1)
    return (min(xs), min(ys), max(xs), max(ys))


def render_frames(skel: Path, atlas: Path, textures: dict[str, Path], anim: str | None, frames: int, scale: float):
    sk = spine.load(skel)
    an = next((x for x in sk.animations if x.name == anim), None) if anim else (sk.animations[0] if sk.animations else None)
    dur = an.duration if an else 0
    times = [dur * i / frames for i in range(frames)] if frames > 1 and dur > 0 else [0.0]
    b = frame_bounds(skel, atlas, anim, times)
    return [render(skel, atlas, textures, anim, t, scale, b) for t in times], dur


def sheet(images, cols: int = 6, background=(40, 40, 44, 255)):
    need_pillow()
    w = max(i.width for i in images)
    h = max(i.height for i in images)
    rows = (len(images) + cols - 1) // cols
    out = Image.new("RGBA", (w * min(cols, len(images)), h * rows), background)
    for k, im in enumerate(images):
        out.alpha_composite(im, ((k % cols) * w, (k // cols) * h))
    return out


def save_gif(images, path: Path, duration_s: float, background=(40, 40, 44)) -> None:
    frames = []
    for im in images:
        bg = Image.new("RGB", im.size, background)
        bg.paste(im, mask=im.getchannel("A"))
        frames.append(bg)
    ms = max(20, int(1000 * (duration_s / len(frames)))) if duration_s > 0 else 100
    frames[0].save(path, save_all=True, append_images=frames[1:], duration=ms, loop=0)


# ---- unpack / pack ---------------------------------------------------------------------

def unpack(atlas: Path, textures: dict[str, Path], out: Path) -> dict:
    """Every region as an upright PNG at its original size; manifest.json records the layout."""
    need_pillow()
    pages, regs = spine.read_atlas(atlas.read_text(encoding="utf-8", errors="replace"))
    out.mkdir(parents=True, exist_ok=True)
    man = {"atlas": atlas.name, "pages": [], "regions": []}
    for p in pages:
        if p.name not in textures:
            raise ArtError(f"no texture for page {p.name}")
        img = Image.open(textures[p.name]).convert("RGBA")
        k = img.width / p.w if p.w else 1
        if p.h and abs(img.height / p.h - k) > 0.02 * k:
            raise ArtError(f"{textures[p.name].name} is {img.width}x{img.height}; does not fit atlas page {p.w}x{p.h}")
        man["pages"].append({"name": p.name, "w": p.w, "h": p.h, "texture_scale": round(k, 4)})
        for r in regs:
            if r.page != p.name:
                continue
            pw, ph = (r.h, r.w) if r.rotate else (r.w, r.h)
            box = tuple(int(round(v * k)) for v in (r.x, r.y, r.x + pw, r.y + ph))
            part = img.crop(box)
            if r.rotate:
                part = part.transpose(Image.ROTATE_270)
            canvas = Image.new("RGBA", (int(round(r.ow * k)), int(round(r.oh * k))), (0, 0, 0, 0))
            top = r.oh - r.offy - r.h
            canvas.paste(part, (int(round(r.offx * k)), int(round(top * k))))
            fname = _part_name(r)
            canvas.save(out / fname)
            man["regions"].append({"name": r.name, "file": fname, "page": r.page, "rotate": r.rotate,
                                   "xy": [r.x, r.y], "size": [r.w, r.h], "orig": [r.ow, r.oh],
                                   "offset": [r.offx, r.offy], "index": r.index})
    (out / "manifest.json").write_text(json.dumps(man, indent=1), encoding="utf-8")
    return {"parts": len(man["regions"]), "pages": [p["name"] for p in man["pages"]], "dir": str(out)}


def _part_name(r: spine.Region) -> str:
    safe = "".join(c if c.isalnum() or c in "-_." else "_" for c in r.name)
    return f"{safe}{'' if r.index < 0 else '_' + str(r.index)}.png"


def pack(parts: Path, out_dir: Path, scale: float | None = None) -> dict:
    """Rebuild page textures from a parts folder. Parts keep their canvas size (or all scale by one factor)."""
    need_pillow()
    man = json.loads((parts / "manifest.json").read_text(encoding="utf-8"))
    out_dir.mkdir(parents=True, exist_ok=True)
    written, problems = [], []
    for p in man["pages"]:
        k = scale if scale else p.get("texture_scale", 1)
        page = Image.new("RGBA", (int(round(p["w"] * k)), int(round(p["h"] * k))), (0, 0, 0, 0))
        for r in man["regions"]:
            if r["page"] != p["name"]:
                continue
            f = parts / r["file"]
            if not f.is_file():
                problems.append(f"missing part {r['file']}")
                continue
            im = Image.open(f).convert("RGBA")
            ow, oh = r["orig"]
            want = (int(round(ow * k)), int(round(oh * k)))
            if im.size != want:
                if abs(im.width * oh - im.height * ow) > 0.02 * im.width * oh:
                    problems.append(f"{r['file']} is {im.width}x{im.height}; needs {want[0]}x{want[1]} (same aspect)")
                    continue
                im = im.resize(want, Image.LANCZOS)
            w, h = r["size"]
            offx, offy = r["offset"]
            top = oh - offy - h
            box = tuple(int(round(v * k)) for v in (offx, top, offx + w, top + h))
            part = im.crop(box)
            outside = _alpha_outside(im, box)
            if outside:
                problems.append(f"{r['file']}: {outside} painted pixels outside the packed area are cut off")
            if r["rotate"]:
                part = part.transpose(Image.ROTATE_90)
            page.paste(part, (int(round(r["xy"][0] * k)), int(round(r["xy"][1] * k))))
        dst = out_dir / p["name"]
        page.save(dst)
        written.append(str(dst))
    return {"written": written, "problems": problems}


def _alpha_outside(im, box) -> int:
    a = im.getchannel("A")
    mask = Image.new("L", im.size, 255)
    ImageDraw.Draw(mask).rectangle((box[0], box[1], box[2] - 1, box[3] - 1), fill=0)
    hist = ImageChops.multiply(a.point(lambda v: 255 if v > 16 else 0), mask).histogram()
    return hist[255]


# ---- recolor -------------------------------------------------------------------------

def recolor_image(img, hue: float = 0.0, sat: float = 1.0, val: float = 1.0,
                  band: tuple[float, float] | None = None, min_sat: float = 0.12):
    """hue in degrees; sat/val multipliers; band=(from_deg, to_deg) limits the change to those hues
    (wraps past 360). Greys (saturation < min_sat) are left alone when a band is given."""
    need_pillow()
    img = img.convert("RGBA")
    a = img.getchannel("A")
    H, S, V = img.convert("RGB").convert("HSV").split()
    shift = int(round(hue / 360 * 255)) % 256
    if band:
        lo, hi = (band[0] % 360) / 360 * 255, (band[1] % 360) / 360 * 255
        inb = (lambda h: 255 if lo <= h <= hi else 0) if lo <= hi else (lambda h: 255 if (h >= lo or h <= hi) else 0)
        sel = ImageChops.multiply(H.point(inb), S.point(lambda v: 255 if v >= min_sat * 255 else 0))
    else:
        sel = Image.new("L", img.size, 255)
    H2 = H.point(lambda h: (h + shift) % 256)
    S2 = S.point(lambda v: min(255, int(v * sat)))
    V2 = V.point(lambda v: min(255, int(v * val)))
    new = Image.merge("HSV", (H2, S2, V2)).convert("RGB")
    rgb = Image.composite(new, img.convert("RGB"), sel)
    return Image.merge("RGBA", (*rgb.split(), a))


def recolor_files(files: list[Path], out_dir: Path | None, **kw) -> list[str]:
    done = []
    for f in files:
        im = recolor_image(Image.open(f), **kw)
        dst = (out_dir / f.name) if out_dir else f
        dst.parent.mkdir(parents=True, exist_ok=True)
        im.save(dst)
        done.append(str(dst))
    return done


def png_size(p: Path) -> tuple[int, int] | None:
    try:
        with open(p, "rb") as fh:
            head = fh.read(24)
        if head[:8] != b"\x89PNG\r\n\x1a\n":
            return None
        return int.from_bytes(head[16:20], "big"), int.from_bytes(head[20:24], "big")
    except OSError:
        return None
