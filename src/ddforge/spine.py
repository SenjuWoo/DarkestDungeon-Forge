"""Spine 2.1 binary skeletons (.skel) and libGDX atlases (.atlas), as Darkest Dungeon ships them.

Stdlib only: parsing, setup/animated pose and world vertices. Drawing lives in `art.py` (Pillow).
Format: spine-libgdx 2.1 SkeletonBinary (big-endian floats, varints, length+1 strings).
"""
from __future__ import annotations

import math
import struct
from dataclasses import dataclass, field
from pathlib import Path

TL_SCALE, TL_ROTATE, TL_TRANSLATE, TL_ATTACHMENT, TL_COLOR, TL_FLIPX, TL_FLIPY = range(7)
ATT_REGION, ATT_BBOX, ATT_MESH, ATT_SKINNED = range(4)


class SpineError(ValueError):
    pass


class _In:
    def __init__(self, b: bytes):
        self.b, self.i = b, 0

    def byte(self) -> int:
        v = self.b[self.i]
        self.i += 1
        return v

    def sbyte(self) -> int:
        v = self.byte()
        return v - 256 if v > 127 else v

    def bool(self) -> bool:
        return self.byte() != 0

    def int32(self) -> int:
        v = struct.unpack_from(">i", self.b, self.i)[0]
        self.i += 4
        return v

    def float(self) -> float:
        v = struct.unpack_from(">f", self.b, self.i)[0]
        self.i += 4
        return v

    def varint(self, positive: bool = True) -> int:
        r = shift = 0
        for _ in range(5):
            c = self.byte()
            r |= (c & 0x7F) << shift
            if not c & 0x80:
                break
            shift += 7
        return r if positive else ((r >> 1) ^ -(r & 1))

    def string(self) -> str | None:
        n = self.varint()
        if n == 0:
            return None
        n -= 1
        out = []
        for _ in range(n):  # n characters, each UTF-8 encoded
            c = self.byte()
            if c < 0x80:
                out.append(c)
            elif c >> 5 == 6:
                out.append(((c & 0x1F) << 6) | (self.byte() & 0x3F))
            else:
                out.append(((c & 0x0F) << 12) | ((self.byte() & 0x3F) << 6) | (self.byte() & 0x3F))
        return "".join(map(chr, out))

    def floats(self) -> list[float]:
        return [self.float() for _ in range(self.varint())]

    def shorts(self) -> list[int]:
        n = self.varint()
        v = list(struct.unpack_from(f">{n}h", self.b, self.i))
        self.i += 2 * n
        return v


@dataclass
class Bone:
    name: str
    parent: int
    x: float
    y: float
    sx: float
    sy: float
    rot: float
    length: float
    flipx: bool = False
    flipy: bool = False
    inherit_scale: bool = True
    inherit_rot: bool = True


@dataclass
class Slot:
    name: str
    bone: int
    color: int
    attachment: str | None
    additive: bool


@dataclass
class Attachment:
    name: str
    path: str
    kind: int
    x: float = 0
    y: float = 0
    sx: float = 1
    sy: float = 1
    rot: float = 0
    w: float = 0
    h: float = 0
    color: int = -1
    uvs: list[float] = field(default_factory=list)
    triangles: list[int] = field(default_factory=list)
    vertices: list[float] = field(default_factory=list)   # mesh: x,y pairs; skinned: raw stream
    hull: int = 0


@dataclass
class Animation:
    name: str
    duration: float
    slots: dict[int, dict[int, list]]     # slot -> timeline type -> frames
    bones: dict[int, dict[int, list]]
    ffd: dict[tuple[int, str], list]       # (slot, attachment) -> [(time, vertices|None)]
    draw_order: list[tuple[float, list[tuple[int, int]]]]
    events: list[tuple[float, int]]


@dataclass
class Skeleton:
    hash: str | None
    version: str | None
    width: float
    height: float
    bones: list[Bone]
    slots: list[Slot]
    skins: dict[str, dict[int, dict[str, Attachment]]]
    events: list[str]
    animations: list[Animation]
    ik: list[dict]

    def attachment(self, slot: int, name: str, skin: str = "default") -> Attachment | None:
        for s in (skin, "default"):
            a = self.skins.get(s, {}).get(slot, {}).get(name)
            if a:
                return a
        return None


def _curve(r: _In) -> None:
    t = r.byte()
    if t == 2:
        r.float(), r.float(), r.float(), r.float()


def _attachment(r: _In, key: str, nonessential: bool) -> Attachment:
    name = r.string() or key
    kind = r.byte()
    if kind == ATT_REGION:
        path = r.string() or name
        a = Attachment(name, path, kind, r.float(), r.float(), r.float(), r.float(), r.float(), r.float(), r.float(),
                       r.int32())
        return a
    if kind == ATT_BBOX:
        return Attachment(name, name, kind, vertices=r.floats())
    if kind in (ATT_MESH, ATT_SKINNED):
        path = r.string() or name
        uvs = r.floats()
        tris = r.shorts()
        if kind == ATT_MESH:
            verts = r.floats()
        else:
            n = r.varint()
            verts = [r.float() for _ in range(n)]
        a = Attachment(name, path, kind, uvs=uvs, triangles=tris, vertices=verts, color=r.int32())
        a.hull = r.varint() * 2  # 2.1.27 writes the hull length always
        if nonessential:
            for _ in range(r.varint()):
                r.varint()
            a.w, a.h = r.float(), r.float()
        return a
    raise SpineError(f"attachment type {kind} at byte {r.i}")


def _skin(r: _In, nonessential: bool) -> dict[int, dict[str, Attachment]] | None:
    n = r.varint()
    if n == 0:
        return None
    out: dict[int, dict[str, Attachment]] = {}
    for _ in range(n):
        slot = r.varint()
        for _ in range(r.varint()):
            key = r.string() or ""
            out.setdefault(slot, {})[key] = _attachment(r, key, nonessential)
    return out


def _vertex_count(a: Attachment | None) -> int:
    if a is None:
        return 0
    if a.kind == ATT_MESH:
        return len(a.vertices)
    if a.kind == ATT_SKINNED:  # weights stream: count, (bone, x, y, w) * count per vertex
        n = i = 0
        v = a.vertices
        while i < len(v):
            c = int(v[i])
            n += c
            i += 1 + 4 * c
        return n * 2
    return 0


def read_skel(data: bytes) -> Skeleton:
    r = _In(data)
    try:
        h, ver = r.string(), r.string()
        w, hgt = r.float(), r.float()
        ne = r.bool()
        if ne:
            r.string()
        bones = []
        for i in range(r.varint()):
            name = r.string() or ""
            parent = r.varint() - 1
            b = Bone(name, parent, r.float(), r.float(), r.float(), r.float(), r.float(), r.float(),
                     r.bool(), r.bool(), r.bool(), r.bool())
            if ne:
                r.int32()
            bones.append(b)
        ik = []
        for _ in range(r.varint()):
            d = {"name": r.string(), "bones": [r.varint() for _ in range(r.varint())]}
            d.update(target=r.varint(), mix=r.float(), bend=r.sbyte())
            ik.append(d)
        slots = [Slot(r.string() or "", r.varint(), r.int32(), r.string(), r.bool()) for _ in range(r.varint())]
        skins: dict[str, dict] = {}
        d = _skin(r, ne)
        if d is not None:
            skins["default"] = d
        for _ in range(r.varint()):
            nm = r.string() or ""
            skins[nm] = _skin(r, ne) or {}
        events = []
        for _ in range(r.varint()):
            events.append(r.string() or "")
            r.varint(False), r.float(), r.string()
        sk = Skeleton(h, ver, w, hgt, bones, slots, skins, events, [], ik)
        skin_names = list(skins)
        for _ in range(r.varint()):
            sk.animations.append(_animation(r, sk, skin_names))
    except (IndexError, struct.error) as e:
        raise SpineError(f"truncated skeleton at byte {r.i}: {e}") from None
    if r.i != len(data):
        raise SpineError(f"parsed {r.i} of {len(data)} bytes; not a Spine 2.1 binary")
    return sk


def _animation(r: _In, sk: Skeleton, skin_names: list[str]) -> Animation:
    name = r.string() or ""
    dur = 0.0
    slots: dict[int, dict[int, list]] = {}
    for _ in range(r.varint()):
        si = r.varint()
        for _ in range(r.varint()):
            t, n = r.byte(), r.varint()
            fr = []
            for k in range(n):
                if t == TL_COLOR:
                    fr.append((r.float(), r.int32()))
                    if k < n - 1:
                        _curve(r)
                elif t == TL_ATTACHMENT:
                    fr.append((r.float(), r.string()))
                else:
                    raise SpineError(f"slot timeline {t} in {name}")
            slots.setdefault(si, {})[t] = fr
            dur = max(dur, fr[-1][0] if fr else 0)
    bones: dict[int, dict[int, list]] = {}
    for _ in range(r.varint()):
        bi = r.varint()
        for _ in range(r.varint()):
            t, n = r.byte(), r.varint()
            fr = []
            for k in range(n):
                if t == TL_ROTATE:
                    fr.append((r.float(), r.float()))
                elif t in (TL_TRANSLATE, TL_SCALE):
                    fr.append((r.float(), r.float(), r.float()))
                elif t in (TL_FLIPX, TL_FLIPY):
                    fr.append((r.float(), r.bool()))
                    continue
                else:
                    raise SpineError(f"bone timeline {t} in {name}")
                if k < n - 1:
                    _curve(r)
            bones.setdefault(bi, {})[t] = fr
            dur = max(dur, fr[-1][0] if fr else 0)
    for _ in range(r.varint()):  # IK
        r.varint()
        n = r.varint()
        for k in range(n):
            dur = max(dur, r.float())
            r.float(), r.sbyte()
            if k < n - 1:
                _curve(r)
    ffd: dict[tuple[int, str], list] = {}
    for _ in range(r.varint()):
        skin = skin_names[r.varint()]
        for _ in range(r.varint()):
            si = r.varint()
            for _ in range(r.varint()):
                an = r.string() or ""
                att = sk.attachment(si, an, skin)
                vc = _vertex_count(att)
                n = r.varint()
                fr = []
                for k in range(n):
                    t = r.float()
                    end = r.varint()
                    if end == 0:
                        verts = None
                    else:
                        verts = [0.0] * vc
                        start = r.varint()
                        for v in range(start, start + end):
                            val = r.float()
                            if v < vc:
                                verts[v] = val
                    fr.append((t, verts))
                    if k < n - 1:
                        _curve(r)
                ffd[(si, an)] = fr
                dur = max(dur, fr[-1][0] if fr else 0)
    order = []
    for _ in range(r.varint()):
        offs = [(r.varint(), r.varint()) for _ in range(r.varint())]
        t = r.float()
        order.append((t, offs))
        dur = max(dur, t)
    evs = []
    for _ in range(r.varint()):
        t = r.float()
        e = r.varint()
        r.varint(False), r.float()
        if r.bool():
            r.string()
        evs.append((t, e))
        dur = max(dur, t)
    return Animation(name, dur, slots, bones, ffd, order, evs)


# ---- atlas ---------------------------------------------------------------------

@dataclass
class Region:
    name: str
    page: str
    rotate: bool
    x: int
    y: int
    w: int          # packed size before rotation (as written in the atlas)
    h: int
    ow: int         # original (untrimmed) size
    oh: int
    offx: int
    offy: int
    index: int = -1


@dataclass
class Page:
    name: str
    w: int
    h: int
    header: list[str]


def read_atlas(text: str) -> tuple[list[Page], list[Region]]:
    pages: list[Page] = []
    regions: list[Region] = []
    lines = text.splitlines()
    i = 0
    page: Page | None = None
    while i < len(lines):
        ln = lines[i]
        if not ln.strip():
            page = None
            i += 1
            continue
        if page is None:
            page = Page(ln.strip(), 0, 0, [])
            pages.append(page)
            i += 1
            while i < len(lines) and ":" in lines[i] and not lines[i].startswith(" ") and lines[i].strip():
                k, v = lines[i].split(":", 1)
                page.header.append(lines[i].rstrip())
                if k.strip() == "size":
                    page.w, page.h = (int(x) for x in v.split(","))
                i += 1
            continue
        name = ln.strip()
        props: dict[str, str] = {}
        i += 1
        while i < len(lines) and lines[i].startswith((" ", "\t")):
            k, v = lines[i].split(":", 1)
            props[k.strip()] = v.strip()
            i += 1
        num = lambda k, d="0, 0": [int(x) for x in props.get(k, d).split(",")]
        x, y = num("xy")
        w, h = num("size")
        ow, oh = num("orig", f"{w}, {h}")
        ox, oy = num("offset")
        rot = props.get("rotate", "false").lower() == "true"
        regions.append(Region(name, page.name, rot, x, y, w, h, ow, oh, ox, oy, int(props.get("index", "-1"))))
    return pages, regions


def write_atlas(pages: list[Page], regions: list[Region]) -> str:
    out: list[str] = []
    for p in pages:
        out += ["", p.name] + p.header
        for r in regions:
            if r.page != p.name:
                continue
            out += [r.name, f"  rotate: {'true' if r.rotate else 'false'}", f"  xy: {r.x}, {r.y}",
                    f"  size: {r.w}, {r.h}", f"  orig: {r.ow}, {r.oh}", f"  offset: {r.offx}, {r.offy}",
                    f"  index: {r.index}"]
    return "\n".join(out) + "\n"


# ---- pose ----------------------------------------------------------------------

def _sample(frames: list, t: float):
    """Linear sample of (time, *values) frames at t (curves read as linear: good for previews)."""
    if not frames:
        return None
    if t <= frames[0][0]:
        return frames[0][1:]
    if t >= frames[-1][0]:
        return frames[-1][1:]
    for a, b in zip(frames, frames[1:]):
        if a[0] <= t <= b[0]:
            f = (t - a[0]) / (b[0] - a[0]) if b[0] > a[0] else 0
            return tuple(x + (y - x) * f for x, y in zip(a[1:], b[1:]))
    return frames[-1][1:]


def _step(frames: list, t: float):
    cur = None
    for fr in frames:
        if fr[0] <= t + 1e-6:
            cur = fr
    return cur


@dataclass
class Pose:
    world: list[tuple[float, float, float, float, float, float]]  # m00, m01, m10, m11, x, y
    attachments: list[str | None]
    colors: list[int]
    order: list[int]
    ffd: dict[tuple[int, str], list[float]]


def pose(sk: Skeleton, anim: Animation | None = None, t: float = 0.0) -> Pose:
    loc = [[b.x, b.y, b.rot, b.sx, b.sy] for b in sk.bones]
    att = [s.attachment for s in sk.slots]
    col = [s.color for s in sk.slots]
    order = list(range(len(sk.slots)))
    ffd: dict[tuple[int, str], list[float]] = {}
    if anim:
        for bi, tls in anim.bones.items():
            b = sk.bones[bi]
            if TL_ROTATE in tls:
                fr = tls[TL_ROTATE]
                v = _sample_angle(fr, t)
                loc[bi][2] = b.rot + v
            if TL_TRANSLATE in tls:
                v = _sample(tls[TL_TRANSLATE], t)
                loc[bi][0], loc[bi][1] = b.x + v[0], b.y + v[1]
            if TL_SCALE in tls:
                v = _sample(tls[TL_SCALE], t)
                loc[bi][3], loc[bi][4] = b.sx * v[0], b.sy * v[1]
        for si, tls in anim.slots.items():
            if TL_ATTACHMENT in tls:
                fr = _step(tls[TL_ATTACHMENT], t) or tls[TL_ATTACHMENT][0]
                att[si] = fr[1]
            if TL_COLOR in tls:
                fr = _step(tls[TL_COLOR], t) or tls[TL_COLOR][0]
                col[si] = fr[1]
        for key, fr in anim.ffd.items():
            cur = _step(fr, t) or fr[0]
            if cur[1] is not None:
                ffd[key] = cur[1]
        if anim.draw_order:
            fr = _step(anim.draw_order, t)
            if fr and fr[1]:
                order = _apply_order(len(sk.slots), fr[1])
    world: list[tuple[float, float, float, float, float, float]] = []
    wrot: list[float] = []
    wsc: list[tuple[float, float]] = []
    for i, b in enumerate(sk.bones):
        x, y, rot, sx, sy = loc[i]
        if b.parent >= 0:
            p = world[b.parent]
            wx = x * p[0] + y * p[1] + p[4]
            wy = x * p[2] + y * p[3] + p[5]
            psx, psy = wsc[b.parent]
            sc = (psx * sx, psy * sy) if b.inherit_scale else (sx, sy)
            r = wrot[b.parent] + rot if b.inherit_rot else rot
        else:
            wx, wy, sc, r = x, y, (sx, sy), rot
        c, s = math.cos(math.radians(r)), math.sin(math.radians(r))
        world.append((c * sc[0], -s * sc[1], s * sc[0], c * sc[1], wx, wy))
        wrot.append(r)
        wsc.append(sc)
    return Pose(world, att, col, order, ffd)


def _sample_angle(fr: list, t: float) -> float:
    if t <= fr[0][0]:
        return fr[0][1]
    if t >= fr[-1][0]:
        return fr[-1][1]
    for a, b in zip(fr, fr[1:]):
        if a[0] <= t <= b[0]:
            d = (b[1] - a[1] + 180) % 360 - 180
            f = (t - a[0]) / (b[0] - a[0]) if b[0] > a[0] else 0
            return a[1] + d * f
    return fr[-1][1]


def _apply_order(n: int, offsets: list[tuple[int, int]]) -> list[int]:
    out = [-1] * n
    unchanged = []
    orig = 0
    for slot, off in offsets:
        while orig != slot:
            unchanged.append(orig)
            orig += 1
        out[orig + off] = orig
        orig += 1
    while orig < n:
        unchanged.append(orig)
        orig += 1
    ui = len(unchanged) - 1
    for i in range(n - 1, -1, -1):
        if out[i] == -1:
            out[i] = unchanged[ui]
            ui -= 1
    return out


def world_vertices(sk: Skeleton, p: Pose, slot: int, a: Attachment, region: Region | None) -> list[tuple[float, float]]:
    """Attachment vertices in skeleton space (y up)."""
    bone = p.world[sk.slots[slot].bone]
    m00, m01, m10, m11, bx, by = bone
    if a.kind == ATT_REGION:
        w, h = a.w, a.h
        rw, rh, ox, oy, ow, oh = (region.ow, region.oh, region.offx, region.offy, region.ow, region.oh) if region else (w, h, 0, 0, w, h)
        pw, ph = (region.w, region.h) if region else (w, h)  # trimmed size, upright
        sxr, syr = (w / ow if ow else 1), (h / oh if oh else 1)
        lx = -w / 2 * a.sx + ox * sxr * a.sx
        ly = -h / 2 * a.sy + oy * syr * a.sy
        lx2 = lx + pw * sxr * a.sx
        ly2 = ly + ph * syr * a.sy
        c, s = math.cos(math.radians(a.rot)), math.sin(math.radians(a.rot))
        pts = [(lx, ly), (lx, ly2), (lx2, ly2), (lx2, ly)]   # BL, TL, TR, BR
        out = []
        for x, y in pts:
            rx, ry = x * c - y * s + a.x, x * s + y * c + a.y
            out.append((rx * m00 + ry * m01 + bx, rx * m10 + ry * m11 + by))
        return out
    if a.kind == ATT_MESH:
        v = p.ffd.get((slot, a.name)) or None
        base = a.vertices
        if v is not None:
            base = [x + d for x, d in zip(a.vertices, v)]
        return [(base[i] * m00 + base[i + 1] * m01 + bx, base[i] * m10 + base[i + 1] * m11 + by)
                for i in range(0, len(base), 2)]
    if a.kind == ATT_SKINNED:
        d = p.ffd.get((slot, a.name))
        out = []
        v = a.vertices
        i = f = 0
        while i < len(v):
            n = int(v[i])
            i += 1
            wx = wy = 0.0
            for _ in range(n):
                bi, vx, vy, wt = int(v[i]), v[i + 1], v[i + 2], v[i + 3]
                if d is not None:
                    vx, vy = vx + d[f], vy + d[f + 1]
                f += 2
                b = p.world[bi]
                wx += (vx * b[0] + vy * b[1] + b[4]) * wt
                wy += (vx * b[2] + vy * b[3] + b[5]) * wt
                i += 4
            out.append((wx, wy))
        return out
    return []


def region_uvs(a: Attachment, region: Region, page: tuple[int, int]) -> list[tuple[float, float]]:
    """Texture coordinates in page pixels (y down), matching world_vertices order."""
    if a.kind == ATT_REGION:
        x, y = region.x, region.y
        w, h = region.w, region.h
        if region.rotate:  # packed 90 degrees counter-clockwise: page area is h x w
            return [(x + h, y + w), (x, y + w), (x, y), (x + h, y)]
        return [(x, y + h), (x, y), (x + w, y), (x + w, y + h)]
    uv = a.uvs
    pw, ph = (region.h, region.w) if region.rotate else (region.w, region.h)
    out = []
    for i in range(0, len(uv), 2):
        u, v = uv[i], uv[i + 1]
        if region.rotate:
            out.append((region.x + v * region.h, region.y + (1 - u) * region.w))
        else:
            out.append((region.x + u * region.w, region.y + v * region.h))
    return out


def load(skel: Path) -> Skeleton:
    return read_skel(skel.read_bytes())
