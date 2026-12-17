import hashlib
import subprocess
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR))

from feri_mind.eval import run_eval
from feri_mind.util import WORKSPACE_DIR


def _snapshot_workspace() -> dict[str, str]:
    snap = {}
    if not WORKSPACE_DIR.exists():
        return snap
    for p in sorted(WORKSPACE_DIR.rglob("*")):
        if p.is_file():
            snap[str(p.relative_to(WORKSPACE_DIR))] = hashlib.sha256(p.read_bytes()).hexdigest()
    return snap


def test_eval_passes_and_leaves_workspace_untouched():
    before = _snapshot_workspace()
    rc, report = run_eval()
    after = _snapshot_workspace()

    assert before == after
    assert rc == 0
    assert report["overall"][0] >= 20
    assert report["abstention"][0] >= 4


def test_eval_cli_flag():
    before = _snapshot_workspace()
    proc = subprocess.run(
        [sys.executable, "-m", "feri_mind", "--eval"],
        cwd=str(ROOT_DIR),
        capture_output=True,
        text=True,
    )
    after = _snapshot_workspace()

    assert before == after
    assert proc.returncode == 0
    assert "overall" in proc.stdout
