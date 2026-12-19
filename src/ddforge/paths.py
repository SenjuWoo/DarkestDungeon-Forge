"""Locate the Darkest Dungeon install, Workshop content, saves and Vortex staging.

Probes instead of pinned paths: environment overrides first (DD_GAME,
DD_WORKSHOP, DD_SAVES), then the Steam registry key and every library in
libraryfolders.vdf. Nothing here writes.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path

APP_ID = "262060"
GAME_DIR = "DarkestDungeon"


def _steam_roots() -> list[Path]:
    roots: list[Path] = []
    try:
        import winreg  # type: ignore

        for hive, key, val in ((winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", "SteamPath"),
                               (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath")):
            try:
                with winreg.OpenKey(hive, key) as k:
                    roots.append(Path(winreg.QueryValueEx(k, val)[0]))
            except OSError:
                pass
    except ImportError:
        pass
    for guess in (r"C:\Program Files (x86)\Steam", r"C:\Program Files\Steam",
                  os.path.expanduser("~/.local/share/Steam"), os.path.expanduser("~/.steam/steam")):
        roots.append(Path(guess))
    seen, out = set(), []
    for r in roots:
        key = str(r).lower()
        if key not in seen and r.is_dir():
            seen.add(key)
            out.append(r)
    return out


def steam_libraries() -> list[Path]:
    libs: list[Path] = []
    for root in _steam_roots():
        libs.append(root)
        vdf = root / "steamapps" / "libraryfolders.vdf"
        try:
            for m in re.finditer(r'"path"\s+"([^"]+)"', vdf.read_text(encoding="utf-8", errors="replace")):
                libs.append(Path(m.group(1).replace("\\\\", "\\")))
        except OSError:
            pass
    seen, out = set(), []
    for lib in libs:
        k = str(lib).lower()
        if k not in seen and lib.is_dir():
            seen.add(k)
            out.append(lib)
    return out


@dataclass
class Paths:
    game: Path | None = None
    workshop: Path | None = None
    save_roots: list[Path] = field(default_factory=list)
    vortex_staging: Path | None = None
    steam_root: Path | None = None

    @property
    def local_mods(self) -> Path | None:
        return self.game / "mods" if self.game else None

    @property
    def exe(self) -> Path | None:
        if not self.game:
            return None
        for sub in ("_windows/win64/Darkest.exe", "_windows/win32/Darkest.exe", "_linux/darkest.bin.x86_64"):
            p = self.game / sub
            if p.is_file():
                return p
        return None

    def as_dict(self) -> dict:
        return {
            "game": str(self.game) if self.game else None,
            "exe": str(self.exe) if self.exe else None,
            "workshop": str(self.workshop) if self.workshop else None,
            "local_mods": str(self.local_mods) if self.local_mods else None,
            "save_roots": [str(p) for p in self.save_roots],
            "vortex_staging": str(self.vortex_staging) if self.vortex_staging else None,
        }


def discover(game: str | os.PathLike | None = None) -> Paths:
    p = Paths()
    env_game = game or os.environ.get("DD_GAME")
    libs = steam_libraries()
    roots = _steam_roots()
    p.steam_root = roots[0] if roots else None
    if env_game and Path(env_game).is_dir():
        p.game = Path(env_game)
    else:
        for lib in libs:
            cand = lib / "steamapps" / "common" / GAME_DIR
            if cand.is_dir():
                p.game = cand
                break
    env_ws = os.environ.get("DD_WORKSHOP")
    if env_ws and Path(env_ws).is_dir():
        p.workshop = Path(env_ws)
    else:
        cands = []
        if p.game:  # workshop lives in the same library as the game
            cands.append(p.game.parent.parent / "workshop" / "content" / APP_ID)
        cands += [lib / "steamapps" / "workshop" / "content" / APP_ID for lib in libs]
        p.workshop = next((c for c in cands if c.is_dir()), None)
    env_sv = os.environ.get("DD_SAVES")
    if env_sv:
        p.save_roots = [Path(x) for x in env_sv.split(os.pathsep) if Path(x).is_dir()]
    else:
        for root in roots:
            ud = root / "userdata"
            if ud.is_dir():
                for user in ud.iterdir():
                    r = user / APP_ID / "remote"
                    if r.is_dir():
                        p.save_roots.append(r)
        docs = Path(os.path.expanduser("~/Documents/Darkest"))
        if docs.is_dir():
            p.save_roots.append(docs)
    appdata = os.environ.get("APPDATA")
    if appdata:
        v = Path(appdata) / "Vortex" / "darkestdungeon" / "mods"
        if v.is_dir():
            p.vortex_staging = v
    return p


def profiles(p: Paths) -> list[dict]:
    """Campaign save slots (profile_N with persist.game.json), newest first."""
    out = []
    for root in p.save_roots:
        for d in root.glob("profile_*"):
            g = d / "persist.game.json"
            if g.is_file():
                try:
                    slot = int(d.name.split("_", 1)[1])
                except ValueError:
                    continue
                out.append({"slot": slot, "dir": str(d), "game_file": str(g), "mtime": g.stat().st_mtime})
    out.sort(key=lambda x: -x["mtime"])
    return out
