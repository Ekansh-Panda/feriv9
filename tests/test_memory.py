import datetime
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from feri_mind.loop import TurnLoop
from feri_mind.memory import MemoryStore
from feri_mind.protocol import set_mode
from feri_mind.util import load_config


def test_append_and_reload_persistence(tmp_path):
    store1 = MemoryStore(workspace_dir=tmp_path)
    store1.add_episode(summary="Ekansh studied physics", raw="USER: hi\nFERI: hey", importance=7, emotion="neutral")
    store1.add_fact("Ekansh", "goal", "IIIT-H UGEE 2027", importance=9)

    store2 = MemoryStore(workspace_dir=tmp_path)
    episodes = store2.load_episodes()
    facts = store2.load_facts(valid_only=True)
    assert len(episodes) == 1
    assert episodes[0]["summary"] == "Ekansh studied physics"
    assert len(facts) == 1
    assert facts[0]["object"] == "IIIT-H UGEE 2027"


def test_supersede_sets_invalid_at_and_excludes_old(tmp_path):
    store = MemoryStore(workspace_dir=tmp_path)
    f1 = store.add_fact("Ekansh", "favorite_language", "Java", importance=6)
    f2 = store.add_fact("Ekansh", "favorite_language", "Python", importance=8)

    all_facts = store.load_facts(valid_only=False)
    valid_facts = store.load_facts(valid_only=True)

    assert len(all_facts) == 2
    old = [f for f in all_facts if f["id"] == f1["id"]][0]
    assert old["invalid_at"] is not None
    assert len(valid_facts) == 1
    assert valid_facts[0]["id"] == f2["id"]
    assert valid_facts[0]["object"] == "Python"

    recalled = store.recall("favorite_language")
    texts = [r["text"] for r in recalled]
    assert any("Python" in t for t in texts)
    assert not any("Java" in t for t in texts)


def test_recall_ranking_respects_recency(tmp_path):
    store = MemoryStore(workspace_dir=tmp_path)
    now = datetime.datetime.now(datetime.timezone.utc)
    old_ts = (now - datetime.timedelta(days=10)).isoformat()
    new_ts = now.isoformat()

    store.add_fact("Ekansh", "study_topic", "old optics notes", importance=5, ts=old_ts)
    store.add_fact("Ekansh", "study_topic_recent", "new optics notes", importance=5, ts=new_ts)

    recalled = store.recall("optics notes", top_k=2)
    assert len(recalled) == 2
    assert "new optics notes" in recalled[0]["text"]


def test_malformed_extraction_fallback(tmp_path):
    store = MemoryStore(workspace_dir=tmp_path)
    res = store.extract_and_store("not valid json {{{", "I solved 20 math problems", "Nice work.")
    assert res["fallback"] is True
    assert res["facts"] == []
    episodes = store.load_episodes()
    assert len(episodes) == 1
    assert episodes[0]["importance"] == 5
    assert episodes[0]["emotion"] == "neutral"


def test_remember_tool_writes_fact_and_forget_invalidates(tmp_path, monkeypatch):
    monkeypatch.setenv("FERI_PROVIDER", "mock")
    set_mode("stdio")
    cfg = load_config()
    loop = TurnLoop(cfg, workspace_dir=tmp_path)

    loop.handle_turn({"id": "m1", "text": "remember: Ekansh | target_exam | UGEE 2027"})
    facts = loop.memory.load_facts(valid_only=True)
    assert any(f["predicate"] == "target_exam" and f["object"] == "UGEE 2027" for f in facts)

    loop.handle_command({"type": "command", "name": "forget", "args": {"query": "UGEE 2027"}})
    assert loop.memory.load_facts(valid_only=True) == []
    assert len(loop.memory.load_facts(valid_only=False)) >= 1
