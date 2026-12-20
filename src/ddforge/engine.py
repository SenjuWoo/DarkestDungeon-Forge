"""Enable-all planner: dedupe, priority order, same-path merges, repair, profile.

plan() reads only. apply() writes the generated patch + repair mods into
<game>/mods, the -mod_profile JSON, and (optionally) the mod list of saves.
Priority order is top-first: index 0 has the highest priority, matching the
official Mod Manager ("top has highest priority") and the game's
-mod_profile / applied_ugcs_1_0 order.
"""
from __future__ import annotations

import configparser
import dataclasses
import fnmatch
import json
import os
import re
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path

from . import dson, merge, sprites, validate
from .mods import LOCAL, OPTIONAL_DIR, STEAM, Mod, scan_all, top_dirs, vanilla_index, virtual_path
from .paths import Paths, profiles

PATCH_DIR = "zz_EnableAllMods_Patch"
REPAIR_DIR = "zz_EnableAllMods_Repaired"
PATCH_TITLE = "Enable All Mods - Compatibility Patch"
REPAIR_TITLE = "Enable All Mods - Repaired Mods"
MARKER = ".ddforge_generated"
TIER = {"top": 0, "patch": 1, "visual": 2, "content": 3, "library": 4, "bottom": 5}

DEFAULT_CONFIG = """\
; Enable All Mods settings. Lines starting with ; are comments.
; A mod can be named by local folder name, Workshop id, or title (wildcards * ? allowed).

[general]
; drop the older copy when the same mod is installed twice (Nexus/Vortex + Workshop)
dedupe = true
; which copy to keep: newest | steam | local
prefer = newest
; build the compatibility patch that merges files two mods both replace
merge = true
; rebuild mis-packaged local mods (wrong folder root, loose files) into a repaired mod
repair = true
; also take files from folders named optional/alternative/variants when repairing
repair_optional = false
; also write the mod list into existing campaign saves (not needed: the game records it on load)
patch_saves = false
; remove references to buffs/effects/items no installed file defines (they assert or crash the game)
validate = true
; DLC features to count as on when validating: auto = the ones every campaign save has on | all
dlc_features = auto
; replace skin textures drawn for another rig (they show up smeared) with ones that fit the rig in use
sprites = true
; leave out skin-only mods whose skins cannot show their own art with the rig in use (otherwise they
; would show another skin's body under their own portrait)
drop_broken_skins = true

[vanilla_rigs]
; hero classes that keep the game's own skeleton/atlas, one per line (e.g. vestal). A body-replacer mod
; changes the rig for every skin of a class; listing the class here keeps skins drawn for the vanilla
; body (most skin mods) correct instead, and puts vanilla textures in place of the body replacer's.

[prefer_rigs]
; class = mod   use that mod's rig (body) for the class even when more skin mods need another one,
; e.g.  vestal = Overly Sexualized Vestal . By default the rig most mods' skins were drawn for wins.

[exclude]
; mods never enabled, one per line

[top]
; always highest priority, first line wins over later lines

[bottom]
; always lowest priority

[order]
; one rule per line: A > B  means A wins over B
"""


@dataclass
class Config:
    dedupe: bool = True
    prefer: str = "newest"
    merge: bool = True
    repair: bool = True
    repair_optional: bool = False
    patch_saves: bool = False
    validate: bool = True
    sprites: bool = True
    dlc_features: str = "auto"
    vanilla_rigs: list[str] = field(default_factory=list)
    prefer_rigs: dict[str, str] = field(default_factory=dict)
    drop_broken_skins: bool = True
    drop: list[str] = field(default_factory=list)  # internal: mod labels left out by the sprite check
    exclude: list[str] = field(default_factory=list)
    top: list[str] = field(default_factory=list)
    bottom: list[str] = field(default_factory=list)
    order: list[tuple[str, str]] = field(default_factory=list)

    @classmethod
    def load(cls, path: Path | None) -> "Config":
        c = cls()
        if not path or not path.is_file():
            return c
        cp = configparser.ConfigParser(allow_no_value=True, delimiters=("=",), comment_prefixes=(";", "#"),
                                       inline_comment_prefixes=None, strict=False)
        cp.optionxform = str  # keep case
        cp.read(path, encoding="utf-8-sig")
        g = cp["general"] if cp.has_section("general") else {}
        for k in ("dedupe", "merge", "repair", "repair_optional", "patch_saves", "validate", "sprites",
                  "drop_broken_skins"):
            if k in g:
                setattr(c, k, str(g[k]).strip().lower() in ("1", "true", "yes", "on"))
        if "dlc_features" in g:
            c.dlc_features = str(g["dlc_features"]).strip().lower()
        if "prefer" in g:
            c.prefer = str(g["prefer"]).strip().lower()
        for sec in ("exclude", "top", "bottom", "vanilla_rigs"):
            if cp.has_section(sec):
                setattr(c, sec, [k.strip() for k in cp[sec].keys() if k.strip()])
        if cp.has_section("prefer_rigs"):
            c.prefer_rigs = {k.strip().lower(): (v or "").strip() for k, v in cp["prefer_rigs"].items()
                             if k.strip() and (v or "").strip()}
        if cp.has_section("order"):
            for k in cp["order"].keys():
                if ">" in k:
                    a, b = k.split(">", 1)
                    c.order.append((a.strip(), b.strip()))
        return c


def matches(mod: Mod, pat: str) -> bool:
    p = pat.lower()
    return any(fnmatch.fnmatchcase(x.lower(), p) for x in (mod.name, mod.title, mod.folder, mod.published_id or ""))


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


@dataclass
class Plan:
    paths: Paths
    config: Config
    mods: list[Mod]
    order: list[Mod] = field(default_factory=list)  # enabled, top (highest priority) first
    excluded: list[dict] = field(default_factory=list)
    dropped: list[dict] = field(default_factory=list)  # skin mods left out: their skins cannot show
    duplicates: list[dict] = field(default_factory=list)
    empty: list[dict] = field(default_factory=list)
    merges: dict[str, list[Mod]] = field(default_factory=dict)  # rel -> mods low->high
    merge_failures: list[dict] = field(default_factory=list)
    overrides: list[dict] = field(default_factory=list)
    identical: int = 0
    repair: dict[str, tuple[Path, str]] = field(default_factory=dict)  # vpath -> (src, from)
    unrepaired: list[dict] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    validation: "validate.Result | None" = None
    features: set[str] | None = None
    dlc_requirements: dict[str, set[str]] = field(default_factory=dict)  # feature -> mods that replace its files
    sprites: "sprites.Result | None" = None
    save_risks: list[dict] = field(default_factory=list)  # campaigns with heroes of classes no mod defines

    def has_patch(self) -> bool:
        return bool(self.merges or (self.validation and self.validation.fixes) or (self.sprites and self.sprites.place))

    def profile(self, include_generated: bool = True) -> dict:
        mods = []
        if include_generated and self.has_patch():
            mods.append({"name": PATCH_TITLE, "source": LOCAL})
        mods += [m.entry() for m in self.order]
        if include_generated and self.repair:
            # repaired files belong to mis-packaged local mods: content priority, below real mods
            mods.append({"name": REPAIR_TITLE, "source": LOCAL})
        return {"version": 1, "mods": mods}

    def summary(self) -> dict:
        return {
            "installed": len(self.mods),
            "enabled": len(self.order),
            "excluded": len(self.excluded),
            "skin_mods_left_out": len(self.dropped),
            "duplicates_dropped": len(self.duplicates),
            "empty_or_broken": len(self.empty),
            "merged_files": len(self.merges),
            "merge_failures": len(self.merge_failures),
            "whole_file_overrides": len(self.overrides),
            "identical_overlaps": self.identical,
            "repaired_files": len(self.repair),
            "unrepaired_files": len(self.unrepaired),
            "broken_references_removed": sum(f.fixed for f in self.validation.findings) if self.validation else 0,
            "needs_attention": sum(not f.fixed for f in self.validation.findings) if self.validation else 0,
            "files_fixed": len(self.validation.fixes) if self.validation else 0,
            "sprite_textures_fixed": len(self.sprites.place) if self.sprites else 0,
        }


# ---- duplicate detection -----------------------------------------------------

def _overlap(a: Mod, b: Mod) -> tuple[int, int]:
    shared = set(a.files) & set(b.files)
    same = sum(1 for r in shared if a.files[r].size == b.files[r].size and a.files[r].digest() == b.files[r].digest())
    return len(shared), same


def _newer(a: Mod, b: Mod) -> Mod:
    """Mod whose differing shared files are newer; ties fall to the larger mod."""
    shared = set(a.files) & set(b.files)
    diff = [r for r in shared if a.files[r].size != b.files[r].size or a.files[r].digest() != b.files[r].digest()]
    ta = max((a.files[r].mtime for r in diff), default=a.newest)
    tb = max((b.files[r].mtime for r in diff), default=b.newest)
    if abs(ta - tb) > 60:
        return a if ta > tb else b
    return a if len(a.files) >= len(b.files) else b


def find_duplicates(mods: list[Mod], prefer: str) -> list[dict]:
    by_path: dict[str, list[int]] = {}
    for i, m in enumerate(mods):
        for r in m.files:
            by_path.setdefault(r, []).append(i)
    pairs: dict[tuple[int, int], int] = {}
    for idxs in by_path.values():
        if 1 < len(idxs) <= 60:
            for x in range(len(idxs)):
                for y in range(x + 1, len(idxs)):
                    pairs[(idxs[x], idxs[y])] = pairs.get((idxs[x], idxs[y]), 0) + 1
    dropped: set[int] = set()
    out = []
    cand = []
    for (i, j), n in pairs.items():
        a, b = mods[i], mods[j]
        la, lb = len(a.files), len(b.files)
        if min(la, lb) < 2:
            continue
        same_id = bool(a.published_id and a.published_id in (b.name, b.published_id)) or \
            bool(b.published_id and b.published_id in (a.name, a.published_id))
        if same_id or n / la >= 0.6 or n / lb >= 0.6:
            cand.append((i, j, same_id))
    for i, j, same_id in sorted(cand, key=lambda t: (mods[t[0]].label, mods[t[1]].label)):
        if i in dropped or j in dropped:
            continue
        a, b = mods[i], mods[j]
        shared, same = _overlap(a, b)
        if not shared:
            continue
        mutual = shared / len(a.files) >= 0.6 and shared / len(b.files) >= 0.6
        ident = same / shared
        same_title = _norm(a.title) == _norm(b.title) and shared / min(len(a.files), len(b.files)) >= 0.5
        if same_id or (mutual and ident >= 0.5) or same_title:
            if prefer == "steam" and a.source != b.source:
                keep = a if a.source == STEAM else b
            elif prefer == "local" and a.source != b.source:
                keep = a if a.source == LOCAL else b
            elif ident == 1.0 and len(a.files) == len(b.files) and a.source != b.source:
                keep = a if a.source == STEAM else b  # identical copies: Workshop updates itself
            else:
                keep = _newer(a, b)
            drop = b if keep is a else a
            dropped.add(j if keep is a else i)
            out.append({"dropped": drop.label, "kept": keep.label, "shared_files": shared,
                        "identical_share": round(ident, 2), "reason": "same id" if same_id else "same mod installed twice"})
        elif shared / min(len(a.files), len(b.files)) >= 0.95 and ident >= 0.95:
            small, big = (a, b) if len(a.files) <= len(b.files) else (b, a)
            dropped.add(mods.index(small))
            out.append({"dropped": small.label, "kept": big.label, "shared_files": shared,
                        "identical_share": round(ident, 2), "reason": "fully contained in a larger mod"})
    return out


# ---- ordering ---------------------------------------------------------------

def order_mods(mods: list[Mod], cfg: Config, collide: dict[tuple, int]) -> list[Mod]:
    def tier(m: Mod) -> int:
        for i, p in enumerate(cfg.top):
            if matches(m, p):
                return -100 + i
        for i, p in enumerate(cfg.bottom):
            if matches(m, p):
                return 100 + i
        return TIER.get(m.kind, 3)

    ordered = sorted(mods, key=lambda m: (tier(m), _norm(m.title), m.source, m.name))
    # add-on above its base: "Vixen NSFW" above "The Vixen" when they collide
    rules: list[tuple[Mod, Mod]] = []
    for a in mods:
        na = _norm(a.title)
        for b in mods:
            nb = _norm(b.title).removeprefix("the ").strip()
            if a is not b and len(nb) >= 4 and nb in na and len(na) > len(_norm(b.title)) and collide.get((id(a), id(b))):
                rules.append((a, b))
    for pa, pb in cfg.order:
        for a in mods:
            for b in mods:
                if a is not b and matches(a, pa) and matches(b, pb):
                    rules.append((a, b))
    for _ in range(3):  # a few relaxation passes; user rules come last so they win
        for a, b in rules:
            ia, ib = ordered.index(a), ordered.index(b)
            if ia > ib:
                ordered.pop(ia)
                ordered.insert(ib, a)
    return ordered


# ---- plan ------------------------------------------------------------------

def plan(paths: Paths, cfg: Config) -> Plan:
    """Plan the load; skin-only mods whose skins cannot show under the rigs in use are left out and the
    plan is redone without them. Leaving one out can change the body chosen for a class, so this repeats
    until nothing more is left out (bounded by the number of mods)."""
    dropped: list[dict] = []
    while True:
        p = _plan_once(paths, cfg)
        new = _broken_skin_mods(p) if (cfg.drop_broken_skins and p.sprites) else []
        new = [d for d in new if d["mod"] not in cfg.drop]
        if not new:
            p.dropped = dropped
            return p
        dropped += new
        cfg = dataclasses.replace(cfg, drop=cfg.drop + [d["mod"] for d in new])


def _broken_skin_mods(p: Plan) -> list[dict]:
    """Skin-only mods where at least half of their skins cannot show their own art."""
    out = []
    rig_owner = p.sprites.rig_owner
    for m in p.order:
        skins = p.sprites.skins.get(m.label)
        if not skins:
            continue
        broken = {k: v for k, v in skins.items() if v}
        if not broken or len(broken) * 2 < len(skins):
            continue
        skin_only = True
        for r in m.files:
            parts = r.split("/")
            if len(parts) >= 4 and parts[0] == "heroes" and parts[2] != "anim":
                continue  # skin folders, fx, portraits
            if len(parts) == 3 and parts[0] == "heroes" and r.endswith(".png"):
                continue  # guild header and other class images
            if len(parts) == 4 and parts[0] == "heroes" and parts[2] == "anim" and rig_owner.get(r) != m.label:
                continue  # its rig is not the one used
            skin_only = False
            break
        if not skin_only:
            continue
        users = sorted({p.sprites.rig_owner.get(f"heroes/{k.split('/')[1]}/anim/{a}.atlas", "?")
                        for k, anims in broken.items() for a in anims})
        keep = []
        for c in sorted({k.split("/")[1] for k in broken}):
            bodies = None
            for k in broken:
                if k.split("/")[1] == c:
                    b = set(p.sprites.skin_bodies.get(k, []))
                    bodies = b if bodies is None else bodies & b
            for b in sorted(bodies or []):
                keep.append(f"{c} = {b if b == 'base' else next((x.title for x in p.order if x.label == b), b)}")
        out.append({"mod": m.label, "broken_skins": sorted(k.split("/")[2] for k in broken),
                    "keep_with": keep,
                    "skins": len(skins), "rig_in_use": users,
                    "why": f"{len(broken)} of {len(skins)} skins were drawn for another body than the one in use "
                           f"({', '.join(users)[:120]}); in game they would show another skin's body"})
    return out


def _plan_once(paths: Paths, cfg: Config) -> Plan:
    all_mods, loose = scan_all(paths)
    mods = [m for m in all_mods if not (m.path / MARKER).exists()]
    p = Plan(paths=paths, config=cfg, mods=mods)
    tops = top_dirs(paths.game)
    active: list[Mod] = []
    for m in mods:
        if any(matches(m, pat) for pat in cfg.exclude):
            p.excluded.append({"mod": m.label})
            continue
        if m.label in cfg.drop:
            continue
        active.append(m)
    # repair candidates: local mods with no loadable content, plus loose root files
    if cfg.repair and paths.game:
        vidx = vanilla_index(paths.game, tops)
        for m in list(active):
            if m.source != LOCAL:
                continue
            if m.files:  # valid mod that also ships dlc/<id>/... paths: add their virtual copies
                for rel in m.ignored:
                    parts = rel.split("/")
                    if parts[0].lower() == "dlc":
                        vp = virtual_path(parts, tops)
                        if vp and vp not in m.files:
                            p.repair.setdefault(vp, (m.path / rel, m.label))
                continue
            for rel in m.ignored:
                parts = rel.split("/")
                if not cfg.repair_optional and any(OPTIONAL_DIR.match(x) for x in parts[:-1]):
                    p.unrepaired.append({"mod": m.label, "file": rel, "why": "optional folder (set repair_optional = true to use)"})
                    continue
                if parts[-1].lower().endswith((".psd", ".txt", ".md", ".xml", ".pdf", ".jpg", ".jpeg", ".gif")):
                    continue
                vp = virtual_path(parts, tops)
                if not vp:
                    hits = vidx.get(parts[-1].lower(), [])
                    vp = hits[0] if len(hits) == 1 else None
                if vp:
                    p.repair.setdefault(vp, (m.path / rel, m.label))
                else:
                    p.unrepaired.append({"mod": m.label, "file": rel, "why": "no unique game path for this file name"})
        for f in loose:
            hits = vidx.get(f.name.lower(), [])
            if len(hits) == 1:
                p.repair.setdefault(hits[0], (f, "loose file in mods folder"))
            else:
                p.unrepaired.append({"mod": "mods folder", "file": f.name, "why": "no unique game path for this file name"})
    for m in list(active):
        if not m.files:
            active.remove(m)
            why = "repaired into " + REPAIR_DIR if any(src == m.label for _s, src in p.repair.values()) else \
                "no files the game loads (wrong folder layout or empty)"
            p.empty.append({"mod": m.label, "why": why, "ignored_files": len(m.ignored)})
        elif m.nested_roots:
            p.warnings.append(f"{m.label}: sub-folders {m.nested_roots[:3]} hold game files the game will not load "
                              "(often optional variants; move them to the mod root to use them)")
    if cfg.dedupe:
        p.duplicates = find_duplicates(active, cfg.prefer)
        gone = {d["dropped"] for d in p.duplicates}
        active = [m for m in active if m.label not in gone]
    # collisions
    by_path: dict[str, list[Mod]] = {}
    for m in active:
        for r in m.files:
            by_path.setdefault(r, []).append(m)
    collide: dict[tuple, int] = {}
    for r, ms in by_path.items():
        if len(ms) > 1:
            for a in ms:
                for b in ms:
                    if a is not b:
                        collide[(id(a), id(b))] = collide.get((id(a), id(b)), 0) + 1
    p.order = order_mods(active, cfg, collide)
    rank = {id(m): i for i, m in enumerate(p.order)}
    for r, ms in sorted(by_path.items()):
        if len(ms) < 2:
            continue
        ms = sorted(ms, key=lambda m: rank[id(m)])  # top first
        digests = {(m.files[r].size, m.files[r].digest()) for m in ms}
        if len(digests) == 1:
            p.identical += 1
            continue
        low_to_high = list(reversed(ms))
        if cfg.merge and merge.kind_for(r):
            try:
                merge.merge_files(r, [m.files[r].path.read_bytes() for m in low_to_high])
                p.merges[r] = low_to_high
                continue
            except (merge.MergeError, OSError) as e:
                p.merge_failures.append({"file": r, "why": str(e)[:160]})
        p.overrides.append({"file": r, "winner": ms[0].label, "hidden": [m.label for m in ms[1:]]})
    vanilla_all = validate.vanilla_files(paths.game, tops, everything=True) \
        if paths.game and (cfg.validate or cfg.sprites) else {}
    if cfg.validate and paths.game:
        _validate(p, tops, by_path, vanilla_all)
    if cfg.sprites and paths.game:
        _sprites(p, vanilla_all)
    if paths.game:
        if not vanilla_all:
            vanilla_all = validate.vanilla_files(paths.game, tops, everything=True)
        classes = {r.split("/")[1] for r in list(vanilla_all) + [r for m in p.order for r in m.files]
                   + list(p.repair) if r.startswith("heroes/") and r.endswith(".info.darkest") and r.count("/") == 2}
        if classes:
            for slot, used in campaign_hero_classes(paths).items():
                gone = sorted(used - classes)
                if gone:
                    p.save_risks.append({"slot": slot, "missing_classes": gone,
                                         "why": "heroes of these classes are in the campaign but no enabled mod "
                                                "defines them; loading it crashes. Re-enable the class mod."})
    return p


def campaign_hero_classes(paths: Paths) -> dict[int, set[str]]:
    """Hero classes in each played campaign's roster (persist.roster.json, hero data embedded as DSON)."""
    out: dict[int, set[str]] = {}
    for slot in profiles(paths):
        f = Path(slot["dir"]) / "persist.roster.json"
        try:
            raw = f.read_bytes()
            if not dson.is_dson(raw):
                continue
            doc = dson.decode(raw)
        except (OSError, dson.DsonError):
            continue
        used: set[str] = set()
        for n in doc.root.walk():
            if n.name == "raw_data" and n.raw:
                i = n.raw.find(b"\x01\xb1\x00\x00")
                if i < 0:
                    continue
                try:
                    sub = dson.decode(n.raw[i:])
                except dson.DsonError:
                    continue
                used |= {x.as_string() for x in sub.root.walk() if x.name == "heroClass" and x.as_string()}
        if used:
            out[slot["slot"]] = used
    return out


def _sprites(p: Plan, vanilla_all: dict) -> None:
    """Every texture must fit the rig (atlas) the game loads; see sprites.py."""
    ext = (".atlas", ".skel", ".png")
    versions: dict[str, list] = {}
    for vp, (fp, origin) in vanilla_all.items():
        if vp.endswith(ext):
            versions.setdefault(vp, []).append((fp, origin))
    for vp, (src, from_mod) in p.repair.items():  # repaired files keep their mod's name for pairing
        if vp.endswith(ext):
            versions.setdefault(vp, []).append((src, from_mod))
    for m in reversed(p.order):  # low -> high
        for r, mf in m.files.items():
            if r.endswith(ext):
                versions.setdefault(r, []).append((mf.path, m.label))
    p.sprites = sprites.run(versions, set(p.config.vanilla_rigs), p.config.prefer_rigs)


def campaign_features(paths: Paths) -> set[str] | None:
    """DLC features on in every existing campaign save (intersection), or None when unknown."""
    sets = []
    for slot in profiles(paths):
        try:
            raw = Path(slot["game_file"]).read_bytes()
            if not dson.is_dson(raw):
                continue  # fresh campaigns are plain JSON with no DLC list yet
            doc = dson.decode(raw)
        except (OSError, dson.DsonError):
            continue
        for f in doc.root.walk():
            # the top-level 'dlc' list is the campaign's own; presented_dlc.dlc is what was offered
            if f.name == "dlc" and f.is_object and f.children and all(c.is_object for c in f.children):
                names = {c.get("name").as_string() for c in f.children if c.get("name")}
                if names and f is doc.root.get("dlc"):
                    sets.append(names)
    if not sets:
        return None
    out = set.intersection(*sets)
    return out


def _validate(p: Plan, tops: set[str], by_path: dict[str, list[Mod]], vanilla_all: dict) -> None:
    game = p.paths.game
    eff: dict[str, tuple] = {}
    for vp, (fp, origin) in validate.vanilla_files(game, tops).items():
        eff[vp] = ((lambda f=fp: f.read_bytes()), origin)
    for vp, (src, _from) in p.repair.items():  # repair mod sits lowest
        if validate_wanted(vp):
            eff[vp] = ((lambda f=src: f.read_bytes()), REPAIR_TITLE)
    for m in reversed(p.order):  # low -> high
        for r, mf in m.files.items():
            if validate_wanted(r):
                eff[r] = ((lambda f=mf.path: f.read_bytes()), m.label)
    for r, low_to_high in p.merges.items():
        if validate_wanted(r):
            eff[r] = ((lambda r=r, ms=low_to_high: merge.merge_files(r, [m.files[r].path.read_bytes() for m in ms])),
                      "merge of " + ", ".join(m.label for m in reversed(low_to_high)))
    for m in p.order:
        for r in m.files:
            hit = vanilla_all.get(r)
            if hit and hit[1].startswith("dlc:"):
                p.dlc_requirements.setdefault(hit[1][4:], set()).add(m.label)
    feats = None if p.config.dlc_features == "all" else campaign_features(p.paths)
    p.features = feats
    dungeons: dict[str, set[str]] = {}
    def dungeon_of(rel: str) -> str | None:  # dungeons/<d>/<d>.dungeon.json defines a dungeon
        parts = rel.split("/")
        if len(parts) == 3 and parts[0] == "dungeons" and parts[2] == f"{parts[1]}.dungeon.json":
            return parts[1]
        return None
    for vp, (_f, origin) in vanilla_all.items():
        if (d := dungeon_of(vp)):
            dungeons.setdefault(d, set()).add(origin)
    for m in p.order:
        for r in m.files:
            if (d := dungeon_of(r)):
                dungeons.setdefault(d, set()).add(m.label)
    p.validation = validate.run(eff, feats, dungeons)


def validate_wanted(rel: str) -> bool:
    return rel.endswith((".effects.darkest", ".buffs.json", "quirk_library.json", ".entries.trinkets.json",
                         ".actor_dot.json", ".inventory.items.darkest", ".loot.json", ".plot_quests.json",
                         ".monster_brains.json")) or (rel.startswith("monsters/") and rel.endswith(".info.darkest"))


# ---- apply -------------------------------------------------------------------

def _reset_generated(d: Path, title: str, desc: str) -> None:
    if d.exists():
        if not (d / MARKER).exists():
            raise RuntimeError(f"{d} exists and was not made by ddforge; refusing to overwrite")
        shutil.rmtree(d)
    d.mkdir(parents=True)
    (d / MARKER).write_text("generated by ddforge; rebuilt on every run\n", encoding="utf-8")
    (d / "project.xml").write_text(
        '<?xml version="1.0" encoding="utf-8"?>\n<project>\n'
        f"    <Title>{_xml(title)}</Title>\n    <ItemDescriptionShort>{desc}</ItemDescriptionShort>\n"
        "    <ItemDescription/>\n    <Language>english</Language>\n    <Visibility>private</Visibility>\n"
        "    <UploadMode>dont_submit</UploadMode>\n    <VersionMajor>1</VersionMajor>\n"
        "    <VersionMinor>0</VersionMinor>\n    <TargetBuild>0</TargetBuild>\n    <Tags/>\n</project>\n",
        encoding="utf-8")


def _place(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.link(src, dst)
    except OSError:
        shutil.copy2(src, dst)


def apply(p: Plan, profile_path: Path, report_dir: Path | None = None) -> dict:
    game = p.paths.game
    if not game:
        raise RuntimeError("Darkest Dungeon install not found")
    mods_root = game / "mods"
    written = {"patch_files": 0, "repaired_files": 0}
    patch = mods_root / PATCH_DIR
    fixes = p.validation.fixes if p.validation else {}
    if p.has_patch():
        _reset_generated(patch, PATCH_TITLE,
                         "Auto-generated: merges files several mods replace and removes references to "
                         "things no installed file defines. Keep it at the top.")
        for rel, low_to_high in p.merges.items():
            out = patch / rel
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(merge.merge_files(rel, [m.files[rel].path.read_bytes() for m in low_to_high]))
            written["patch_files"] += 1
        for rel, data in fixes.items():  # cleaned copy of the effective file wins over the merge
            out = patch / rel
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(data)
            written["patch_files"] += 1
        for rel, src in (p.sprites.place.items() if p.sprites else []):  # textures/rigs that fit together
            _place(src, patch / rel)
            written["patch_files"] += 1
    elif patch.exists() and (patch / MARKER).exists():
        shutil.rmtree(patch)
    rep = mods_root / REPAIR_DIR
    if p.repair:
        _reset_generated(rep, REPAIR_TITLE,
                         "Files from mis-packaged mods moved to the paths the game reads.")
        for vp, (src, _from) in p.repair.items():
            _place(src, rep / vp)
            written["repaired_files"] += 1
    elif rep.exists() and (rep / MARKER).exists():
        shutil.rmtree(rep)
    written["manifests_added"] = []
    for m in p.order:  # the game ignores local mods without project.xml
        if m.source == LOCAL and not m.has_manifest:
            (m.path / "project.xml").write_text(
                '<?xml version="1.0" encoding="utf-8"?>\n<project>\n'
                f"    <Title>{_xml(m.folder)}</Title>\n    <ItemDescription>project.xml added by ddforge so the game lists this mod</ItemDescription>\n</project>\n",
                encoding="utf-8")
            m.has_manifest = True
            written["manifests_added"].append(m.folder)
    prof = p.profile()
    profile_path.parent.mkdir(parents=True, exist_ok=True)
    profile_path.write_text(json.dumps(prof, indent=2), encoding="utf-8")
    written["profile"] = str(profile_path)
    written["profile_mods"] = len(prof["mods"])
    if p.config.patch_saves:
        written["saves"] = patch_saves(p.paths, prof["mods"])
    if report_dir:
        written["report"] = str(write_report(p, report_dir))
    return written


def _xml(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace("'", "&apos;").replace('"', "&quot;")


def patch_saves(paths: Paths, mods: list[dict], backup_root: Path | None = None,
                slots: set[int] | None = None) -> list[dict]:
    """Write the mod list into campaign saves (all, or only `slots`). A backup of each file is kept."""
    out = []
    stamp = time.strftime("%Y%m%d-%H%M%S")
    for prof in profiles(paths):
        if slots is not None and prof["slot"] not in slots:
            continue
        f = Path(prof["game_file"])
        try:
            data = f.read_bytes()
            if not dson.is_dson(data):
                out.append({"slot": prof["slot"], "changed": False, "note": "new campaign (plain JSON); the game records mods on load"})
                continue
            doc = dson.decode(data)
            if dson.read_applied_mods(doc) == mods:
                out.append({"slot": prof["slot"], "changed": False})
                continue
            dson.set_applied_mods(doc, mods)
            new = dson.encode(doc)
            dson.decode(new)  # must parse back
            # backups stay out of Steam's synced remote folder
            bdir = (backup_root or Path.home() / "Documents" / "ddforge" / "save_backups") / f"{f.parent.name}-{stamp}"
            bdir.mkdir(parents=True, exist_ok=True)
            shutil.copy2(f, bdir / f.name)
            tmp = f.with_suffix(".json.ddforge_tmp")
            try:
                tmp.write_bytes(new)
                os.replace(tmp, f)
            finally:
                tmp.unlink(missing_ok=True)
            out.append({"slot": prof["slot"], "changed": True, "backup": str(bdir / f.name)})
        except Exception as e:  # one bad slot never stops the others
            out.append({"slot": prof["slot"], "changed": False, "error": f"{type(e).__name__}: {e}"[:200]})
    return out


def write_report(p: Plan, report_dir: Path) -> Path:
    report_dir.mkdir(parents=True, exist_ok=True)
    s = p.summary()
    L = ["Enable All Mods report", time.strftime("%Y-%m-%d %H:%M:%S"), ""]
    L += [f"{k.replace('_', ' ')}: {v}" for k, v in s.items()]
    L.append("dlc features validated against: " + (", ".join(sorted(p.features)) if p.features is not None else "all"))
    L += ["", "LOAD ORDER (top = highest priority)"]
    prof = p.profile()["mods"]
    labels = {m.entry()["name"] + "|" + m.source: m.label for m in p.order}
    for i, e in enumerate(prof, 1):
        L.append(f"{i:4}. {labels.get(e['name'] + '|' + e['source'], e['name'])}  ({next((m.kind for m in p.order if m.name == e['name']), 'generated')})")
    sections = [
        ("DUPLICATES DROPPED", [f"- {d['dropped']}  ->  kept {d['kept']}  ({d['reason']}, {d['shared_files']} shared files)" for d in p.duplicates]),
        ("NOT LOADABLE (wrong layout / empty)", [f"- {e['mod']}: {e['why']}" for e in p.empty]),
        ("EXCLUDED BY CONFIG", [f"- {e['mod']}" for e in p.excluded]),
        ("LEFT OUT: SKINS THAT CANNOT SHOW WITH THE BODY IN USE (set [prefer_rigs] or drop_broken_skins = false)",
         [f"- {d['mod']}: {d['why']}; skins {', '.join(d['broken_skins'])}. "
          + (f"To use it instead, add under [prefer_rigs]: {' / '.join(d['keep_with'])}" if d["keep_with"] else
             "No installed body fits them (made for another version of the class).") for d in p.dropped]),
        ("BODY (RIG) CHOSEN WHERE SEVERAL MODS SHIP ONE (change with [prefer_rigs])",
         [f"- {c['class']}: {c['used']}" + (" (prefer_rigs)" if c["forced"] else f" (keeps {c['skin_mods_whole']} skin mod(s) whole)")
          + f"; also available: {', '.join(x for x in c['candidates'] if x != c['used'])}"
          for c in (p.sprites.rig_choices if p.sprites else [])]),
        ("MERGED INTO THE COMPATIBILITY PATCH", [f"- {r}  <=  " + ", ".join(m.label for m in reversed(ms)) for r, ms in p.merges.items()]),
        ("MERGE FAILED (whole-file priority used)", [f"- {e['file']}: {e['why']}" for e in p.merge_failures]),
        ("WHOLE-FILE OVERRIDES (top mod wins; change with [top]/[order] in the config)",
         [f"- {o['file']}: {o['winner']}  over  " + ", ".join(o['hidden']) for o in p.overrides]),
        ("REPAIRED FILES", [f"- {vp}  <=  {src}" for vp, (_p, src) in sorted(p.repair.items())]),
        ("COULD NOT REPAIR", [f"- {u['mod']}: {u['file']} ({u['why']})" for u in p.unrepaired]),
        ("BROKEN REFERENCES REMOVED (fixed copies in the compatibility patch)",
         [f"- [{f.owner}] {f.detail}  ({f.file})" for f in (p.validation.findings if p.validation else []) if f.fixed]),
        ("NEEDS ATTENTION (could not be fixed automatically)",
         [f"- [{f.owner}] {f.detail}  ({f.file})" for f in (p.validation.findings if p.validation else []) if not f.fixed]),
        ("SPRITES FIXED (texture drawn for another rig; a fitting one is used so nothing renders smeared)",
         [f"- [{f.owner}] {f.file}: {f.detail}; " + (f"using {f.fixed_with}'s texture" if f.fixed_with else "NOT FIXED")
          for f in (p.sprites.findings if p.sprites else [])]
         + [f"- vanilla rig kept: {r}" for r in (p.sprites.rigs_reset if p.sprites else [])]),
        ("CAMPAIGNS THAT WOULD CRASH ON LOAD", [f"- save slot {r['slot']}: {', '.join(r['missing_classes'])} - {r['why']}"
                                               for r in p.save_risks]),
        ("NEEDS A DLC FEATURE ON IN THE CAMPAIGN", [f"- {d}: " + ", ".join(sorted(o)) for d, o in
                                                     sorted((p.validation.dlc_needed if p.validation else {}).items())]),
        ("REPLACE DLC FILES (the campaign needs that DLC on or the game can crash)",
         [f"- {d}: " + ", ".join(sorted(o)) for d, o in sorted(p.dlc_requirements.items())]),
        ("WARNINGS", [f"- {w}" for w in p.warnings]),
    ]
    for title, lines in sections:
        if lines:
            L += ["", f"{title} ({len(lines)})"] + lines
    out = report_dir / "EnableAllMods_report.txt"
    out.write_text("\n".join(L) + "\n", encoding="utf-8")
    return out
