"""Runs tools/pty_e2e.py against an installed `dirlume` (e.g. from pipx) in tmux. Opt-in: set DIRLUME_PTY_BIN."""
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.pty
BIN = os.environ.get("DIRLUME_PTY_BIN")


@pytest.mark.skipif(not BIN or not shutil.which("tmux"), reason="set DIRLUME_PTY_BIN=/path/to/dirlume and install tmux")
def test_pty_e2e(tmp_path):
    tool = Path(__file__).resolve().parents[1] / "tools" / "pty_e2e.py"
    r = subprocess.run([sys.executable, str(tool), BIN, str(tmp_path / "tree"), str(tmp_path / "log.json")],
                       capture_output=True, text=True, timeout=900)
    assert r.returncode == 0, r.stdout[-3000:]
