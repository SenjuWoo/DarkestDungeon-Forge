"""Mod inventory: local (game/mods, incl. Vortex deployments) and Steam Workshop.

A mod is identified the way the game identifies it in saves and in
-mod_profile files: local mods by folder name with source "mod_local_source",
Workshop mods by published file id with source "Steam".
"""
from __future__ import annotations

import hashlib
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from .paths import Paths

LOCAL = "mod_local_source"
STEAM = "Steam"

# files a mod carries that the game does not load as content
META_NAMES = {"project.xml", "modfiles.txt", "preview_icon.png", "__folder_managed_by_vortex",
              "steam_workshop_uploader.log", "desktop.ini", "thumbs.db", ".ds_store"}
META_EXT = {".log", ".txt", ".md", ".pdf", ".psd", ".exe", ".lnk", ".url", ".zip", ".rar", ".7z",
            ".bak", ".xcf", ".kra", ".spine", ".docx", ".html", ".gif", ".jpg", ".jpeg"}
# top-level folders the game reads (probed from the install; this is the fallback)
DEFAULT_TOP = {"activity_log", "audio", "campaign", "colours", "curios", "cursors", "dungeons", "effects",
               "fe_flow", "fonts", "fx", "game_over", "heroes", "inventory", "loading_screen", "localization",
               "loot", "maps", "modes", "monsters", "overlays", "panels", "props", "raid", "raid_results",
               "scripts", "scrolls", "shaders", "shaders_d3d11", "shared", "trinkets", "upgrades",
               "user_information", "video", "dlc"}
OPTIONAL_DIR = re.compile(r"^(optional|optionals|alternative|alternatives|alt|variants?|extras?|addons?)$", re.I)
VISUAL_EXT = (".png", ".atlas", ".skel", ".art.darkest", ".bank", ".ogg", ".wav", ".colours.darkest")
PATCH_RX = re.compile(r"\b(patch(?:es)?|fix(?:ed)?|compat(?:ibility)?|hotfix|bugfix|addon|add-on|tweak|override)\b", re.I)
LIB_RX = re.compile(r"\b(shared assets|library|framework|resources|core files|common files|dependency)\b", re.I)


@dataclass
class ModFile:
    rel: str  # virtual path, lower case, forward slashes
    path: Path
    size: int
    mtime: float
    _digest: str | None = None

    def digest(self) -> str:
        if self._digest is None:
            h = hashlib.blake2b(digest_size=16)
            with open(self.path, "rb") as fh:
                for chunk in iter(lambda: fh.read(1 << 20), b""):
                    h.update(chunk)
            self._digest = h.hexdigest()
        return self._digest


@dataclass
class Mod:
    name: str
    source: str
    path: Path
    title: str
    published_id: str | None = None
    folder: str = ""  # folder name on disk (local mods are addressed by Title, Steam mods by id)
    has_manifest: bool = True
    files: dict[str, ModFile] = field(default_factory=dict)
    ignored: list[str] = field(default_factory=list)  # non-content files outside game folders
    nested_roots: list[str] = field(default_factory=list)
    vortex: bool = False
    kind: str = "content"

    @property
    def key(self) -> tuple[str, str]:
        return (self.name, self.source)

    @property
    def label(self) -> str:
        return f"{self.title.strip() or self.folder} [{'Steam ' + self.name if self.source == STEAM else 'local ' + self.folder}]"

    @property
    def newest(self) -> float:
        return max((f.mtime for f in self.files.values()), default=0.0)

    def entry(self) -> dict:
        return {"name": self.name, "source": self.source}


def top_dirs(game: Path | None) -> set[str]:
    tops = set(DEFAULT_TOP)
    if game and game.is_dir():
        for d in game.iterdir():
            if d.is_dir() and not d.name.startswith(("_", ".")) and d.name not in {"mods", "tools", "addons", "analytics", "pin"}:
                tops.add(d.name.lower())
    return tops


def _text(rx: str, xml: str, strip: bool = True) -> str | None:
    m = re.search(rf"<{rx}>(.*?)</{rx}>", xml, re.S)
    if not m:
        return None
    v = m.group(1).strip() if strip else m.group(1)
    cd = re.fullmatch(r"\s*<!\[CDATA\[(.*)\]\]>\s*", v, re.S)
    if cd:
        v = cd.group(1)
    for a, b in (("&apos;", "'"), ("&quot;", '"'), ("&amp;", "&"), ("&lt;", "<"), ("&gt;", ">")):
        v = v.replace(a, b)
    return v or None


def virtual_path(parts: list[str], tops: set[str]) -> str | None:
    """Return the game virtual path for a file given its path segments, or None.

    Handles wrapper folders (Vortex/zip roots) and dlc/<id>/features/<f>/ prefixes.
    """
    low = [p.lower() for p in parts]
    for i, seg in enumerate(low[:-1]):
        if seg == "dlc" and i + 2 < len(low):
            if "arena" in low[i + 1]:
                return None  # the multiplayer arena is its own mode: its files never stand in for campaign files
            j = i + 2
            if j + 1 < len(low) and low[j] == "features":
                j += 2
            if j < len(low) - 1 and low[j] in tops and low[j] != "dlc":
                return "/".join(low[j:])
            continue
        if seg in tops and seg != "dlc":
            return "/".join(low[i:])
    return None


def scan_mod(root: Path, name: str, source: str, tops: set[str]) -> Mod:
    """name: folder name. For local mods the game id becomes the project.xml Title
    (verified in-game: folder names are rejected, Titles accepted, missing manifest = not installed)."""
    title, pid, vortex, game_id, manifest = name, None, False, name, False
    px = root / "project.xml"
    if px.is_file():
        try:
            xml = px.read_text(encoding="utf-8-sig", errors="replace")
            manifest = True
            raw = _text("Title", xml, strip=False)
            title = (raw or "").strip() or name
            game_id = raw if raw is not None else ""
            pid = _text("PublishedFileId", xml)
            vortex = "generated by vortex" in xml.lower()
        except OSError:
            pass
    if source == STEAM:
        game_id = name
    mod = Mod(name=game_id, source=source, path=root, title=title, published_id=pid, vortex=vortex,
              folder=name, has_manifest=manifest or source == STEAM)
    nested: set[str] = set()
    for dirpath, _dirs, files in os.walk(root):
        rd = Path(dirpath).relative_to(root).parts
        for fn in files:
            low = fn.lower()
            if low == "__folder_managed_by_vortex":
                mod.vortex = True
                continue
            parts = list(rd) + [fn]
            if len(parts) == 1 and (low in META_NAMES or os.path.splitext(low)[1] in META_EXT or low.endswith(".xml")):
                continue
            fp = Path(dirpath) / fn
            if parts[0].lower() in tops and parts[0].lower() != "dlc":
                if os.path.splitext(low)[1] in {".psd", ".xcf", ".kra"}:
                    continue
                rel = "/".join(p.lower() for p in parts)
                try:
                    st = fp.stat()
                except OSError:
                    continue
                mod.files[rel] = ModFile(rel, fp, st.st_size, st.st_mtime)
            else:
                mod.ignored.append("/".join(parts))
                vp = virtual_path(parts, tops)
                if vp and len(parts) > 1 and parts[0].lower() != "dlc":
                    k = vp.split("/")[0]
                    idx = [p.lower() for p in parts].index(k) if k in [p.lower() for p in parts] else 0
                    nested.add("/".join(parts[:idx]))
    mod.nested_roots = sorted(n for n in nested if n)
    mod.kind = classify(mod)
    return mod


def classify(mod: Mod) -> str:
    text = f"{mod.title} {mod.name}"
    if PATCH_RX.search(text):
        return "patch"
    if LIB_RX.search(text):
        return "library"
    rels = list(mod.files)
    if rels and all(r.endswith(VISUAL_EXT) or "/anim/" in r or "/fx/" in r for r in rels):
        return "visual"
    if rels and sum(r.endswith(VISUAL_EXT) for r in rels) / len(rels) > 0.9 and not any(
            r.endswith((".info.darkest", ".upgrades.json")) for r in rels):
        return "visual"
    return "content"


def scan_all(paths: Paths) -> tuple[list[Mod], list[Path]]:
    """Return (mods, loose_files_in_mods_root)."""
    tops = top_dirs(paths.game)
    mods: list[Mod] = []
    loose: list[Path] = []
    if paths.local_mods and paths.local_mods.is_dir():
        for d in sorted(paths.local_mods.iterdir(), key=lambda x: x.name.lower()):
            if d.is_dir():
                mods.append(scan_mod(d, d.name, LOCAL, tops))
            elif d.is_file() and d.name.lower() not in META_NAMES and not d.name.lower().endswith(".json"):
                loose.append(d)
    if paths.workshop and paths.workshop.is_dir():
        for d in sorted(paths.workshop.iterdir(), key=lambda x: x.name):
            if d.is_dir() and d.name.isdigit():
                mods.append(scan_mod(d, d.name, STEAM, tops))
    return mods, loose


def vanilla_index(game: Path | None, tops: set[str]) -> dict[str, list[str]]:
    """basename -> virtual paths of the base game (including DLC folders)."""
    idx: dict[str, list[str]] = {}
    if not game:
        return idx
    for top in sorted(tops):
        base = game / top
        if not base.is_dir():
            continue
        for dirpath, _d, files in os.walk(base):
            rd = Path(dirpath).relative_to(game).parts
            for fn in files:
                vp = virtual_path(list(rd) + [fn], tops) if top == "dlc" else "/".join(p.lower() for p in list(rd) + [fn])
                if vp:
                    idx.setdefault(fn.lower(), []).append(vp)
    return {k: sorted(set(v)) for k, v in idx.items()}
