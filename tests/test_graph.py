import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from feri_mind.graph import GraphStore, entity_id
from feri_mind.loop import TurnLoop
from feri_mind.memory import MemoryStore
from feri_mind.protocol import set_mode
from feri_mind.util import load_config


def test_graph_build_dedupe_and_atomic_reload(tmp_path):
    g1 = GraphStore(workspace_dir=tmp_path)
    g1.add_episode_graph(
        "ep1",
        triples=[{"s": "Feri", "p": "planned_voice", "o": "Voice"}],
    )
    g1.add_episode_graph(
        "ep2",
        triples=[{"s": "Feri", "p": "planned_voice", "o": "Voice"}],
    )

    fact_edges = [e for e in g1.data["edges"] if e.get("kind") == "fact"]
    assert len(fact_edges) == 1
    assert fact_edges[0]["source_ids"] == ["ep1", "ep2"]

    g2 = GraphStore(workspace_dir=tmp_path)
    assert entity_id("Feri") in g2.data["nodes"]
    assert "p:ep1" in g2.data["nodes"]
    assert "p:ep2" in g2.data["nodes"]


def test_graph_alias_merge_and_synonym_edge(tmp_path):
    g = GraphStore(workspace_dir=tmp_path)
    g.add_episode_graph(
        "ep1",
        triples=[{"s": "Feri", "p": "built_by", "o": "Ekansh"}],
        aliases=[{"name": "Feri", "same_as": "the project"}],
    )

    feri_node = g.data["nodes"][entity_id("Feri")]
    assert "the project" in feri_node["aliases"]
    syn_edges = [e for e in g.data["edges"] if e.get("kind") == "synonym"]
    assert len(syn_edges) == 1


def test_corrupt_graph_json_rebuilds_cleanly(tmp_path):
    mem = MemoryStore(workspace_dir=tmp_path)
    ep = mem.add_episode(summary="Ekansh builds Feri", raw="u\nf", importance=7)
    mem.add_fact("Ekansh", "builds", "Feri", importance=8)

    (tmp_path / "graph.json").write_text("{corrupt json!!!", encoding="utf-8")

    g = GraphStore(
        workspace_dir=tmp_path,
        episodes=mem.load_episodes(),
        facts=mem.load_facts(valid_only=False),
    )
    assert f"p:{ep['id']}" in g.data["nodes"]
    assert entity_id("Ekansh") in g.data["nodes"]
    assert entity_id("Feri") in g.data["nodes"]


def test_loop_graph_prefix_builds_graph(tmp_path, monkeypatch):
    monkeypatch.setenv("FERI_PROVIDER", "mock")
    set_mode("stdio")
    monkeypatch.setattr("feri_mind.loop.emit", lambda obj: None)
    cfg = load_config()
    loop = TurnLoop(cfg, workspace_dir=tmp_path)

    loop.handle_turn({"id": "g1", "text": "graph: Feri|inspired_by|Yui"})
    assert entity_id("Feri") in loop.graph.data["nodes"]
    assert entity_id("Yui") in loop.graph.data["nodes"]
    fact_edges = [e for e in loop.graph.data["edges"] if e.get("kind") == "fact"]
    assert any(e["relation"] == "inspired_by" for e in fact_edges)
