import json
import os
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


def test_no_command_is_usage():
    r = run()
    assert r.returncode == 2 and json.loads(r.stdout)["next"] == "ddforge capabilities"


def test_version_and_help_do_nothing():
    assert run("--version").returncode == 0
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
