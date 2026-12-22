"""ddforge: Darkest Dungeon modding forge CLI. JSON on stdout; `ddforge capabilities` lists commands.

Exit codes: 0 ok, 1 failed, 2 usage, 3 game or file not found.
"""
from __future__ import annotations

import argparse
import difflib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from . import __version__, audio, dson, engine, loc2, merge, mods, paths, timescript, validate

LIMIT = 8000


class Usage(Exception):
    def __init__(self, error: str, fix: str = "", next_: str = "ddforge capabilities"):
        super().__init__(error)
        self.fix, self.next = fix, next_


class NotFound(Exception):
    pass


# ---- output -----------------------------------------------------------------

def _bound(obj: dict) -> dict:
    """Keep a listing under LIMIT bytes: cut long lists/dicts to 20 items, then collapse the
    largest remaining values to a count, naming --full."""
    out = dict(obj)
    for k, v in list(out.items()):
        if isinstance(v, (list, dict)) and len(v) > 20:
            out[k] = v[:20] if isinstance(v, list) else dict(list(v.items())[:20])
            out[k + "_truncated"] = f"{len(v) - 20} more; pass --full"

    def size(o):
        return len(json.dumps(o, ensure_ascii=False, default=str).encode("utf-8"))

    while size(out) > LIMIT:
        cands = [k for k, v in out.items() if isinstance(v, (list, dict)) and not
                 (isinstance(v, dict) and v.get("truncated") == "pass --full")]
        if not cands:
            break
        big = max(cands, key=lambda k: size(out[k]))
        out[big] = {"count": len(out[big]), "truncated": "pass --full"}
    return out


def emit(obj, full: bool = False) -> None:
    pretty = sys.stdout.isatty()
    if not full and isinstance(obj, dict):
        obj = _bound(obj)
    s = json.dumps(obj, indent=2 if pretty else None, separators=None if pretty else (",", ":"),
                   ensure_ascii=False, default=str)
    sys.stdout.buffer.write(s.encode("utf-8") + b"\n")

def _paths() -> paths.Paths:
    p = paths.discover()
    if not p.game:
        raise NotFound("Darkest Dungeon install not found; set DD_GAME to the game folder")
    return p


def _config(a) -> engine.Config:
    return engine.Config.load(Path(a.config) if getattr(a, "config", None) else None)


# ---- commands -----------------------------------------------------------------

COMMANDS: dict[str, str] = {}


def cmd(name: str, help_: str):
    def deco(fn):
        COMMANDS[name] = help_
        fn.cmd_name = name
        return fn
    return deco


@cmd("capabilities", "list commands")
def c_capabilities(a):
    emit({"ok": True, "version": __version__, "commands": COMMANDS})


ROOT = Path(__file__).resolve().parents[2]
SKILL = "darkestdungeon-forge"


def _skill_copies(user: Path | None = None) -> list[dict]:
    """Installed copies of the agent skill against this checkout, by content; agents not on this PC are not listed."""
    user = user or Path(os.environ.get("USERPROFILE") or Path.home())
    src = ROOT / "skills" / SKILL / "SKILL.md"
    out = []
    for agent in (".claude", ".agents"):
        if src.is_file() and (user / agent / "skills").is_dir():
            f = user / agent / "skills" / SKILL / "SKILL.md"
            out.append({"path": str(f), "status": "missing" if not f.is_file() else
                        "ok" if f.read_bytes() == src.read_bytes() else "outdated"})
    return out


@cmd("doctor", "where the game, Workshop, Vortex and saves are; mod counts; generated mods")
def c_doctor(a):
    p = paths.discover()
    out = {"ok": bool(p.game), "version": __version__, "python": sys.version.split()[0], "paths": p.as_dict()}
    problems = []
    if not p.game:
        problems.append({"problem": "game not found", "fix": "set DD_GAME to the DarkestDungeon folder"})
    else:
        all_mods, loose = mods.scan_all(p)
        out["mods"] = {"local": sum(m.source == mods.LOCAL for m in all_mods),
                       "workshop": sum(m.source == mods.STEAM for m in all_mods),
                       "without_loadable_files": sum(not m.files for m in all_mods),
                       "loose_files_in_mods_folder": len(loose)}
        out["generated"] = {d: (p.game / "mods" / d).is_dir() for d in (engine.PATCH_DIR, engine.REPAIR_DIR)}
        out["saves"] = [{"slot": s["slot"], "format": "dson" if dson.is_dson(Path(s["game_file"]).read_bytes()) else "json"}
                        for s in paths.profiles(p)]
        tool = p.game / "_windows" / "win32" / "localization.exe"
        out["official_tools"] = {"localization.exe": tool.is_file(),
                                 "steam_workshop_upload.exe": (p.game / "_windows" / "steam_workshop_upload.exe").is_file()}
    out["problems"] = problems
    out["skills"] = _skill_copies()
    out["warnings"] = [{"warning": f"installed skill {s['path']} is {s['status']}",
                        "fix": f"copy {ROOT / 'skills' / SKILL} to {Path(s['path']).parent}"}
                       for s in out["skills"] if s["status"] != "ok"]
    emit(out)
    return 0 if p.game else 3


@cmd("plan", "dry run of Enable All Mods: load order, duplicates, merges, overrides, broken references")
def c_plan(a):
    pl = engine.plan(_paths(), _config(a))
    out = {"ok": True, "summary": pl.summary(),
           "load_order": [m.label for m in pl.order],
           "duplicates": pl.duplicates, "not_loadable": pl.empty,
           "merged": {r: [m.label for m in reversed(ms)] for r, ms in pl.merges.items()},
           "merge_failures": pl.merge_failures,
           "broken_references": [f.as_dict() for f in (pl.validation.findings if pl.validation else [])],
           "dlc_requirements": {k: sorted(v) for k, v in pl.dlc_requirements.items()},
           "sprites": [f.as_dict() for f in (pl.sprites.findings if pl.sprites else [])],
           "save_risks": pl.save_risks,
           "warnings": pl.warnings}
    if a.report:
        out["report"] = str(engine.write_report(pl, Path(a.report)))
    emit(out, a.full)


@cmd("apply", "build the compatibility/repair mods and write a -mod_profile file enabling every mod")
def c_apply(a):
    p = _paths()
    pl = engine.plan(p, _config(a))
    prof = Path(a.profile) if a.profile else Path.home() / "Documents" / "ddforge" / "all_mods.mod_profile.json"
    w = engine.apply(pl, prof, prof.parent)
    emit({"ok": True, "summary": pl.summary(), "written": w,
          "launch": f'Darkest.exe -mod_profile "{prof}"'})


@cmd("mods", "list installed mods (local, Vortex, Workshop) with kind and file counts")
def c_mods(a):
    p = _paths()
    all_mods, loose = mods.scan_all(p)
    q = (a.query or "").lower()
    rows = [{"name": m.name, "title": m.title, "source": m.source, "folder": m.folder, "kind": m.kind,
             "files": len(m.files), "ignored_files": len(m.ignored), "has_project_xml": m.has_manifest,
             "path": str(m.path)} for m in all_mods
            if not q or q in (m.title + m.folder + m.name).lower()]
    emit({"ok": True, "count": len(rows), "mods": rows, "loose_files": [str(f.name) for f in loose]}, a.full)


@cmd("conflicts", "files several enabled mods replace, and how each is resolved")
def c_conflicts(a):
    pl = engine.plan(_paths(), _config(a))
    pat = (a.file or "").lower()
    rows = [{"file": r, "resolution": "merged", "mods": [m.label for m in reversed(ms)]}
            for r, ms in pl.merges.items() if pat in r]
    rows += [{"file": o["file"], "resolution": "top wins", "winner": o["winner"], "hidden": o["hidden"]}
             for o in pl.overrides if pat in o["file"]]
    emit({"ok": True, "count": len(rows), "identical_overlaps": pl.identical, "conflicts": rows}, a.full)


@cmd("validate", "broken cross-mod references (buffs, effects, items) in the effective file set")
def c_validate(a):
    cfg = _config(a)
    cfg.validate = True
    pl = engine.plan(_paths(), cfg)
    v = pl.validation
    emit({"ok": True, "dlc_features": sorted(pl.features) if pl.features is not None else "all",
          "findings": [f.as_dict() for f in v.findings], "files_fixed": sorted(v.fixes),
          "dlc_requirements": {k: sorted(x) for k, x in pl.dlc_requirements.items()}}, a.full)


def _save_file(p: paths.Paths, ref: str, name: str = "persist.game.json") -> Path:
    f = Path(ref)
    if f.is_file():
        return f
    if f.is_dir():
        return f / name
    if ref.isdigit():
        for s in paths.profiles(p):
            if s["slot"] == int(ref):
                return Path(s["dir"]) / name
    raise NotFound(f"save not found: {ref} (slot number, profile folder or file)")


@cmd("save", "save files: info | decode <file> | mods <slot> | set-mods <slot> <profile.json>")
def c_save(a):
    p = paths.discover()
    if a.action == "info":
        emit({"ok": True, "saves": paths.profiles(p)})
        return
    if not a.target:
        raise Usage("save needs a slot or file", "ddforge save decode 0")
    f = _save_file(p, a.target)
    data = f.read_bytes()
    if a.action == "decode":
        doc = dson.decode(data) if dson.is_dson(data) else None
        obj = dson.to_python(doc.root) if doc else json.loads(data.decode("utf-8-sig"))
        if a.out:
            Path(a.out).write_text(json.dumps(obj, indent=2, ensure_ascii=False), encoding="utf-8")
            emit({"ok": True, "file": str(f), "out": a.out})
        else:
            emit({"ok": True, "file": str(f), "data": obj}, True)
    elif a.action == "mods":
        if not dson.is_dson(data):
            json.loads(data.decode("utf-8-sig"))  # raises for a file that is not a save
            emit({"ok": True, "file": str(f), "mods": [], "note": "new campaign (plain JSON): no mods recorded yet"})
        else:
            emit({"ok": True, "file": str(f), "mods": dson.read_applied_mods(dson.decode(data))})
    elif a.action == "set-mods":
        if not a.profile:
            raise Usage("set-mods needs a profile json", "ddforge save set-mods 0 all_mods.mod_profile.json")
        prof = json.loads(Path(a.profile).read_text(encoding="utf-8"))
        if not isinstance(prof, dict) or not isinstance(prof.get("mods"), list):
            raise Usage("profile json needs a \"mods\" list", 'write {"version":1,"mods":[{"name":..,"source":..}]}')
        m = re.fullmatch(r"\d+", a.target or "") or re.search(r"profile_(\d+)", str(a.target or ""))
        if not m:
            raise Usage(f"cannot tell the save slot from {a.target!r}", "ddforge save set-mods <slot number> <profile.json>")
        res = engine.patch_saves(p, prof["mods"], slots={int(m.group(m.lastindex or 0))})
        emit({"ok": all("error" not in r for r in res), "results": res,
              "note": "close the game first; Steam Cloud uploads the change on next launch"})
    else:
        raise Usage(f"unknown save action {a.action}", "info | decode | mods | set-mods")


@cmd("loc2", "localization: decode <file.loc2> | build <mod folder> (official compiler) | compile <xml...> -o out")
def c_loc2(a):
    if a.action == "decode":
        L = loc2.decode(Path(a.items[0]).read_bytes())
        q = a.id
        rows = []
        for h, groups in L.entries.items():
            if q and loc2.string_hash(q) != h:
                continue
            rows.append({"hash": h, "texts": L.texts(h)})
        emit({"ok": True, "entries": len(L), "rows": rows}, a.full)
    elif a.action == "compile":
        if not a.out:
            raise Usage("compile needs -o <folder>", "ddforge loc2 compile strings.xml -o localization")
        rows = loc2.parse_string_tables([Path(x).read_bytes() for x in a.items])
        out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
        tokens = sum(1 for r in rows.values() for _i, t in r if re.search(r"\{colour_start|\{icon", t))
        written = []
        for lang, r in rows.items():
            f = out / f"{a.prefix + '_' if a.prefix else ''}{lang}.loc2"
            f.write_bytes(loc2.compile_rows(r)); written.append(str(f))
        emit({"ok": True, "written": written,
              "warning": f"{tokens} strings use colour/icon tags; use `loc2 build` (official compiler) for those" if tokens else None})
    elif a.action == "build":
        emit(build_localization(_paths(), Path(a.items[0])))
    else:
        raise Usage(f"unknown loc2 action {a.action}", "decode | compile | build")


def build_localization(p: paths.Paths, mod_dir: Path) -> dict:
    """Run the game's own localization.exe the way its localization.bat does: from the mod's
    localization folder with project_paths.txt = "..". It compiles localization/*.string_table.xml
    into <language>.loc2; those are renamed <mod>_<language>.loc2 so they never replace the game's
    own english.loc2 etc. Nothing in the game folder is touched."""
    tool = p.game / "_windows" / "win32" / "localization.exe"
    if not tool.is_file():
        raise NotFound(f"{tool} missing (verify the game files in Steam)")
    loc_dir = mod_dir / "localization"
    if not list(loc_dir.glob("*.string_table.xml")):
        raise NotFound(f"no localization/*.string_table.xml in {mod_dir}")
    prefix = re.sub(r"[^a-z0-9_]+", "_", mod_dir.name.lower()).strip("_") or "mod"
    pp = loc_dir / "project_paths.txt"
    had_pp = pp.exists()
    old_pp = pp.read_bytes() if had_pp else b""
    log = loc_dir / ".ddforge_localization.log"
    before = {f.name for f in loc_dir.glob("*.loc2")}
    try:
        pp.write_bytes(b"..")
        with open(log, "wb") as out:
            proc = subprocess.Popen([str(tool)], cwd=loc_dir, stdout=out, stderr=subprocess.STDOUT)
            try:
                rc = proc.wait(timeout=120)
            except subprocess.TimeoutExpired:
                proc.kill()
                rc = None
    finally:
        if had_pp:
            pp.write_bytes(old_pp)
        else:
            pp.unlink(missing_ok=True)
    text = log.read_text(encoding="utf-8", errors="replace")
    log.unlink(missing_ok=True)
    written = []
    for f in loc_dir.glob("*.loc2"):
        lang = f.stem
        if f.name in before and not lang.isalpha():
            continue  # an existing prefixed file
        if lang.isalpha():  # tool output: <language>.loc2
            dst = loc_dir / f"{prefix}_{lang}.loc2"
            os.replace(f, dst)
            written.append(str(dst))
    ok = "SUCCESS" in text and bool(written)
    return {"ok": ok, "exit": rc, "written": written, "tool_output": text[-1500:],
            **({} if ok else {"fix": "read tool_output; the tool needs valid string_table.xml"})}


@cmd("audio", "sound events: events [words] | render <event> -o x.wav [--mod d] | replace <event> <x.wav> --mod d | remaps [words]")
def c_audio(a):
    p = _paths()
    try:
        if a.action == "events":
            rows = audio.list_events(p.game, " ".join(a.items))
            emit({"ok": True, "count": len(rows), "events": rows}, a.full)
        elif a.action == "remaps":
            all_mods, _ = mods.scan_all(p)
            emit({"ok": True, **audio.remaps([(m.label, m.path) for m in all_mods], " ".join(a.items))}, a.full)
        elif a.action == "render":
            if len(a.items) != 1 or not a.out:
                raise Usage("render needs one event and -o <file.wav>",
                            "ddforge audio render event:/general/char/crit_hero -o crit.wav", "ddforge audio events crit")
            emit({"ok": True, **audio.render(p.game, a.items[0], Path(a.out), Path(a.mod) if a.mod else None)})
        else:
            if len(a.items) != 2 or not a.mod:
                raise Usage("replace needs an event, a WAV and --mod <mod folder>",
                            "ddforge audio replace event:/general/char/crit_hero crit.wav --mod MyMod",
                            "ddforge audio events crit")
            if not Path(a.items[1]).is_file():
                raise NotFound(f"no such sound: {a.items[1]}")
            r = audio.replace(p.game, a.items[0], Path(a.items[1]), Path(a.mod), a.stage, a.layer)
            emit(r)
            return 0 if r["ok"] else 1
    except audio.AudioError as e:
        emit({"ok": False, "error": str(e), "fix": e.fix or "check the inputs", "next": "ddforge audio events"})
        return 1


@cmd("timescript", "check a mod's combat timescripts for position expressions vanilla never uses: timescript <folder | file.times>")
def c_timescript(a):
    target = Path(a.target)
    if not target.exists():
        raise NotFound(f"no such folder or file: {target}")
    r = timescript.check(_paths().game, target)
    emit(r)
    return 0 if r["ok"] else 1


PROJECT_XML = """<?xml version="1.0" encoding="utf-8"?>
<project>
\t<ItemDescriptionShort/>
\t<ModDataPath>{path}</ModDataPath>
\t<Title>{title}</Title>
\t<Language>english</Language>
\t<UpdateDetails/>
\t<Visibility>private</Visibility>
\t<UploadMode>direct_upload</UploadMode>
\t<VersionMajor>0</VersionMajor>
\t<VersionMinor>1</VersionMinor>
\t<TargetBuild>0</TargetBuild>
\t<Tags>
{tags}\t</Tags>
\t<ItemDescription>{desc}</ItemDescription>
</project>
"""


def _project_xml(mod_dir: Path, title: str, tags: list[str], desc: str) -> str:
    esc = lambda s: s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return PROJECT_XML.format(path=str(mod_dir.resolve()).replace("\\", "/"), title=esc(title),
                              tags="".join(f"\t\t<Tags>{esc(t)}</Tags>\n" for t in tags), desc=esc(desc))


@cmd("new-mod", "scaffold a mod folder (project.xml, preview icon, localization template)")
def c_new_mod(a):
    p = paths.discover()
    base = Path(a.dir) if a.dir else (p.game / "mods" if p.game else None)
    if not base:
        raise NotFound("game not found; pass --dir")
    folder = re.sub(r"[^A-Za-z0-9_\-]+", "_", a.name).strip("_") or "NewMod"
    d = base / folder
    if d.exists() and any(d.iterdir()):
        raise Usage(f"{d} already exists and is not empty", "pick another name or --dir")
    (d / "localization").mkdir(parents=True, exist_ok=True)
    (d / "project.xml").write_text(_project_xml(d, a.name, a.tags or [], a.desc or a.name), encoding="utf-8")
    (d / "localization" / f"{folder.lower()}.string_table.xml").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n<root>\n  <language id="english">\n'
        '    <entry id="example_string_id"><![CDATA[Example text]]></entry>\n  </language>\n</root>\n', encoding="utf-8")
    if p.game:
        # placeholder preview icon: a vanilla hero portrait
        portrait = next((p.game / "heroes" / "crusader").glob("*portrait*.png"), None) or \
            next((p.game / "heroes" / "crusader").rglob("*.png"), None)
        if portrait:
            shutil.copyfile(portrait, d / "preview_icon.png")
    emit({"ok": True, "mod": str(d), "next": ["put game files under matching folders (heroes/, effects/, ...)",
                                              f"ddforge loc2 build \"{d}\"", "ddforge apply"]})


def _swap(text: str, base: str, new: str) -> str:
    return re.sub(rf"(?<![a-z0-9]){re.escape(base)}(?![a-z0-9])|{re.escape(base)}(?=_)", new, text)


@cmd("new-hero", "clone a vanilla hero class into a new class mod: new-hero <base_class> <new_id> [--title T]")
def c_new_hero(a):
    p = _paths()
    base, new = a.base.lower(), a.new_id.lower()
    if not re.fullmatch(r"[a-z][a-z0-9_]{2,30}", new):
        raise Usage("new_id must be lowercase letters, digits, underscore (3-31 chars)", "ddforge new-hero crusader paladin")
    src = p.game / "heroes" / base
    if not src.is_dir():
        raise NotFound(f"no vanilla hero class {base} (see {p.game / 'heroes'})")
    title = a.title or new.replace("_", " ").title() + " Class"
    d = (Path(a.dir) if a.dir else p.game / "mods") / re.sub(r"[^A-Za-z0-9_]+", "", title.title())
    if d.exists() and any(d.iterdir()):
        raise Usage(f"{d} already exists and is not empty", "use --title or --dir")
    text_ext = (".darkest", ".json", ".atlas", ".txt", ".xml")
    n = 0
    for f in src.rglob("*"):
        if not f.is_file():
            continue
        rel = Path(*[_swap(x, base, new) for x in f.relative_to(src).parts])
        out = d / "heroes" / new / rel
        out.parent.mkdir(parents=True, exist_ok=True)
        if f.suffix.lower() in text_ext:
            out.write_text(_swap(f.read_text(encoding="utf-8-sig", errors="replace"), base, new), encoding="utf-8")
        else:
            shutil.copyfile(f, out)
        n += 1
    up = p.game / "upgrades" / "heroes" / f"{base}.upgrades.json"
    if up.is_file():
        o = d / "upgrades" / "heroes" / f"{new}.upgrades.json"
        o.parent.mkdir(parents=True, exist_ok=True)
        o.write_text(_swap(up.read_text(encoding="utf-8-sig"), base, new), encoding="utf-8")
    camp = json.loads((p.game / "raid" / "camping" / "default.camping_skills.json").read_text(encoding="utf-8-sig"))
    own = [s for s in camp["skills"] if s.get("hero_classes") == [base]]
    shared = [s["id"] for s in camp["skills"] if base in s.get("hero_classes", []) and s.get("hero_classes") != [base]]
    if own:
        for s in own:
            s["id"] = f"{new}_{s['id']}"
            s["hero_classes"] = [new]
        o = d / "raid" / "camping" / f"{new}.camping_skills.json"
        o.parent.mkdir(parents=True, exist_ok=True)
        icons = p.game / "raid" / "camping" / "skill_icons"
        (d / "raid" / "camping" / "skill_icons").mkdir(exist_ok=True)
        for sk in own:  # the game looks for camp_skill_<id>.png
            src_icon = icons / f"camp_skill_{sk['id'][len(new) + 1:]}.png"
            if src_icon.is_file():
                shutil.copyfile(src_icon, d / "raid" / "camping" / "skill_icons" / f"camp_skill_{sk['id']}.png")
        o.write_text(json.dumps({"skills": own}, indent=2), encoding="utf-8")
    # strings: every vanilla english entry whose id names the base class
    rows = loc2.parse_string_tables([f.read_bytes() for f in sorted((p.game / "localization").glob("*.string_table.xml"))])
    ids = {}
    for sid, t in rows.get("english", []):
        if re.search(rf"(?<![a-z]){re.escape(base)}(?![a-z])", sid):
            ids.setdefault(_swap(sid, base, new), []).append(t)
    for s in own:
        old_id = s["id"][len(new) + 1:]
        for sid, t in rows.get("english", []):
            if sid.endswith("_" + old_id) and sid.startswith("camping_skill"):
                ids.setdefault(sid[: -len(old_id)] + s["id"], []).append(t)
    cls_name = new.replace("_", " ").title()
    ids[f"hero_class_name_{new}"] = [cls_name]
    (d / "localization").mkdir(parents=True, exist_ok=True)
    esc = lambda t: t.replace("]]>", "]]]]><![CDATA[>")
    xml = ['<?xml version="1.0" encoding="UTF-8"?>', "<root>", '  <language id="english">']
    for sid, texts in ids.items():
        for t in texts:
            xml.append(f'    <entry id="{sid}"><![CDATA[{esc(t)}]]></entry>')
    xml += ["  </language>", "</root>", ""]
    with open(d / "localization" / f"{new}.string_table.xml", "w", encoding="utf-8", newline="") as fh:
        fh.write("\r\n".join(xml))  # texts keep the vanilla CRLF bytes; no newline translation
    (d / "project.xml").write_text(_project_xml(d, title, ["New Class"], f"{cls_name}: new hero class (clone of {base})."),
                                   encoding="utf-8")
    loc = None
    if not a.no_loc:
        try:
            loc = build_localization(p, d)
        except (NotFound, OSError, subprocess.SubprocessError) as e:
            loc = {"ok": False, "error": str(e)}
    emit({"ok": True, "mod": str(d), "files_copied": n, "camping_skills": [s["id"] for s in own],
          "shared_camping_skills_not_assigned": shared, "strings": len(ids), "localization": loc,
          "next": [f"edit heroes/{new}/{new}.info.darkest (stats, skills) and {new}.art.darkest",
                   f"replace sprites under heroes/{new}/ (Spine .skel/.atlas/.png)",
                   f"edit localization/{new}.string_table.xml, then ddforge loc2 build \"{d}\"",
                   "ddforge apply   (or launch through Enable All Mods)"]})


@cmd("upload", "upload a mod to the Steam Workshop with the game's own uploader (needs --yes)")
def c_upload(a):
    p = _paths()
    d = Path(a.mod)
    if not (d / "project.xml").is_file():
        raise NotFound(f"{d}/project.xml missing (ddforge new-mod writes one)")
    tool = p.game / "_windows" / "steam_workshop_upload.exe"
    if not a.yes:
        emit({"ok": False, "error": "upload publishes to the Steam Workshop", "fix": "re-run with --yes",
              "would_run": [str(tool), str((d / "project.xml").resolve())]})
        return 2
    r = subprocess.run([str(tool), str((d / "project.xml").resolve())], cwd=tool.parent, capture_output=True, text=True)
    emit({"ok": r.returncode == 0, "exit": r.returncode, "stdout": r.stdout[-3000:], "stderr": r.stderr[-2000:]})
    return 0 if r.returncode == 0 else 1


@cmd("launch", "start the game with a mod profile: launch [--profile f] [--slot N]")
def c_launch(a):
    p = _paths()
    prof = Path(a.profile) if a.profile else Path.home() / "Documents" / "ddforge" / "all_mods.mod_profile.json"
    if not prof.is_file():
        raise NotFound(f"{prof} missing; run ddforge apply first")
    args = [str(p.exe)]
    if a.slot is not None:
        args += ["-profile", f"steam_profile_{a.slot}", "-skipfeflow"]
    args += ["-mod_profile", str(prof)]
    env = dict(os.environ, SteamAppId="262060", SteamGameId="262060")
    proc = subprocess.Popen(args, cwd=str(p.exe.parent), env=env)
    emit({"ok": True, "pid": proc.pid, "args": args})


@cmd("merge", "merge one game file from several versions (low to high priority): merge <rel> <files...> -o out")
def c_merge(a):
    blobs = [Path(f).read_bytes() for f in a.files]
    data = merge.merge_files(a.rel.lower(), blobs)
    Path(a.out).write_bytes(data)
    emit({"ok": True, "out": a.out, "bytes": len(data)})


from . import artcli  # noqa: E402  art, new-skin, new-monster (they use the helpers above)


# ---- parser -------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="ddforge", description=__doc__.splitlines()[0])
    ap.add_argument("--version", action="version", version=__version__)
    sub = ap.add_subparsers(dest="command")
    def add(name, fn, *spec):
        sp = sub.add_parser(name, help=COMMANDS[name])
        sp.add_argument("--json", action="store_true", help="JSON output (always on)")
        sp.add_argument("--full", action="store_true", help="no 8 KB listing limit")
        for s in spec:
            s(sp)
        sp.set_defaults(fn=fn)
    cfg = lambda sp: sp.add_argument("--config", help="Enable All Mods ini")
    add("capabilities", c_capabilities)
    add("doctor", c_doctor)
    add("plan", c_plan, cfg, lambda sp: sp.add_argument("--report", help="folder for the text report"))
    add("apply", c_apply, cfg, lambda sp: sp.add_argument("--profile", help="profile json to write"))
    add("mods", c_mods, lambda sp: sp.add_argument("query", nargs="?"))
    add("conflicts", c_conflicts, cfg, lambda sp: sp.add_argument("--file", help="only paths containing this"))
    add("validate", c_validate, cfg)
    add("save", c_save, lambda sp: sp.add_argument("action", choices=["info", "decode", "mods", "set-mods"]),
        lambda sp: sp.add_argument("target", nargs="?"), lambda sp: sp.add_argument("profile", nargs="?"),
        lambda sp: sp.add_argument("-o", "--out"))
    add("loc2", c_loc2, lambda sp: sp.add_argument("action", choices=["decode", "compile", "build"]),
        lambda sp: sp.add_argument("items", nargs="+"), lambda sp: sp.add_argument("-o", "--out"),
        lambda sp: sp.add_argument("--id", help="decode: only this string id"),
        lambda sp: sp.add_argument("--prefix", default="", help="compile: file name prefix"))
    add("audio", c_audio, lambda sp: sp.add_argument("action", choices=["events", "render", "replace", "remaps"]),
        lambda sp: sp.add_argument("items", nargs="*"), lambda sp: sp.add_argument("-o", "--out"),
        lambda sp: sp.add_argument("--mod", help="mod folder: replace writes there, render plays its remap"),
        lambda sp: sp.add_argument("--stage", default="campaign", choices=audio.STAGES, help="when the game loads the bank"),
        lambda sp: sp.add_argument("--layer", default="", help="replace: the layer that plays this sample (default: the longest)"))
    add("timescript", c_timescript, lambda sp: sp.add_argument("target"))
    add("new-mod", c_new_mod, lambda sp: sp.add_argument("name"), lambda sp: sp.add_argument("--dir"),
        lambda sp: sp.add_argument("--tags", nargs="*"), lambda sp: sp.add_argument("--desc"))
    add("new-hero", c_new_hero, lambda sp: sp.add_argument("base"), lambda sp: sp.add_argument("new_id"),
        lambda sp: sp.add_argument("--title"), lambda sp: sp.add_argument("--dir"),
        lambda sp: sp.add_argument("--no-loc", action="store_true", help="skip the localization build"))
    artcli.register(add, lambda sp: sp.add_argument("--mod", action="append",
                                                    help="mod folder searched before the game (repeat)"))
    add("upload", c_upload, lambda sp: sp.add_argument("mod"), lambda sp: sp.add_argument("--yes", action="store_true"))
    add("launch", c_launch, lambda sp: sp.add_argument("--profile"), lambda sp: sp.add_argument("--slot", type=int))
    add("merge", c_merge, lambda sp: sp.add_argument("rel"), lambda sp: sp.add_argument("files", nargs="+"),
        lambda sp: sp.add_argument("-o", "--out", required=True))
    return ap


def main(argv: list[str] | None = None) -> int:
    ap = build_parser()
    argv = sys.argv[1:] if argv is None else argv
    if not argv:
        emit({"ok": False, "error": "no command", "fix": "pass a command", "next": "ddforge capabilities"})
        return 2

    subs = ap._subparsers._group_actions[0].choices  # type: ignore[union-attr]

    def usage_error(msg):
        # argparse reports stray arguments of a command on the top parser: name the command all the same.
        name = next((x for x in argv if not x.startswith("-")), "")
        close = [name] if name in subs else difflib.get_close_matches(name, subs, n=1, cutoff=0.7)
        if close:
            raise Usage(msg, f"ddforge {close[0]} --help shows its arguments", f"ddforge {close[0]} --help")
        raise Usage(msg, "ddforge capabilities lists every command")
    for sp in (ap, *subs.values()):
        sp.error = usage_error  # type: ignore[assignment]
    try:
        a = ap.parse_args(argv)
        if not getattr(a, "fn", None):
            raise Usage("no command", "pass a command")
        rc = a.fn(a)
        return rc or 0
    except Usage as e:
        emit({"ok": False, "error": str(e), "fix": e.fix, "next": e.next})
        return 2
    except NotFound as e:
        emit({"ok": False, "error": str(e), "fix": "check the path; ddforge doctor", "next": "ddforge doctor"})
        return 3
    except FileNotFoundError as e:
        emit({"ok": False, "error": f"not found: {e.filename or e}", "fix": "check the path",
              "next": "ddforge doctor"})
        return 3
    except Exception as e:  # every failure stays one JSON envelope on stdout
        emit({"ok": False, "error": f"{type(e).__name__}: {e}"[:1500],
              "fix": "check the input file; ddforge doctor shows the paths in use", "next": "ddforge doctor"})
        return 1


if __name__ == "__main__":
    sys.exit(main())
