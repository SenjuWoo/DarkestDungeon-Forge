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
