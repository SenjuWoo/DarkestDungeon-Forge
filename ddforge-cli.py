"""Entry for any shell: python ddforge-cli.py <command>. No install, no cmd.exe quoting."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))
from ddforge.cli import main  # noqa: E402

sys.exit(main())
