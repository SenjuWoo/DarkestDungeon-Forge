"""Tracked public text names only SenjuWoo: no home paths, user names or e-mail addresses."""
import os
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PATTERNS = [re.compile(r"[A-Za-z]:[\\/]+Users[\\/]+", re.I), re.compile(r"@(gmail|outlook|hotmail)\.", re.I),
            re.compile(r"[A-Za-z]:[\\/]+Backup[\\/]", re.I)]


def tracked():
    try:
        out = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True).stdout
        files = [ROOT / f for f in out.splitlines()]
    except (OSError, subprocess.CalledProcessError):
        files = []
    return files or [p for p in ROOT.rglob("*") if p.is_file() and ".git" not in p.parts
                     and "lesson-inbox" not in p.parts and "__pycache__" not in p.parts]


def test_no_private_text():
    user = os.environ.get("USERNAME", "").lower()
    bad = []
    for f in tracked():
        if f.suffix.lower() not in (".py", ".md", ".txt", ".json", ".toml", ".cmd", ".ini", ".xml"):
            continue
        t = f.read_text(encoding="utf-8", errors="replace")
        if any(p.search(t) for p in PATTERNS) or (len(user) > 3 and re.search(rf"\b{re.escape(user)}\b", t, re.I)):
            bad.append(str(f.relative_to(ROOT)))
    assert not bad, bad
