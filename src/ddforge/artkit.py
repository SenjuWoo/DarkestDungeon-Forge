"""Art commands: look at, cut up, repaint and check hero, monster and environment art; scaffold skins
and monsters. Built on art.py (Pillow) and spine.py (Spine 2.1 reader).

Where art lives in Darkest Dungeon (1):
- hero:    rig   heroes/<c>/anim/<c>.sprite.<anim>.skel + .atlas  (one per class and animation)
           skin  heroes/<c>/<c>_<X>/anim/<c>.sprite.<anim>.png    (+ <c>_portrait_roster.png); X is one letter
- monster: rig and texture together in monsters/<m>/anim/; variants <m>_A.. hold stats (info/art.darkest)
- dungeon: layered backgrounds dungeons/<d>/<d>.*.png, drawn at their own pixel size
"""
from __future__ import annotations

import fnmatch
import hashlib
import json
import math
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from . import art, spine
from .art import ArtError

try:
    from PIL import Image, ImageChops, ImageDraw
except ImportError:  # pragma: no cover - art.need_pillow() reports it
    Image = None  # type: ignore[assignment]


class ArtNotFound(ArtError):
    pass


# ---- targets ----------------------------------------------------------------------------

@dataclass
class Target:
    kind: str                      # hero | monster | file
    cid: str
    roots: list[Path]
    extra: list[Path] = field(default_factory=list)   # installed mods, searched for skins only
    file_skel: Path | None = None

    @property
    def base(self) -> str:
        return "heroes" if self.kind == "hero" else "monsters"

    def anims(self) -> list[str]:
        if self.kind == "file":
            return [self.file_skel.name.split(".sprite.")[-1][:-5] if ".sprite." in self.file_skel.name
                    else self.file_skel.stem]
        names: set[str] = set()
        for r in self.roots:
            d = r / self.base / self.cid / "anim"
            if d.is_dir():
                names |= {f.name[len(self.cid) + 8:-5] for f in d.glob(f"{self.cid}.sprite.*.skel")}
        return sorted(names)

    def rig(self, anim: str) -> tuple[Path, Path]:
        if self.kind == "file":
            return art.rig_files(self.file_skel)
        rel = f"{self.base}/{self.cid}/anim/{self.cid}.sprite.{anim}"
        for r in self.roots:
            s, a = r / (rel + ".skel"), r / (rel + ".atlas")
            if s.is_file() and a.is_file():
                return s, a
        raise ArtNotFound(f"no rig {rel}.skel/.atlas (animations: {', '.join(self.anims()) or 'none'})")

    def skin_dir(self, skin: str | None) -> Path | None:
        """Folder holding the skin's textures, or None for the rig folder."""
        if skin and (Path(skin).is_dir()):
            return Path(skin)
        if self.kind != "hero":
            return None
        letter = (skin or "A")
        rel = f"heroes/{self.cid}/{self.cid}_{letter}"
        for r in self.roots + self.extra:
            if (r / rel).is_dir():
                return r / rel
        raise ArtNotFound(f"no skin {rel} (skins: {', '.join(self.skins()) or 'none'})")

    def textures(self, anim: str, skin: str | None) -> dict[str, Path]:
        _, atlas = self.rig(anim)
        pages, _ = spine.read_atlas(atlas.read_text(encoding="utf-8", errors="replace"))
        sd = self.skin_dir(skin)
        out: dict[str, Path] = {}
        for p in pages:
            cands = [sd / "anim" / p.name, sd / p.name] if sd else []
            if self.kind != "hero":
                cands += [r / self.base / self.cid / "anim" / p.name for r in self.roots]
            cands.append(atlas.parent / p.name)
            hit = next((c for c in cands if c.is_file()), None)
            if hit:
                out[p.name] = hit
        return out

    def skins(self) -> list[str]:
        if self.kind != "hero":
            return []
        found: set[str] = set()
        for r in self.roots + self.extra:
            d = r / "heroes" / self.cid
            if d.is_dir():
                for s in d.iterdir():
                    n = s.name
                    if s.is_dir() and n.lower().startswith(self.cid + "_") and len(n) == len(self.cid) + 2:
                        found.add(n[-1].upper())
        return sorted(found)


def installed_mod_dirs(p) -> list[Path]:
    out: list[Path] = []
    for base in (p.local_mods, p.workshop):
        if base and base.is_dir():
            out += sorted(d for d in base.iterdir() if d.is_dir() and not d.name.startswith("zz_EnableAllMods"))
    return out


def resolve(target: str, p, mod_dirs: list[str] | None = None) -> Target:
    roots = [Path(m) for m in (mod_dirs or [])]
    for r in roots:
        if not r.is_dir():
            raise ArtNotFound(f"no folder {r}")
    if p.game:
        roots.append(p.game)
    tp = Path(target)
    if tp.suffix.lower() in (".skel", ".atlas", ".png") and tp.is_file():
        return Target("file", tp.name.split(".sprite.")[0], roots, file_skel=tp)
    cid = target.lower()
    for kind, base in (("hero", "heroes"), ("monster", "monsters")):
        if any((r / base / cid / "anim").is_dir() for r in roots):
            return Target(kind, cid, roots, installed_mod_dirs(p))
    extra = installed_mod_dirs(p)
    for kind, base in (("hero", "heroes"), ("monster", "monsters")):
        hit = [m for m in extra if (m / base / cid / "anim").is_dir()]
        if hit:  # a class or monster an installed mod adds
            return Target(kind, cid, hit[:1] + roots, extra)
    raise ArtNotFound(f"no hero class or monster {target!r} in the game or installed mods; or pass a .skel path")


# ---- info / render ------------------------------------------------------------------------

def info(t: Target) -> dict:
    out = {"target": t.cid, "kind": t.kind, "animations": {}, "skins": t.skins()}
    for an in t.anims():
        try:
            skel, atlas = t.rig(an)
            pages, regs = spine.read_atlas(atlas.read_text(encoding="utf-8", errors="replace"))
            sk = spine.load(skel)
            out["animations"][an] = {
                "duration": round(max((x.duration for x in sk.animations), default=0), 3),
                "bones": len(sk.bones), "slots": len(sk.slots), "regions": len(regs),
                "pages": [f"{pg.name} {pg.w}x{pg.h}" for pg in pages], "rig": str(skel.parent)}
        except (ArtError, spine.SpineError, OSError) as e:
            out["animations"][an] = {"error": str(e)}
    return out


def _labelled(im, text: str):
    d = ImageDraw.Draw(im)
    d.text((4, 2), text, fill=(235, 235, 235, 255))
    return im


def render(t: Target, skin: str | None, anim: str, frames: int, time: float | None, scale: float,
           out: Path) -> dict:
    art.need_pillow()
    anims = t.anims() if anim == "all" else [anim]
    skins = (t.skins() or [None]) if skin == "all" else [skin]
    images, missing = [], []
    gif = out.suffix.lower() == ".gif"
    duration = 0.0
    for sk_ in skins:
        for an in anims:
            skel, atlas = t.rig(an)
            tex = t.textures(an, sk_)
            pages, _ = spine.read_atlas(atlas.read_text(encoding="utf-8", errors="replace"))
            missing += [f"{an}/{pg.name}" for pg in pages if pg.name not in tex]
            if frames > 1 and len(anims) == 1 and len(skins) == 1:
                ims, duration = art.render_frames(skel, atlas, tex, None, frames, scale)
                images += ims
            else:
                im = art.render(skel, atlas, tex, None, time or 0.0, scale, background=(40, 40, 44, 255))
                if len(anims) > 1 or len(skins) > 1:
                    im = _labelled(im, f"{Path(sk_).name + ' / ' if sk_ else ''}{an}")
                images.append(im)
    out.parent.mkdir(parents=True, exist_ok=True)
    if gif:
        art.save_gif(images, out, duration or 1.0)
    else:
        cols = (len(anims) if len(anims) > 1 else min(8, len(images))) if len(skins) > 1 else min(6, len(images))
        (images[0] if len(images) == 1 else art.sheet(images, max(1, cols))).save(out)
    return {"written": str(out), "images": len(images), "missing_textures": sorted(set(missing))}


# ---- unpack / pack ---------------------------------------------------------------------------

def _hash_file(f: Path) -> str:
    return hashlib.sha1(Image.open(f).convert("RGBA").tobytes()).hexdigest()


def unpack(t: Target, skin: str | None, anim: str, out: Path) -> dict:
    """Parts per animation under out/<anim>/; parts_index.json groups parts that are the same picture in
    several animations, so one repaint can be copied to all of them (pack --sync)."""
    art.need_pillow()
    anims = t.anims() if anim == "all" else [anim]
    groups: dict[str, list[str]] = {}
    done = {}
    for an in anims:
        _, atlas = t.rig(an)
        d = out / an if len(anims) > 1 else out
        r = art.unpack(atlas, t.textures(an, skin), d)
        done[an] = r["parts"]
        man = json.loads((d / "manifest.json").read_text(encoding="utf-8"))
        for reg in man["regions"]:
            rel = (f"{an}/" if len(anims) > 1 else "") + reg["file"]
            groups.setdefault(_hash_file(d / reg["file"]), []).append(rel)
    index = {"source": {"target": t.cid, "skin": skin, "animations": anims},
             "original": {rel: h for h, rels in groups.items() for rel in rels},
             "shared": [rels for rels in groups.values() if len(rels) > 1]}
    (out / "parts_index.json").write_text(json.dumps(index, indent=1), encoding="utf-8")
    return {"dir": str(out), "parts": done, "shared_groups": len(index["shared"]),
            "next": ["repaint parts (keep each canvas size or its aspect ratio)",
                     f"ddforge art pack \"{out}\" -o <skin folder>/anim --sync"]}


def _restore_alpha(edited, original):
    """An AI repaint often comes back opaque: put the original part's alpha back."""
    if edited.size != original.size:
        edited = edited.resize(original.size, Image.LANCZOS)
    if edited.getchannel("A").getextrema()[0] < 250 or original.getchannel("A").getextrema()[0] >= 250:
        return edited, False  # the painter kept transparency (trust it), or the part is opaque anyway
    return Image.merge("RGBA", (*edited.convert("RGB").split(), original.getchannel("A"))), True


def pack(parts: Path, out: Path, scale: float | None, sync: bool, alpha_from: Path | None = None) -> dict:
    art.need_pillow()
    idx_file = parts / "parts_index.json"
    synced, alpha_fixed = 0, 0
    if idx_file.is_file():
        idx = json.loads(idx_file.read_text(encoding="utf-8"))
        orig = idx.get("original", {})
        if sync:
            for rels in idx.get("shared", []):
                edited = [r for r in rels if (parts / r).is_file() and _hash_file(parts / r) != orig.get(r)]
                if not edited:
                    continue
                src = max(edited, key=lambda r: (parts / r).stat().st_mtime)
                for r in rels:
                    if r != src:
                        shutil.copyfile(parts / src, parts / r)
                        synced += 1
    dirs = [parts] if (parts / "manifest.json").is_file() else sorted(
        d for d in parts.iterdir() if (d / "manifest.json").is_file())
    if not dirs:
        raise ArtNotFound(f"no manifest.json in {parts} or its subfolders (made by ddforge art unpack)")
    written, problems = [], []
    for d in dirs:
        if alpha_from:
            od = alpha_from / d.relative_to(parts) if d != parts else alpha_from
            for f in d.glob("*.png"):
                if (od / f.name).is_file():
                    im, fixed = _restore_alpha(Image.open(f).convert("RGBA"), Image.open(od / f.name).convert("RGBA"))
                    if fixed:
                        im.save(f)
                        alpha_fixed += 1
        r = art.pack(d, out, scale)
        written += r["written"]
        problems += [f"{d.name}: {x}" for x in r["problems"]]
    return {"written": written, "problems": problems, "synced_parts": synced, "alpha_restored": alpha_fixed}


# ---- paintover / bake: repaint the posed character, then map it back onto the textures --------------

def _density(skel: Path, atlas: Path, k: float) -> float:
    """Texture pixels per skeleton unit (median over region attachments): render at this scale and one
    screen pixel is one texture pixel."""
    sk = spine.load(skel)
    _, regs = spine.read_atlas(atlas.read_text(encoding="utf-8", errors="replace"))
    regions = {r.name: r for r in regs}
    ds = []
    for skin in sk.skins.values():
        for atts in skin.values():
            for a in atts.values():
                if a.kind == spine.ATT_REGION and a.path in regions and a.w and a.sx:
                    ds.append(regions[a.path].ow * k / abs(a.w * a.sx))
    ds.sort()
    return ds[len(ds) // 2] if ds else 1.0


def paintover(t: Target, skin: str | None, anim: str, time: float, upscale: float | None, out: Path) -> dict:
    art.need_pillow()
    skel, atlas = t.rig(anim)
    tex = t.textures(anim, skin)
    pages, _ = spine.read_atlas(atlas.read_text(encoding="utf-8", errors="replace"))
    first = tex.get(pages[0].name)
    k = (Image.open(first).width / pages[0].w) if first and pages[0].w else 1.0
    dens = _density(skel, atlas, k)
    im0 = art.render(skel, atlas, tex, None, time, dens)
    if upscale is None:
        upscale = max(1.0, 1024 / max(im0.size))
    scale = dens * upscale
    sk = spine.load(skel)
    an = sk.animations[0] if sk.animations else None
    b = art.frame_bounds(skel, atlas, an.name if an else None, [time])
    im = art.render(skel, atlas, tex, None, time, scale, b)
    W, H = (math.ceil(im.width / 64) * 64, math.ceil(im.height / 64) * 64)
    out.mkdir(parents=True, exist_ok=True)
    canvas = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    canvas.paste(im, (0, 0))
    canvas.save(out / "paintover_rgba.png")
    flat = Image.new("RGB", (W, H), (128, 128, 128))
    flat.paste(canvas, mask=canvas.getchannel("A"))
    flat.save(out / "paintover.png")
    mask = canvas.getchannel("A").point(lambda v: 255 if v > 8 else 0)
    mask.save(out / "paintover_mask.png")
    meta = {"skel": str(skel), "atlas": str(atlas), "textures": {k_: str(v) for k_, v in tex.items()},
            "anim": anim, "time": time, "scale": scale, "bounds": list(b), "size": [W, H],
            "render_size": [im.width, im.height], "target": t.cid, "skin": skin}
    (out / "paintover.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    return {"dir": str(out), "image": str(out / "paintover.png"), "mask": str(out / "paintover_mask.png"),
            "size": [W, H], "scale": round(scale, 3),
            "next": [f"repaint {out / 'paintover.png'} (same size; e.g. comfy-forge img2img with -Mask "
                     f"paintover_mask.png, creativity 0.3-0.5)",
                     f"ddforge art bake \"{out}\" <painted.png> -o <skin folder>/anim --propagate"]}


def _id_rgb(i: int) -> tuple[int, int, int]:
    return ((i >> 16) & 255, (i >> 8) & 255, i & 255)


def _eq_mask(img_rgb, rgb):
    chans = img_rgb.split()
    m = None
    for ch, v in zip(chans, rgb):
        c = ch.point(lambda x, v=v: 255 if x == v else 0)
        m = c if m is None else ImageChops.multiply(m, c)
    return m


def _triangles_screen(meta: dict, tex_imgs: dict):
    """Every drawable triangle: (page, uv triangle in texture pixels, screen triangle, bakeable)."""
    skel, atlas = Path(meta["skel"]), Path(meta["atlas"])
    sk = spine.load(skel)
    pages, regs = spine.read_atlas(atlas.read_text(encoding="utf-8", errors="replace"))
    regions = {r.name: r for r in regs}
    page_size = {p.name: (p.w, p.h) for p in pages}
    an = sk.animations[0] if sk.animations else None
    ps = spine.pose(sk, an, meta["time"])
    b, s, pad = meta["bounds"], meta["scale"], 8
    to_px = lambda x, y: ((x - b[0]) * s + pad, (b[3] - y) * s + pad)
    out = []
    for si, a, reg, verts in art.draw_items(sk, regions, ps):
        if reg.page not in tex_imgs:
            continue
        img = tex_imgs[reg.page]
        pw, ph = page_size.get(reg.page, img.size)
        kx, ky = img.width / pw, img.height / ph
        uvs = [(u * kx, v * ky) for u, v in spine.region_uvs(a, reg, (pw, ph))]
        pts = [to_px(x, y) for x, y in verts]
        color = art._mul(sk.slots[si].color if ps.colors[si] is None else ps.colors[si], a.color)
        plain = color == 0xFFFFFFFF and not sk.slots[si].additive
        for tri in art._triangles(a):
            if max(tri) < len(pts) and max(tri) < len(uvs):
                out.append((reg.page, [uvs[i] for i in tri], [pts[i] for i in tri], plain))
    return out


def bake(work: Path, painted: Path, out: Path, propagate: bool, target_for_propagate: Target | None,
         skin: str | None, threshold: int = 10) -> dict:
    """Map a repainted paintover back onto the animation's textures (only texture pixels that were
    visible in that pose; alpha stays the original's)."""
    art.need_pillow()
    meta = json.loads((work / "paintover.json").read_text(encoding="utf-8"))
    W, H = meta["size"]
    paint = Image.open(painted).convert("RGBA")
    if paint.size != (W, H):
        paint = paint.resize((W, H), Image.LANCZOS)
    ref = Image.open(work / "paintover.png").convert("RGB")  # what the painter started from
    out.mkdir(parents=True, exist_ok=True)
    tex_imgs = {}
    for name, path in meta["textures"].items():
        cur = out / name
        tex_imgs[name] = Image.open(cur if cur.is_file() else path).convert("RGBA")
    originals = {name: Image.open(path).convert("RGBA") for name, path in meta["textures"].items()}
    tris = _triangles_screen(meta, originals)
    # which triangle shows at each screen pixel (draw order, opaque texels only)
    idbuf = Image.new("RGB", (W, H), (0, 0, 0))
    for n, (page, uv, pts, _plain) in enumerate(tris, 1):
        x0, y0 = int(min(p[0] for p in pts)), int(min(p[1] for p in pts))
        x1, y1 = int(math.ceil(max(p[0] for p in pts))), int(math.ceil(max(p[1] for p in pts)))
        w, h = x1 - x0 + 1, y1 - y0 + 1
        if w <= 0 or h <= 0 or w > 4 * W or h > 4 * H:
            continue
        local = [(x - x0, y - y0) for x, y in pts]
        co = art._affine(local, uv)
        if co is None:
            continue
        alpha = originals[page].getchannel("A").transform((w, h), Image.AFFINE, co, resample=Image.NEAREST)
        m = Image.new("L", (w, h), 0)
        ImageDraw.Draw(m).polygon(local, fill=255)
        m = ImageChops.multiply(m, alpha.point(lambda v: 255 if v > 32 else 0))
        idbuf.paste(Image.new("RGB", (w, h), _id_rgb(n)), (x0, y0), m)
    baked = {name: 0 for name in tex_imgs}
    done = {name: Image.new("L", im.size, 0) for name, im in tex_imgs.items()}  # texels already moved
    skipped = 0
    for n, (page, uv, pts, plain) in enumerate(tris, 1):
        if not plain:
            skipped += 1
            continue
        u0, v0 = int(math.floor(min(p[0] for p in uv))), int(math.floor(min(p[1] for p in uv)))
        u1, v1 = int(math.ceil(max(p[0] for p in uv))), int(math.ceil(max(p[1] for p in uv)))
        w, h = u1 - u0 + 1, v1 - v0 + 1
        if w <= 0 or h <= 0:
            continue
        local = [(u - u0, v - v0) for u, v in uv]
        co = art._affine(local, pts)
        if co is None:
            continue
        # delta bake: texture += (painted - reference) where the painter changed something, so the
        # untouched art stays bit-exact and resampling only touches the change
        p_ = paint.transform((w, h), Image.AFFINE, co, resample=Image.BICUBIC).convert("RGB")
        r_ = ref.transform((w, h), Image.AFFINE, co, resample=Image.BICUBIC).convert("RGB")
        up, down = ImageChops.subtract(p_, r_), ImageChops.subtract(r_, p_)
        dr, dg, db = ImageChops.add(up, down).split()
        diff = ImageChops.lighter(ImageChops.lighter(dr, dg), db)
        vis = _eq_mask(idbuf.transform((w, h), Image.AFFINE, co, resample=Image.NEAREST), _id_rgb(n))
        m = Image.new("L", (w, h), 0)
        ImageDraw.Draw(m).polygon(local, fill=255)
        m = ImageChops.multiply(ImageChops.multiply(m, vis), diff.point(lambda v: 255 if v > threshold else 0))
        m = ImageChops.subtract(m, done[page].crop((u0, v0, u0 + w, v0 + h)))
        done[page].paste(ImageChops.lighter(done[page].crop((u0, v0, u0 + w, v0 + h)), m), (u0, v0))
        cur = tex_imgs[page].crop((u0, v0, u0 + w, v0 + h))
        crgb = cur.convert("RGB")
        moved = ImageChops.add(ImageChops.subtract(crgb, down), up)
        rgb = Image.composite(moved, crgb, m)
        tex_imgs[page].paste(Image.merge("RGBA", (*rgb.split(), cur.getchannel("A"))), (u0, v0))
        baked[page] += m.histogram()[255]
    written = []
    for name, im in tex_imgs.items():
        im.save(out / name)
        written.append(str(out / name))
    result = {"written": written, "texels_baked": baked, "tinted_or_additive_skipped": skipped}
    if propagate and target_for_propagate:
        result["propagated"] = propagate_parts(target_for_propagate, skin, meta["anim"], out)
    return result


def _upright_parts(atlas: Path, img) -> dict:
    pages, regs = spine.read_atlas(atlas.read_text(encoding="utf-8", errors="replace"))
    k = img.width / pages[0].w if pages and pages[0].w else 1
    out = {}
    for r in regs:
        pw, ph = (r.h, r.w) if r.rotate else (r.w, r.h)
        box = tuple(int(round(v * k)) for v in (r.x, r.y, r.x + pw, r.y + ph))
        part = img.crop(box)
        out[r.name] = (part.transpose(Image.ROTATE_270) if r.rotate else part, r, box)
    return out


def propagate_parts(t: Target, skin: str | None, from_anim: str, out: Path) -> dict:
    """Copy repainted parts from one animation's texture into every other animation of the same skin
    where the original part is the same picture."""
    _, atlas0 = t.rig(from_anim)
    tex0 = t.textures(from_anim, skin)
    if len(tex0) != 1:
        return {"skipped": "multi-page atlases are not propagated"}
    page0 = next(iter(tex0))
    orig0 = _upright_parts(atlas0, Image.open(tex0[page0]).convert("RGBA"))
    new0 = _upright_parts(atlas0, Image.open(out / page0).convert("RGBA"))
    counts = {}
    for an in t.anims():
        if an == from_anim:
            continue
        try:
            _, atlas = t.rig(an)
            tex = t.textures(an, skin)
        except ArtError:
            continue
        if len(tex) != 1:
            continue
        page = next(iter(tex))
        orig_img = Image.open(tex[page]).convert("RGBA")
        cur = out / page
        target_img = Image.open(cur if cur.is_file() else tex[page]).convert("RGBA")
        n = 0
        for name, (part, r, box) in _upright_parts(atlas, orig_img).items():
            if name in orig0 and orig0[name][0].tobytes() == part.tobytes() and orig0[name][0].size == part.size:
                newp = new0[name][0]
                if newp.tobytes() == part.tobytes():
                    continue
                target_img.paste(newp.transpose(Image.ROTATE_90) if r.rotate else newp, box[:2])
                n += 1
        if n:
            target_img.save(cur)
            counts[an] = n
    return counts


# ---- recolor ------------------------------------------------------------------------------------

def recolor(items: list[str], out: Path | None, hue: float, sat: float, val: float, band) -> dict:
    files: list[Path] = []
    for it in items:
        p = Path(it)
        files += sorted(p.rglob("*.png")) if p.is_dir() else [p]
    if not files:
        raise ArtNotFound("no .png files given")
    done = []
    for f in files:
        dst = (out / f.relative_to(Path(items[0])) if Path(items[0]).is_dir() and out else
               (out / f.name if out else f))
        dst.parent.mkdir(parents=True, exist_ok=True)
        art.recolor_image(Image.open(f), hue, sat, val, band).save(dst)
        done.append(str(dst))
    return {"written": len(done), "first": done[:5]}


# ---- check ----------------------------------------------------------------------------------------

def check(mod: Path, game: Path | None, others: list[Path] | None = None) -> dict:
    """Every texture in a mod against the rig the game will use with it (its own, else the game's);
    rigs parse; atlases name existing pages; parts are not blank; environment art keeps its size."""
    art.need_pillow()
    problems, notes = [], []
    ok_tex = ok_env = 0
    roots = [mod] + ([game] if game else []) + [o for o in (others or []) if o.resolve() != mod.resolve()]

    def find(rel):
        return next((r / rel for r in roots if (r / rel).is_file()), None)

    def owner(path: Path) -> str:
        best = max((r for r in roots if str(path).lower().startswith(str(r).lower() + "\\")
                    or str(path).lower().startswith(str(r).lower() + "/")), key=lambda r: len(str(r)), default=None)
        return "its own" if best == mod else "the game's" if best == game else f"{best.name if best else '?'}'s"

    def blank_parts(img_path: Path, regs, page, k) -> list[str]:
        a = Image.open(img_path).convert("RGBA").getchannel("A")
        out = []
        for r in regs:
            if r.page != page.name:
                continue
            pw, ph = (r.h, r.w) if r.rotate else (r.w, r.h)
            box = tuple(int(round(v * k)) for v in (r.x, r.y, r.x + pw, r.y + ph))
            if a.crop(box).getextrema()[1] == 0:
                out.append(r.name)
        return out

    files = [f for f in mod.rglob("*") if f.is_file()]
    rels = {str(f.relative_to(mod)).replace("\\", "/").lower(): f for f in files}
    for rel, f in rels.items():
        parts = rel.split("/")
        if rel.endswith(".skel"):
            try:
                spine.load(f)
            except Exception as e:  # noqa: BLE001 - any parse failure is the finding
                problems.append(f"{rel}: skeleton does not parse ({e})")
        if not rel.endswith(".png"):
            continue
        atlas = None
        if parts[0] == "heroes" and len(parts) == 5 and parts[3] == "anim" and ".sprite." in parts[4]:
            atlas = find(f"heroes/{parts[1]}/anim/{parts[4][:-4]}.atlas")
        elif parts[0] == "monsters" and len(parts) == 4 and parts[2] == "anim":
            atlas = find(f"monsters/{parts[1]}/anim/{parts[3][:-4]}.atlas")
        elif parts[0] in ("heroes", "monsters") and "fx" in parts:
            atlas = f.with_suffix(".atlas") if f.with_suffix(".atlas").is_file() else (
                find(rel[:-4] + ".atlas"))
        if atlas:
            pages, regs = spine.read_atlas(atlas.read_text(encoding="utf-8", errors="replace"))
            page = next((pg for pg in pages if pg.name.lower() == parts[-1]), pages[0] if pages else None)
            size = art.png_size(f)
            if page is None or size is None:
                problems.append(f"{rel}: unreadable texture or atlas")
                continue
            k = size[0] / page.w if page.w else 1
            if page.h and abs(size[1] / page.h - k) > 0.02 * k:
                own = owner(atlas)
                problems.append(f"{rel}: {size[0]}x{size[1]} does not fit {own} rig page {page.w}x{page.h} "
                                f"(drawn for another body; it renders smeared)")
                continue
            blank = blank_parts(f, regs, page, k)
            ref = game / rel if game and (game / rel).is_file() else None
            if blank and ref and (rs := art.png_size(ref)) and page.w:
                blank = [b for b in blank if b not in set(blank_parts(ref, regs, page, rs[0] / page.w))]
            if blank and len(blank) > len(regs) // 3 and "fx" not in parts:  # fx: blanked glows are a choice
                problems.append(f"{rel}: {len(blank)}/{len(regs)} parts are empty (wrong layout?)")
            elif blank:
                notes.append(f"{rel}: empty parts {', '.join(blank[:6])}")
            ok_tex += 1
        elif game and (game / rel).is_file() and parts[0] in ("dungeons", "campaign", "panels", "shared"):
            a_, b_ = art.png_size(f), art.png_size(game / rel)
            if a_ and b_ and a_ != b_:
                notes.append(f"{rel}: {a_[0]}x{a_[1]}, the game's is {b_[0]}x{b_[1]} (drawn at its own size)")
            else:
                ok_env += 1
    loc_src = list(mod.glob("localization/*.string_table.xml"))
    if loc_src and not list(mod.glob("localization/*.loc2")):
        problems.append("localization: string tables but no .loc2; run ddforge loc2 build")
    if not (mod / "project.xml").is_file():
        problems.append("no project.xml: the game does not list the mod")
    return {"mod": str(mod), "textures_ok": ok_tex, "environment_ok": ok_env, "problems": problems,
            "notes": notes[:40]}


# ---- examples ---------------------------------------------------------------------------------------

KINDS = ("hero-skins", "bodies", "new-classes", "monster-skins", "new-monsters", "environments", "ui")


def examples(p, all_mods, kind: str | None, query: str | None, full: bool = False) -> dict:
    game = p.game
    van_heroes = {d.name.lower() for d in (game / "heroes").iterdir() if d.is_dir()} if game else set()
    van_monsters = {d.name.lower() for d in (game / "monsters").iterdir() if d.is_dir()} if game else set()
    if game and (game / "dlc").is_dir():
        for d in (game / "dlc").rglob("heroes"):
            van_heroes |= {x.name.lower() for x in d.iterdir() if x.is_dir()}
        for d in (game / "dlc").rglob("monsters"):
            van_monsters |= {x.name.lower() for x in d.iterdir() if x.is_dir()}
    out: dict[str, list] = {k: [] for k in KINDS}
    for m in all_mods:
        found: dict[str, dict[str, set]] = {k: {} for k in KINDS}
        for rel in m.files:
            parts = rel.split("/")
            if parts[0] == "heroes" and len(parts) >= 3:
                c = parts[1]
                if c not in van_heroes:
                    found["new-classes"].setdefault(c, set())
                elif parts[2] == "anim" and rel.endswith(".skel"):
                    found["bodies"].setdefault(c, set()).add(parts[-1].split(".sprite.")[-1][:-5])
                elif len(parts) == 5 and parts[3] == "anim" and rel.endswith(".png"):
                    found["hero-skins"].setdefault(c, set()).add(parts[2][-1].upper())
            elif parts[0] == "monsters" and len(parts) >= 3:
                mo = parts[1]
                if mo not in van_monsters:
                    found["new-monsters"].setdefault(mo, set())
                elif parts[2] == "anim" and rel.endswith(".png"):
                    found["monster-skins"].setdefault(mo, set()).add(parts[-1].split(".sprite.")[-1][:-4])
            elif parts[0] == "dungeons" and rel.endswith(".png"):
                found["environments"].setdefault(parts[1], set()).add(parts[-1])
            elif parts[0] in ("panels", "fe_flow", "overlays", "cursors", "campaign") and rel.endswith(".png"):
                found["ui"].setdefault(parts[0], set()).add(parts[-1])
        for k, d in found.items():
            for what, items in d.items():
                row = {"mod": m.label, "what": what, "path": str(m.path)}
                if items:
                    row["items"] = sorted(items)[:12] if k != "environments" else len(items)
                out[k].append(row)
    if kind:
        if kind not in KINDS:
            raise ArtError(f"kind must be one of {', '.join(KINDS)}")
        out = {kind: out[kind]}
    if query:
        q = query.lower()
        out = {k: [r for r in v if q in r["mod"].lower() or q in r["what"]] for k, v in out.items()}
    counts = {k: len(v) for k, v in out.items()}
    if not full:  # compact: one line per example, no paths (ddforge mods <name> or --full gives them)
        out = {k: [f"{r['what']}: {r['mod']}" + (f" ({', '.join(map(str, r['items'])) if isinstance(r['items'], list) else r['items']})"
                   if r.get('items') else "") for r in v] for k, v in out.items()}
        cap = 6 if len(out) > 1 else 60
        out = {k: v[:cap] + ([f"... {len(v) - cap} more: add words to filter, or --full"] if len(v) > cap else [])
               for k, v in out.items()}
    return {"counts": counts, "examples": out,
            "next": "ddforge art examples <kind> [words]   kinds: " + ", ".join(KINDS)}


# ---- scaffolds --------------------------------------------------------------------------------------

def free_letter(t: Target) -> str:
    used = set(t.skins())
    for c in "EFGHIJKLMNOPQRSTUVWXYZ":
        if c not in used:
            return c
    raise ArtError(f"every skin letter E-Z is taken for {t.cid}")


def copy_skin_files(t: Target, kind: str, src_skin: str | None, dst_root: Path, letter: str | None,
                    only: str | None, game: Path) -> tuple[list[Path], str | None]:
    """Copy the files a reskin replaces into dst_root; returns (files, letter)."""
    copied: list[Path] = []
    if kind == "hero":
        letter = (letter or free_letter(t)).upper()
        src = t.skin_dir(src_skin)
        dst = dst_root / "heroes" / t.cid / f"{t.cid}_{letter}"
        for f in src.rglob("*"):
            if f.is_file() and f.suffix.lower() == ".png" and (not only or fnmatch.fnmatch(f.name.lower(), only)):
                o = dst / f.relative_to(src)
                o.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(f, o)
                copied.append(o)
        return copied, letter
    if kind == "monster":
        for an in t.anims():
            for name, f in t.textures(an, src_skin).items():
                if only and not fnmatch.fnmatch(name.lower(), only):
                    continue
                o = dst_root / "monsters" / t.cid / "anim" / name
                o.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(f, o)
                copied.append(o)
        return copied, None
    d = game / "dungeons" / t.cid
    for f in sorted(d.glob("*.png")):
        if not only or fnmatch.fnmatch(f.name.lower(), only):
            o = dst_root / "dungeons" / t.cid / f.name
            o.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(f, o)
            copied.append(o)
    return copied, None


def preview_icon(t: Target, skin_dir: Path | None, out: Path) -> bool:
    """A 512x512 preview: the new skin's idle (or first) animation."""
    try:
        an = "idle" if "idle" in t.anims() else (t.anims() or [None])[0]
        if an is None:
            return False
        skel, atlas = t.rig(an)
        tex = t.textures(an, str(skin_dir) if skin_dir else None)
        im = art.render(skel, atlas, tex, None, 0.0, 1.0)
        im.thumbnail((480, 480))
        bg = Image.new("RGB", (512, 512), (24, 22, 26))
        bg.paste(im, ((512 - im.width) // 2, (512 - im.height) // 2), im)
        bg.save(out)
        return True
    except (ArtError, OSError, spine.SpineError):
        return False


def monster_brains(game: Path, ids: list[str]) -> list[dict]:
    out = []
    for f in sorted((game / "raid" / "ai").glob("*.monster_brains.json")):
        try:
            j = json.loads(f.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            continue
        out += [b for b in j.get("monster_brains", []) if isinstance(b, dict) and b.get("id") in ids]
    return out


def variant_for_level(game: Path, base: str, letters: list[str], level: int) -> str:
    """The variant letter the game itself spawns for this monster at this dungeon level (A apprentice,
    B veteran, C champion), else the usual tier for the level."""
    count: dict[str, int] = {}
    rx = re.compile(rf"(?<![a-z0-9_]){re.escape(base)}_([A-Za-z])(?![A-Za-z0-9_])")
    for f in (game / "dungeons").glob(f"*/*.{level}.mash.darkest"):
        for m in rx.finditer(f.read_text(encoding="utf-8-sig", errors="replace")):
            if m.group(1).upper() in letters:
                count[m.group(1).upper()] = count.get(m.group(1).upper(), 0) + 1
    if count:
        return max(count, key=lambda k: (count[k], k))
    tier = {1: 0, 2: 0, 3: 1, 4: 1}.get(level, 2)
    return sorted(letters)[min(tier, len(letters) - 1)]


def add_to_dungeon(game: Path, mod: Path, dungeon: str, levels: list[int], base: str, new: str,
                   letters: list[str], chance: int) -> list[str]:
    """Copy the dungeon's encounter tables into the mod with lines that spawn the new monster (the variant
    the base monster uses at that level). Enable All Mods merges these tables across mods."""
    written = []
    for lv in levels:
        src = game / "dungeons" / dungeon / f"{dungeon}.{lv}.mash.darkest"
        if not src.is_file():
            continue
        text = src.read_text(encoding="utf-8-sig", errors="replace").rstrip("\r\n")
        a = f"{new}_{variant_for_level(game, base, letters, lv)}"
        add = [f"hall: .chance {chance} .types {a} {a}", f"room: .chance {chance} .types {a} {a} {a}"]
        o = mod / "dungeons" / dungeon / src.name
        o.parent.mkdir(parents=True, exist_ok=True)
        o.write_text(text + "\n" + "\n".join(add) + "\n", encoding="utf-8")
        written.append(str(o))
    return written


SKIN_STEPS = [
    "ddforge art render {cid} --skin {skin} --anim all -o <out>/sheet.png   (look at it)",
    "recolor:  ddforge art recolor \"{dir}\" --hue 30 --band 300,40   (whole skin, all animations)",
    "AI repaint: ddforge art paintover {cid} --skin {skin} --anim idle -o <work>; repaint <work>/paintover.png "
    "(comfy-forge img2img + -Mask); ddforge art bake <work> <painted.png> -o \"{dir}/anim\" --propagate",
    "by parts: ddforge art unpack {cid} --skin {skin} --anim all -o <parts>; edit; ddforge art pack <parts> "
    "-o \"{dir}/anim\" --sync --alpha-from <parts copy>",
    "ddforge art check \"{mod}\"   then ddforge apply (or launch through Enable All Mods)",
]
