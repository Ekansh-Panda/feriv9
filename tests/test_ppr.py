import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from feri_mind.graph import GraphStore
from feri_mind.memory import MemoryStore
from feri_mind.ppr import personalized_pagerank


def test_ppr_scores_damping_dangling_empty():
    assert personalized_pagerank({}, {"a": 1.0}) == {}
    assert personalized_pagerank({"a": {}}, {}) == {}

    adj = {
        "a": {"b": 1.0},
        "b": {"a": 1.0, "c": 1.0},
        "c": {"b": 1.0},
        "d": {},  # dangling node
    }
    scores = personalized_pagerank(adj, {"a": 1.0, "d": 0.5}, damping=0.5)
    assert abs(sum(scores.values()) - 1.0) < 1e-5
    assert scores["a"] > scores["b"] > scores["c"]


def test_multihop_chain_ranking(tmp_path):
    mem = MemoryStore(workspace_dir=tmp_path)
    g = GraphStore(workspace_dir=tmp_path)

    ep_ab = mem.add_episode(summary="Yui inspired Feri", raw="u\nf", importance=5)
    ep_bc = mem.add_episode(summary="Feri planned Coqui voice", raw="u\nf", importance=5)
    ep_unrel = mem.add_episode(summary="Ekansh ate lunch today", raw="u\nf", importance=5)

    g.add_episode_graph(ep_ab["id"], triples=[{"s": "Yui", "p": "inspired", "o": "Feri"}], save=False)
    g.add_episode_graph(ep_bc["id"], triples=[{"s": "Feri", "p": "planned_voice", "o": "Coqui"}], save=False)
    g.add_episode_graph(ep_unrel["id"], triples=[{"s": "Ekansh", "p": "ate", "o": "lunch"}], save=True)

    res = mem.recall("Yui", top_k=3, graph=g, strengthen=False)
    ids = [r["id"] for r in res]
    assert ep_ab["id"] in ids
    assert ep_bc["id"] in ids
    assert ids.index(ep_bc["id"]) < ids.index(ep_unrel["id"])


def test_no_seeds_fallback_identical(tmp_path):
    mem = MemoryStore(workspace_dir=tmp_path)
    g = GraphStore(workspace_dir=tmp_path)

    ep1 = mem.add_episode(summary="Physics optics revision", raw="u\nf", importance=6)
    ep2 = mem.add_episode(summary="Chemistry organic notes", raw="u\nf", importance=7)
    g.add_episode_graph(ep1["id"], triples=[{"s": "Physics", "p": "topic", "o": "Optics"}], save=False)
    g.add_episode_graph(ep2["id"], triples=[{"s": "Chemistry", "p": "topic", "o": "Organic"}], save=True)

    r_v1 = mem.recall("unrelatedxyz", top_k=6, graph=None, strengthen=False)
    r_v2 = mem.recall("unrelatedxyz", top_k=6, graph=g, strengthen=False)
    assert r_v1 == r_v2


def test_1000_episode_latency(tmp_path):
    mem = MemoryStore(workspace_dir=tmp_path)
    g = GraphStore(workspace_dir=tmp_path)

    for i in range(1000):
        ep = mem.add_episode(summary=f"Study session {i} on topic_{i % 50}", raw="u\nf", importance=5)
        g.add_episode_graph(
            ep["id"],
            triples=[{"s": f"Topic{i % 50}", "p": "part_of", "o": f"Subject{i % 10}"}],
            save=False,
        )
    g.save()

    t0 = time.perf_counter()
    res = mem.recall("Topic5", top_k=6, graph=g, strengthen=False)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    assert len(res) == 6
    assert elapsed_ms < 100.0, f"1000-episode recall took {elapsed_ms:.1f} ms"


def test_recall_strengthens_and_temporal_query(tmp_path):
    mem = MemoryStore(workspace_dir=tmp_path)
    g = GraphStore(workspace_dir=tmp_path)

    ep = mem.add_episode(summary="Ekansh studies math", raw="u\nf", importance=6)
    g.add_episode_graph(ep["id"], triples=[{"s": "Ekansh", "p": "studies", "o": "math"}])
    mem.recall("Ekansh", top_k=6, graph=g, strengthen=True)
    reloaded = mem.load_episodes()
    assert reloaded[0]["strength"] == 10.5
    assert reloaded[0]["last_recalled"] is not None

    mem.add_fact("Ekansh", "target_score", "70", importance=7)
    mem.add_fact("Ekansh", "target_score", "75", importance=8)
    normal = mem.recall("target_score", top_k=6, graph=g, strengthen=False)
    temporal = mem.recall("what was the original target_score before", top_k=6, graph=g, strengthen=False)
    assert not any("70" in r["text"] for r in normal)
    assert any("70" in r["text"] for r in temporal)
