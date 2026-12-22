"""Combat timescripts (`scripts/timescript/*.times`): position expressions the engine is not known to handle.

A script may move fighters with `.expr` on an `area_pos` track. Shapes vanilla never uses are unproven: a
`hit` term inside one put struck characters on the attacker's side in game, with nothing in app.log. The
known shapes are read from the installed game, not listed here.
"""
from __future__ import annotations

import re
from pathlib import Path

_TWEEN = re.compile(r"^\s*tween:\s*(\S*area_pos\S*)\s.*?\.expr\s+(\"[^\"]*\"|\S+)")


def positions(text: str) -> list[tuple[int, str, str]]:
    """(line number, track, expression) of every absolute position tween."""
    out = []
    for n, line in enumerate(text.splitlines(), 1):
        m = _TWEEN.match(line.split("//", 1)[0])
        if m:
            out.append((n, m.group(1), m.group(2).strip('"').strip()))
    return out


def shape(expr: str) -> str:
    """The expression with numbers and target slots made generic."""
    s = re.sub(r"target\d", "targetK", expr)
    return re.sub(r"\s+", "", re.sub(r"(?<![A-Za-z_0-9.])\d+(?:\.\d+)?", "N", s))


def check(game: Path, target: Path) -> dict:
    def read(f: Path) -> str:
        return f.read_text(encoding="utf-8-sig", errors="replace")
    known: dict[str, str] = {}
    for f in sorted((game / "scripts" / "timescript").glob("*.times")):
        for _, _, e in positions(read(f)):
            known.setdefault(shape(e), e)
    files = [target] if target.is_file() else sorted(target.rglob("*.times"))
    bad = [{"file": f.name, "line": n, "track": track, "expr": e}
           for f in files for n, track, e in positions(read(f)) if shape(e) not in known]
    return {"ok": not bad, "files": len(files), "unproven_positions": bad, "vanilla_shapes": sorted(known.values())}
