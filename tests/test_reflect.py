import datetime
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from feri_mind.audit import AuditLogger
from feri_mind.graph import GraphStore
from feri_mind.memory import MemoryStore
from feri_mind.policy import BudgetGovernor
from feri_mind.provider import MockProvider
from feri_mind.reflect import run_reflection
from feri_mind.util import CHARTER_DIR, load_config


def test_reflection_threshold_gate_and_force(tmp_path):
    cfg = load_config()
    mem = MemoryStore(workspace_dir=tmp_path)
    g = GraphStore(workspace_dir=tmp_path)
    prov = MockProvider(cfg)
    audit = AuditLogger(workspace_dir=tmp_path)
    budget = BudgetGovernor(cap=60000, workspace_dir=tmp_path)

    mem.add_episode(summary="Short chat", raw="u\nf", importance=5)

    res_skip = run_reflection(cfg, mem, g, prov, audit, budget, force=False)
    assert res_skip["skipped"] is True
    assert "nothing to consolidate" in res_skip["message"]

    res_force = run_reflection(cfg, mem, g, prov, audit, budget, force=True)
    assert res_force["skipped"] is False
    assert res_force["insights"] >= 1
    assert budget.tokens > 0


def test_reflection_stores_insights_graph_core_block_and_archives(tmp_path):
    cfg = load_config()
    mem = MemoryStore(workspace_dir=tmp_path)
    g = GraphStore(workspace_dir=tmp_path)
    prov = MockProvider(cfg)
    audit = AuditLogger(workspace_dir=tmp_path)
    budget = BudgetGovernor(cap=60000, workspace_dir=tmp_path)

    (tmp_path / "core_block.md").write_text("User: Ekansh\n", encoding="utf-8")
    charter_before = (CHARTER_DIR / "feri.md").read_text(encoding="utf-8")

    # Add 10 recent high-importance episodes (sum >= 50)
    for i in range(10):
        ep = mem.add_episode(summary=f"Ekansh studied UGEE topic {i}", raw="u\nf", importance=6)
        g.add_episode_graph(ep["id"], triples=[{"s": "Ekansh", "p": "studied", "o": f"UGEE{i}"}], save=False)

    # Add 1 very old low-importance episode (R < 0.05) -> should be archived
    old_ts = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=40)).isoformat()
    old_ep = mem.add_episode(summary="Old forgotten snack", raw="u\nf", importance=4, ts=old_ts)
    g.add_episode_graph(old_ep["id"], triples=[{"s": "Ekansh", "p": "ate", "o": "snack"}], save=True)

    res = run_reflection(cfg, mem, g, prov, audit, budget, force=False)
    assert res["insights"] >= 1
    assert res["archived"] == 1

    # Reflections stored + graph nodes added
    refl_lines = (tmp_path / "reflections.jsonl").read_text(encoding="utf-8").strip().splitlines()
    assert len(refl_lines) >= 1
    first_refl = json.loads(refl_lines[0])
    assert f"p:r:{first_refl['id']}" in g.data["nodes"]

    # core_block.md updated with <= 5 bullets
    core_text = (tmp_path / "core_block.md").read_text(encoding="utf-8")
    assert "## Learned patterns" in core_text
    bullets = [ln for ln in core_text.splitlines() if ln.startswith("- ")]
    assert 1 <= len(bullets) <= 5

    # charter/feri.md untouched
    assert (CHARTER_DIR / "feri.md").read_text(encoding="utf-8") == charter_before

    # archive.jsonl has the old episode, episodes.jsonl no longer has it
    arch_lines = (tmp_path / "archive.jsonl").read_text(encoding="utf-8").strip().splitlines()
    assert len(arch_lines) == 1
    assert json.loads(arch_lines[0])["id"] == old_ep["id"]
    assert all(e["id"] != old_ep["id"] for e in mem.load_episodes())
    assert f"p:{old_ep['id']}" not in g.data["nodes"]

    # Audit row recorded
    rows = audit.load_all()
    assert any(r["tool"] == "memory.reflect" and r["decision"] == "allow" for r in rows)
