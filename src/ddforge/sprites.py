"""Spine sprite consistency: every texture must fit the atlas (rig) the game actually loads.

The game loads one skeleton + atlas per class and animation (`heroes/<c>/anim/<c>.sprite.<a>.skel/.atlas`)
and takes only the texture from each skin folder (`heroes/<c>/<skin>/anim/<c>.sprite.<a>.png`). A mod that
replaces the rig (a body replacer) therefore breaks every skin drawn for another rig: the game cuts that
texture with the wrong regions and the sprite shows up smeared. The same happens when an atlas comes from one
mod and its texture or skeleton from another.

A texture fits an atlas page when it has the page's aspect ratio (mods often ship 2x/4x textures for a
smaller declared size). That rule holds for all 2672 vanilla textures. For each misfit the fix is the
highest-priority version of the same file that fits, else the rig owner's own texture for that animation
(same skin when it has one), so nothing renders smeared. Classes listed in `vanilla_rigs` keep the game's
rig instead, which keeps skins drawn for the vanilla body correct.
"""
from __future__ import annotations

import struct
from functools import lru_cache
from dataclasses import dataclass, field
from pathlib import Path

PNG_SIG = b"\x89PNG\r\n\x1a\n"


@dataclass
class Finding:
    file: str
    owner: str
    rig: str
    rig_owner: str
    detail: str
    fixed_with: str | None

    def as_dict(self) -> dict:
        return self.__dict__.copy()


@dataclass
class Result:
    findings: list[Finding] = field(default_factory=list)
    place: dict[str, Path] = field(default_factory=dict)  # rel -> file to copy into the patch
    rigs_reset: list[str] = field(default_factory=list)


@lru_cache(maxsize=None)
def png_size(path: Path) -> tuple[int, int] | None:
    try:
        with open(path, "rb") as f:
            b = f.read(24)
    except OSError:
        return None
    if len(b) < 24 or b[:8] != PNG_SIG:
        return None
    return struct.unpack(">II", b[16:24])


@lru_cache(maxsize=None)
def atlas_pages(path: Path) -> tuple[tuple[str, tuple[int, int]], ...]:
    """[(page png name lowercased, declared size)] of a Spine text atlas."""
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    out = []
    for i, line in enumerate(lines[:-1]):
        s = line.strip()
        nxt = lines[i + 1].strip()
        if s.lower().endswith(".png") and nxt.startswith("size:"):
            try:
                w, h = (int(x) for x in nxt.split(":", 1)[1].split(","))
            except ValueError:
                continue
            out.append((s.lower(), (w, h)))
    return tuple(out)


def fits(tex: tuple[int, int] | None, page: tuple[int, int]) -> bool:
    if not tex or page[0] <= 0 or page[1] <= 0:
        return True  # unreadable: do not guess
    tw, th = tex
    pw, ph = page
    return abs(tw * ph - th * pw) <= 0.02 * tw * ph and tw >= pw * 0.24


def _textures(atlas_rel: str, page: str, effective, by_name: dict[str, list[str]]) -> list[str]:
    parts = atlas_rel.split("/")
    d = "/".join(parts[:-1])
    out = [f"{d}/{page}"] if f"{d}/{page}" in effective else []
    if len(parts) >= 3 and parts[-2] == "anim":  # <base>/anim/x.atlas: skins live in <base>/<skin>/anim/
        base = "/".join(parts[:-2]) + "/"
        for rel in by_name.get(page, []):
            if rel.startswith(base) and rel in effective:
                mid = rel[len(base):].split("/")
                # skin folders: <base>_<x> (vestal_a, vestal_o) and mod variants such as A_vixen_A
                if len(mid) == 3 and mid[1] == "anim" and mid[0] != "anim" and parts[-3] in mid[0]:
                    out.append(rel)
    return out


def run(versions: dict[str, list[tuple[Path, str]]], vanilla_rigs: set[str] | None = None) -> Result:
    """versions: rel -> [(file, origin)] lowest priority first (vanilla, repair, mods); the last one is what
    the game loads. Only sprite files (.atlas, .skel, .png) are needed."""
    res = Result()
    vanilla_rigs = {c.lower() for c in (vanilla_rigs or set())}
    effective = {r: v[-1] for r, v in versions.items() if v}
    by_name: dict[str, list[str]] = {}
    for r in versions:
        if r.endswith(".png"):
            by_name.setdefault(r.rsplit("/", 1)[-1], []).append(r)

    def is_vanilla(origin: str) -> bool:
        return origin == "base" or origin.startswith("dlc:")

    # 1. classes that keep the game's rig: put the vanilla atlas + skeleton back
    for rel, vs in versions.items():
        parts = rel.split("/")
        if rel.endswith((".atlas", ".skel")) and len(parts) == 4 and parts[0] == "heroes" and parts[2] == "anim" \
                and parts[1] in vanilla_rigs and not is_vanilla(vs[-1][1]):
            van = [v for v in vs if is_vanilla(v[1])]
            if van:
                res.place[rel] = van[-1][0]
                effective[rel] = van[-1]
                res.rigs_reset.append(rel)

    # 2. skeleton and atlas of one animation from one source
    for rel in list(effective):
        if not rel.endswith(".atlas"):
            continue
        skel = rel[:-6] + ".skel"
        if skel not in effective:
            continue
        a_org, s_org = effective[rel][1], effective[skel][1]
        if a_org == s_org:
            continue
        both = [o for o in (a_org, s_org) if any(v[1] == o for v in versions[rel]) and any(v[1] == o for v in versions[skel])]
        if not both:
            continue
        # the later one in the load order (higher priority) decides when it ships both
        hi = max(both, key=lambda o: max(i for i, v in enumerate(versions[rel]) if v[1] == o))
        for r in (rel, skel):
            if effective[r][1] != hi:
                src = next(v for v in reversed(versions[r]) if v[1] == hi)
                res.findings.append(Finding(r, effective[r][1], rel, hi,
                                            "skeleton and atlas came from different mods; the pair from the "
                                            "higher-priority mod that ships both is used", hi))
                res.place[r] = src[0]
                effective[r] = src

    # 3. every texture fits the atlas the game loads
    modded = {r for r, v in versions.items() if any(not is_vanilla(o) for _p, o in v)}
    for rel, (apath, aorigin) in list(effective.items()):
        if not rel.endswith(".atlas"):
            continue
        guess = rel.rsplit("/", 1)[1][:-6] + ".png"  # the page is named after the atlas in practice
        if is_vanilla(aorigin) and rel not in res.place and \
                not any(t in modded for t in _textures(rel, guess, effective, by_name)):
            continue
        pages = atlas_pages(apath)
        texs_by_page = {pg: _textures(rel, pg, effective, by_name) for pg, _sz in pages}
        involved = [aorigin] + [effective[t][1] for ts in texs_by_page.values() for t in ts]
        if all(is_vanilla(o) for o in involved):
            continue
        for page, size in pages:
            for t in texs_by_page.get(page, []):
                tpath, torigin = effective[t]
                if fits(png_size(tpath), size):
                    continue
                if torigin == aorigin:  # the mod's own texture against its own atlas: its bug, not a conflict
                    tw = png_size(tpath)
                    res.findings.append(Finding(t, torigin, rel, aorigin,
                                                f"the mod's own texture ({tw[0]}x{tw[1]}) does not match its own atlas "
                                                f"(page {size[0]}x{size[1]}); left as shipped", None))
                    continue
                fix = next((v for v in reversed(versions[t]) if fits(png_size(v[0]), size)), None)
                if fix is None:  # the rig owner's own texture for this animation, same skin first
                    own = [r for r in _textures(rel, page, versions, by_name)
                           if any(x[1] == aorigin for x in versions[r])]
                    own.sort(key=lambda r: (r.split("/")[-3] != t.split("/")[-3], r))
                    for r in own:
                        cand = next((v for v in reversed(versions[r]) if v[1] == aorigin), None)
                        if cand and fits(png_size(cand[0]), size):
                            fix = cand
                            break
                if fix:
                    res.place[t] = fix[0]
                tw = png_size(tpath)
                res.findings.append(Finding(
                    t, torigin, rel, aorigin,
                    f"texture {tw[0]}x{tw[1] if tw else '?'} was drawn for another rig than {aorigin}'s "
                    f"atlas (page {size[0]}x{size[1]}); in game it shows smeared" if tw else
                    "texture unreadable", f"{fix[1]}" if fix else None))
    return res
