import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def run(*args):
    env = dict(os.environ, PYTHONPATH=str(ROOT / "src"))
    return subprocess.run([sys.executable, "-P", "-m", "ddforge", *args], capture_output=True, text=True,
                          env=env, cwd=ROOT)


def test_capabilities_bounded_and_complete():
    r = run("capabilities")
    assert r.returncode == 0 and len(r.stdout.encode()) < 8000
    cmds = json.loads(r.stdout)["commands"]
    for c in ("doctor", "plan", "apply", "validate", "save", "loc2", "new-mod", "new-hero", "upload"):
        assert c in cmds


def test_usage_error_envelope():
    r = run("no-such-command", "--json")
    assert r.returncode == 2 and r.stderr == ""
    env = json.loads(r.stdout)
    assert env["ok"] is False and env["error"] and "fix" in env and env["next"]
    # A near miss and a bad argument name the command to look at; piped JSON is compact.
    assert json.loads(run("docter").stdout)["next"] == "ddforge doctor --help"
    r = run("plan", "make a hero")
    assert r.returncode == 2 and json.loads(r.stdout)["next"] == "ddforge plan --help" and '": ' not in r.stdout


def test_doctor_names_an_outdated_installed_skill(tmp_path):
    from ddforge.cli import SKILL, _skill_copies
    f = tmp_path / ".claude" / "skills" / SKILL / "SKILL.md"
    f.parent.mkdir(parents=True)
    f.write_bytes((ROOT / "skills" / SKILL / "SKILL.md").read_bytes())
    assert [s["status"] for s in _skill_copies(tmp_path)] == ["ok"]  # no .agents folder: not reported
    f.write_text("old")
    (tmp_path / ".agents" / "skills").mkdir(parents=True)
    assert [s["status"] for s in _skill_copies(tmp_path)] == ["outdated", "missing"]


def test_no_command_is_usage():
    r = run()
    assert r.returncode == 2 and json.loads(r.stdout)["next"] == "ddforge capabilities"


def test_version_and_help_do_nothing():
    r = run("--version")
    versions = {r.stdout.split()[-1], (ROOT / "VERSION.txt").read_text().strip(),
                re.search(r'^version = "(.+)"', (ROOT / "pyproject.toml").read_text(), re.M).group(1)}
    assert r.returncode == 0 and len(versions) == 1, versions
    r = run("plan", "--help")
    assert r.returncode == 0 and "usage" in r.stdout.lower()


def test_agents_md_size_and_claude_pointer():
    assert len((ROOT / "AGENTS.md").read_bytes()) < 6000
    assert (ROOT / "CLAUDE.md").read_text().strip() == "@AGENTS.md"


def test_failures_are_json_envelopes(tmp_path):
    bad = tmp_path / "bad.string_table.xml"
    bad.write_text("<root><unclosed>", encoding="utf-8")
    r = run("loc2", "compile", str(bad), "-o", str(tmp_path / "o"))
    assert r.returncode == 1 and r.stderr == "" and json.loads(r.stdout)["ok"] is False
    r = run("loc2", "decode", str(tmp_path / "missing.loc2"))
    assert r.returncode == 3 and r.stderr == "" and json.loads(r.stdout)["error"].startswith("not found")


def test_listing_bound():
    from ddforge.cli import _bound, LIMIT
    big = {"ok": True, "merged": {f"k{i}": "x" * 900 for i in range(15)}, "dlc": {str(i): ["m" * 50] * 30 for i in range(40)}}
    out = _bound(big)
    assert len(json.dumps(out).encode()) <= LIMIT and out["ok"] is True
