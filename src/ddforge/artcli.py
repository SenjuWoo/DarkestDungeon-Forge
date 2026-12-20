"""CLI commands for art (art, new-skin, new-monster). Imported by cli.py after its helpers exist."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

from . import loc2, mods, paths
from .cli import NotFound, Usage, _paths, _project_xml, _swap, build_localization, cmd, emit


def _art():
    from . import art, artkit  # Pillow is needed only here
    try:
        art.need_pillow()
    except art.ArtError as e:
        raise Usage(str(e), "python -m pip install pillow") from None
    return art, artkit


def _call(fn, *args):
    from .art import ArtError
    from .artkit import ArtNotFound
    try:
        return fn(*args)
    except ArtNotFound as e:
        raise NotFound(str(e)) from None
    except ArtError as e:
        raise Usage(str(e), "see ddforge art --help") from None


def _band(text: str | None):
    if not text:
        return None
    try:
        lo, hi = (float(x) for x in text.split(","))
    except ValueError:
        raise Usage("--band takes two hue degrees: --band 300,40", "ddforge art --help") from None
    return (lo, hi)


ACTIONS = ("info", "render", "unpack", "pack", "recolor", "check", "examples", "paintover", "bake")
NEEDS = {"info": 1, "render": 1, "unpack": 1, "pack": 1, "recolor": 1, "check": 1, "paintover": 1, "bake": 2}


@cmd("art", "hero/monster/environment art (Pillow): art info|render|unpack|pack|recolor|check|examples|"
            "paintover|bake")
def c_art(a):
    _, ak = _art()
    p = paths.discover()
    act = a.action
    if len(a.items) < NEEDS.get(act, 0):
        raise Usage(f"art {act} needs {NEEDS[act]} argument(s)", "ddforge art --help")
    out = Path(a.out) if a.out else None
    if a.frames < 1 or a.scale <= 0 or (a.upscale is not None and a.upscale <= 0):
        raise Usage("--frames must be 1 or more; --scale and --upscale above 0", "ddforge art --help")
    if act in ("check", "pack", "bake") and not Path(a.items[0]).is_dir():
        raise NotFound(f"no folder {a.items[0]}")
    if act == "examples":
        allm, _loose = mods.scan_all(p)
        r = _call(ak.examples, p, allm, a.items[0] if a.items else None, a.items[1] if len(a.items) > 1 else None, a.full)
        emit({"ok": True, **r}, a.full)
        return 0
    if act == "check":
        r = _call(ak.check, Path(a.items[0]), p.game, ak.installed_mod_dirs(p))
        emit({"ok": not r["problems"], **r}, a.full)
        return 0 if not r["problems"] else 1
    if act == "recolor":
        emit({"ok": True, **_call(ak.recolor, a.items, out, a.hue, a.sat, a.val, _band(a.band))})
        return 0
    if act == "pack":
        if not out:
            raise Usage("art pack needs -o <folder for the textures>", "ddforge art --help")
        r = _call(ak.pack, Path(a.items[0]), out, a.scale if a.scale != 1.0 else None, a.sync,
                  Path(a.alpha_from) if a.alpha_from else None)
        emit({"ok": not r["problems"], **r})
        return 0 if not r["problems"] else 1
    if act == "bake":
        if not out:
            raise Usage("art bake needs -o <skin folder>/anim", "ddforge art --help")
        work, painted = Path(a.items[0]), Path(a.items[1])
        jobs = []  # (work dir, painted file)
        if (work / "paintover.json").is_file():
            jobs.append((work, painted))
        else:  # paintover --anim all: one folder per animation; painted = folder of <anim>.png
            for d in sorted(x for x in work.iterdir() if (x / "paintover.json").is_file()):
                f = next((c for c in (painted / f"{d.name}.png", d / "painted.png") if c.is_file()), None)
                if f:
                    jobs.append((d, f))
        if not jobs:
            raise NotFound(f"no paintover.json under {work} with a painted image (made by ddforge art paintover)")
        results = {}
        for wd, pf in jobs:
            meta = json.loads((wd / "paintover.json").read_text(encoding="utf-8"))
            t = _call(ak.resolve, meta["target"], p, a.mod) if a.propagate else None
            r = _call(ak.bake, wd, pf, out, a.propagate, t, meta.get("skin"))
            results[meta["anim"]] = {k: v for k, v in r.items() if k != "written"}
        emit({"ok": True, "out": str(out), "baked": results})
        return 0
    t = _call(ak.resolve, a.items[0], p, a.mod)
    anims = t.anims()
    first = "idle" if "idle" in anims else (anims[0] if anims else None)
    if act == "info":
        emit({"ok": True, **_call(ak.info, t)}, a.full)
    elif act == "render":
        anim = a.anim or first
        dst = out or Path("art_out") / f"{t.cid}_{a.skin or 'A'}_{anim}.png"
        emit({"ok": True, **_call(ak.render, t, a.skin, anim, a.frames, a.time, a.scale, dst)})
    elif act == "unpack":
        dst = out or Path("art_out") / f"{t.cid}_{a.skin or 'A'}_parts"
        emit({"ok": True, **_call(ak.unpack, t, a.skin, a.anim or "all", dst)})
    elif act == "paintover":
        anim = a.anim or first
        dst = out or Path("art_out") / f"{t.cid}_{a.skin or 'A'}_{anim}_paintover"
        if anim == "all":
            made = {an: _call(ak.paintover, t, a.skin, an, a.time or 0.0, a.upscale, dst / an)["size"] for an in anims}
            emit({"ok": True, "dir": str(dst), "paintovers": made,
                  "next": [f"repaint each {dst}/<anim>/paintover.png with the same prompt and seed; save as "
                           f"<painted>/<anim>.png (or <anim>/painted.png)",
                           f"ddforge art bake \"{dst}\" <painted folder> -o <skin folder>/anim"]})
        else:
            emit({"ok": True, **_call(ak.paintover, t, a.skin, anim, a.time or 0.0, a.upscale, dst)})
    return 0


def _mod_dir(p, a, default_title: str) -> Path:
    if a.into:
        return Path(a.into)
    title = a.title or default_title
    d = (Path(a.dir) if a.dir else p.game / "mods") / (re.sub(r"[^A-Za-z0-9_]+", "", title.title()) or "NewMod")
    if d.exists() and any(d.iterdir()):
        raise Usage(f"{d} already exists and is not empty", "use --title, --dir or --into")
    return d


@cmd("new-skin", "new skin mod for a hero class, monster or dungeon: new-skin <class|monster|dungeon> "
                 "[--from A] [--letter X] [--hue/--sat/--val/--band] (Pillow)")
def c_new_skin(a):
    art, ak = _art()
    p = _paths()
    what = a.target.lower()
    if (p.game / "dungeons" / what).is_dir():
        kind, t = "dungeon", ak.Target("dungeon", what, [p.game])
    else:
        t = _call(ak.resolve, what, p, a.mod)
        kind = t.kind
    word = {"hero": "Skin", "monster": "Look", "dungeon": "Art"}.get(kind, "Skin")
    d = _mod_dir(p, a, f"{what.replace('_', ' ').title()} {word}")
    files, letter = _call(ak.copy_skin_files, t, kind, a.from_skin, d, a.letter, a.only, p.game)
    if not files:
        raise NotFound(f"nothing to copy for {what}")
    band = _band(a.band)
    recolored = 0
    if a.hue or a.sat != 1.0 or a.val != 1.0:
        for f in files:
            if "portrait" in f.name.lower() and not a.portraits:
                continue
            art.recolor_image(art.Image.open(f), a.hue, a.sat, a.val, band).save(f)
            recolored += 1
    if not (d / "project.xml").is_file():
        desc = {"hero": f"New {what} skin ({letter}).", "monster": f"New look for the {what}.",
                "dungeon": f"New art for the {what}."}.get(kind, what)
        (d / "project.xml").write_text(_project_xml(d, a.title or d.name, ["Cosmetic"], desc), encoding="utf-8")
    skin_dir = d / "heroes" / what / f"{what}_{letter}" if kind == "hero" else None
    if kind in ("hero", "monster") and not (d / "preview_icon.png").is_file():
        tp = ak.Target(t.kind, t.cid, ([d] if kind == "monster" else []) + t.roots, t.extra)
        ak.preview_icon(tp, skin_dir, d / "preview_icon.png")
    if kind == "dungeon":
        steps = [f"repaint the PNGs under {d / 'dungeons' / what} at the same pixel size (they are layers)",
                 f"ddforge art check \"{d}\""]
    else:
        tex_dir = skin_dir if skin_dir else d / "monsters" / what / "anim"
        steps = [x.format(cid=what, skin=f"\"{skin_dir}\"" if skin_dir else "-", dir=tex_dir, mod=d)
                 for x in ak.SKIN_STEPS]
        if kind == "monster":
            steps = [s.replace("--skin -", f"--mod \"{d}\"").replace(f"{tex_dir}/anim", str(tex_dir)) for s in steps]
    emit({"ok": True, "mod": str(d), "kind": kind, "letter": letter, "files": len(files), "recolored": recolored,
          "next": steps})
    return 0


@cmd("new-monster", "clone a monster into a new one: new-monster <base> <new_id> [--name N] "
                    "[--dungeon d --levels 1,3,5]")
def c_new_monster(a):
    p = _paths()
    base, new = a.base.lower(), a.new_id.lower()
    if not re.fullmatch(r"[a-z][a-z0-9_]{2,30}", new):
        raise Usage("new_id must be lowercase letters, digits, underscore (3-31 chars)",
                    "ddforge new-monster cultist_brawler cult_bruiser")
    src = p.game / "monsters" / base
    if not src.is_dir():
        raise NotFound(f"no vanilla monster {base} (see {p.game / 'monsters'})")
    if (p.game / "monsters" / new).exists():
        raise Usage(f"{new} is a vanilla monster id", "pick another new_id")
    title = a.title or new.replace("_", " ").title() + " Monster"
    d = (Path(a.dir) if a.dir else p.game / "mods") / re.sub(r"[^A-Za-z0-9_]+", "", title.title())
    if d.exists() and any(d.iterdir()):
        raise Usage(f"{d} already exists and is not empty", "use --title or --dir")
    levels = []
    if a.dungeon:
        try:
            levels = [int(x) for x in (a.levels or "1,3,5").split(",")]
        except ValueError:
            raise Usage("--levels takes numbers: --levels 1,3,5", "ddforge new-monster --help") from None
        if not (p.game / "dungeons" / a.dungeon.lower()).is_dir():
            raise NotFound(f"no dungeon {a.dungeon} (see {p.game / 'dungeons'})")
    text_ext = (".darkest", ".json", ".atlas", ".txt", ".xml")
    n = 0
    for f in src.rglob("*"):
        if not f.is_file():
            continue
        rel = Path(*[_swap(x, base, new) for x in f.relative_to(src).parts])
        out = d / "monsters" / new / rel
        out.parent.mkdir(parents=True, exist_ok=True)
        if f.suffix.lower() in text_ext:
            out.write_text(_swap(f.read_text(encoding="utf-8-sig", errors="replace"), base, new), encoding="utf-8")
        else:
            shutil.copyfile(f, out)
        n += 1
    variants = sorted(x.name for x in (d / "monsters" / new).iterdir()
                      if x.is_dir() and x.name.startswith(new + "_"))
    from .artkit import add_to_dungeon, monster_brains
    brains = monster_brains(p.game, [base + v[len(new):] for v in variants])
    brains = [json.loads(_swap(json.dumps(b), base, new)) for b in brains]  # skill ids too, like the info
    if brains:
        o = d / "raid" / "ai" / f"{new}.monster_brains.json"
        o.parent.mkdir(parents=True, exist_ok=True)
        o.write_text(json.dumps({"monster_brains": brains}, indent=2), encoding="utf-8")
    rows = loc2.parse_string_tables([f.read_bytes() for f in
                                     sorted((p.game / "localization").glob("*.string_table.xml"))])
    ids: dict[str, list[str]] = {}
    for sid, txt in rows.get("english", []):
        if re.search(rf"(?<![a-z]){re.escape(base)}(?![a-z])", sid):
            ids.setdefault(_swap(sid, base, new), []).append(txt)
    if a.name:
        for v in variants:
            ids[f"str_monstername_{v}"] = [a.name if v.endswith("_A") else f"{a.name} ({v[-1]})"]
    (d / "localization").mkdir(parents=True, exist_ok=True)
    esc = lambda s: s.replace("]]>", "]]]]><![CDATA[>")
    xml = ['<?xml version="1.0" encoding="UTF-8"?>', "<root>", '  <language id="english">']
    for sid, texts in ids.items():
        for txt in texts:
            xml.append(f'    <entry id="{sid}"><![CDATA[{esc(txt)}]]></entry>')
    xml += ["  </language>", "</root>", ""]
    with open(d / "localization" / f"{new}.string_table.xml", "w", encoding="utf-8", newline="") as fh:
        fh.write("\r\n".join(xml))
    spawns = add_to_dungeon(p.game, d, a.dungeon.lower(), levels, base, new,
                            [v[len(new) + 1:].upper() for v in variants], a.chance) if a.dungeon else []
    (d / "project.xml").write_text(_project_xml(d, title, ["New Monster"],
                                                f"{a.name or new}: new monster (clone of {base})."), encoding="utf-8")
    loc = None
    if not a.no_loc:
        try:
            loc = build_localization(p, d)
        except (NotFound, OSError, subprocess.SubprocessError) as e:
            loc = {"ok": False, "error": str(e)}
    emit({"ok": True, "mod": str(d), "files_copied": n, "variants": variants, "brains": [b["id"] for b in brains],
          "strings": len(ids), "spawns": spawns, "localization": loc,
          "next": [f"stats/skills: monsters/{new}/<variant>/<variant>.info.darkest; AI: raid/ai/{new}.monster_brains.json",
                   f"look: ddforge art paintover {new} --mod \"{d}\" -o <work>; repaint; "
                   f"ddforge art bake <work> <painted.png> -o \"{d / 'monsters' / new / 'anim'}\" --propagate --mod \"{d}\"",
                   f"ddforge art check \"{d}\"", "ddforge apply   (or launch through Enable All Mods)"]})
    return 0


def register(add, mod_opt) -> None:
    add("art", c_art, lambda sp: sp.add_argument("action", choices=ACTIONS),
        lambda sp: sp.add_argument("items", nargs="*", help="target (class, monster, .skel), folder or files"),
        lambda sp: sp.add_argument("-o", "--out"), mod_opt,
        lambda sp: sp.add_argument("--skin", help="skin letter (A), 'all', or a skin folder"),
        lambda sp: sp.add_argument("--anim", help="animation name or 'all'"),
        lambda sp: sp.add_argument("--frames", type=int, default=1, help="render: frames (sheet, or .gif out)"),
        lambda sp: sp.add_argument("--time", type=float, help="seconds into the animation"),
        lambda sp: sp.add_argument("--scale", type=float, default=1.0),
        lambda sp: sp.add_argument("--upscale", type=float, help="paintover: render this much larger"),
        lambda sp: sp.add_argument("--sync", action="store_true", help="pack: copy edited shared parts to twins"),
        lambda sp: sp.add_argument("--alpha-from", help="pack: parts folder whose alpha opaque repaints get back"),
        lambda sp: sp.add_argument("--propagate", action="store_true",
                                   help="bake: also update identical parts in the other animations"),
        lambda sp: sp.add_argument("--hue", type=float, default=0.0),
        lambda sp: sp.add_argument("--sat", type=float, default=1.0),
        lambda sp: sp.add_argument("--val", type=float, default=1.0),
        lambda sp: sp.add_argument("--band", help="recolor only hues in this range: 300,40"))
    add("new-skin", c_new_skin, lambda sp: sp.add_argument("target"), lambda sp: sp.add_argument("--title"),
        lambda sp: sp.add_argument("--dir"), mod_opt,
        lambda sp: sp.add_argument("--from", dest="from_skin", help="source skin letter or folder"),
        lambda sp: sp.add_argument("--letter", help="new skin letter (default: first free E-Z)"),
        lambda sp: sp.add_argument("--only", help="glob of texture names to copy"),
        lambda sp: sp.add_argument("--into", help="add to this existing mod folder"),
        lambda sp: sp.add_argument("--portraits", action="store_true", help="recolor portraits too"),
        lambda sp: sp.add_argument("--hue", type=float, default=0.0),
        lambda sp: sp.add_argument("--sat", type=float, default=1.0),
        lambda sp: sp.add_argument("--val", type=float, default=1.0), lambda sp: sp.add_argument("--band"))
    add("new-monster", c_new_monster, lambda sp: sp.add_argument("base"), lambda sp: sp.add_argument("new_id"),
        lambda sp: sp.add_argument("--title"), lambda sp: sp.add_argument("--dir"),
        lambda sp: sp.add_argument("--name", help="display name"), lambda sp: sp.add_argument("--dungeon"),
        lambda sp: sp.add_argument("--levels", help="dungeon levels to spawn in (default 1,3,5)"),
        lambda sp: sp.add_argument("--chance", type=int, default=2),
        lambda sp: sp.add_argument("--no-loc", action="store_true", help="skip the localization build"))
