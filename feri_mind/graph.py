import json
import re
from pathlib import Path

from .util import WORKSPACE_DIR, atomic_write


def entity_id(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", str(name).lower()).strip("_")
    return f"e:{slug or 'unknown'}"


def episode_node_id(ep_id: str) -> str:
    return f"p:{ep_id}"


class GraphStore:
    def __init__(self, workspace_dir: Path | None = None, episodes: list[dict] | None = None, facts: list[dict] | None = None):
        self.workspace_dir = workspace_dir or WORKSPACE_DIR
        self.graph_path = self.workspace_dir / "graph.json"
        self.workspace_dir.mkdir(parents=True, exist_ok=True)
        self.data = {"version": 1, "nodes": {}, "edges": []}
        self._load_or_rebuild(episodes or [], facts or [])

    def _load_or_rebuild(self, episodes: list[dict], facts: list[dict]) -> None:
        if not self.graph_path.exists():
            return
        try:
            raw = self.graph_path.read_text(encoding="utf-8")
            obj = json.loads(raw)
            if (
                isinstance(obj, dict)
                and isinstance(obj.get("nodes"), dict)
                and isinstance(obj.get("edges"), list)
            ):
                self.data = {
                    "version": obj.get("version", 1),
                    "nodes": obj["nodes"],
                    "edges": obj["edges"],
                }
                return
        except Exception:
            pass
        # Corrupt or invalid graph.json -> rebuild from episodes + facts
        self.rebuild(episodes, facts)

    def save(self) -> None:
        atomic_write(self.graph_path, json.dumps(self.data, ensure_ascii=False))

    def _ensure_entity(self, name: str, ep_id: str | None = None) -> str:
        eid = entity_id(name)
        nodes = self.data["nodes"]
        if eid not in nodes:
            nodes[eid] = {
                "kind": "entity",
                "name": str(name).strip(),
                "aliases": [],
                "episode_ids": [],
            }
        if ep_id and ep_id not in nodes[eid]["episode_ids"]:
            nodes[eid]["episode_ids"].append(ep_id)
        return eid

    def _ensure_episode(self, ep_id: str) -> str:
        pid = episode_node_id(ep_id)
        if pid not in self.data["nodes"]:
            self.data["nodes"][pid] = {"kind": "episode"}
        return pid

    def _add_fact_edge(self, src: str, dst: str, relation: str, ep_id: str) -> None:
        rel = str(relation).strip()
        for e in self.data["edges"]:
            if e.get("kind") == "fact" and e.get("src") == src and e.get("dst") == dst and e.get("relation") == rel:
                sids = e.setdefault("source_ids", [])
                if ep_id not in sids:
                    sids.append(ep_id)
                return
        self.data["edges"].append({
            "src": src,
            "dst": dst,
            "kind": "fact",
            "relation": rel,
            "weight": 1.0,
            "source_ids": [ep_id] if ep_id else [],
        })

    def _add_simple_edge(self, src: str, dst: str, kind: str, weight: float = 1.0) -> None:
        for e in self.data["edges"]:
            if e.get("kind") == kind and (
                (e.get("src") == src and e.get("dst") == dst)
                or (e.get("src") == dst and e.get("dst") == src)
            ):
                return
        self.data["edges"].append({
            "src": src,
            "dst": dst,
            "kind": kind,
            "weight": float(weight),
        })

    def add_episode_graph(
        self,
        ep_id: str,
        facts: list[dict] | None = None,
        triples: list[dict] | None = None,
        aliases: list[dict] | None = None,
        save: bool = True,
    ) -> None:
        pid = self._ensure_episode(ep_id)

        for t in (triples or [])[:5]:
            if not isinstance(t, dict):
                continue
            s = str(t.get("s", "")).strip()
            p = str(t.get("p", "")).strip()
            o = str(t.get("o", "")).strip()
            if not (s and p and o):
                continue
            s_id = self._ensure_entity(s, ep_id)
            o_id = self._ensure_entity(o, ep_id)
            self._add_fact_edge(s_id, o_id, p, ep_id)
            self._add_simple_edge(pid, s_id, "mention", 1.0)
            self._add_simple_edge(pid, o_id, "mention", 1.0)

        for f in (facts or []):
            if not isinstance(f, dict):
                continue
            s = str(f.get("subject", "")).strip()
            p = str(f.get("predicate", "")).strip()
            o = str(f.get("object", "")).strip()
            if not (s and o):
                continue
            s_id = self._ensure_entity(s, ep_id)
            o_id = self._ensure_entity(o, ep_id)
            if p:
                self._add_fact_edge(s_id, o_id, p, ep_id)
            self._add_simple_edge(pid, s_id, "mention", 1.0)
            self._add_simple_edge(pid, o_id, "mention", 1.0)

        for al in (aliases or []):
            if not isinstance(al, dict):
                continue
            name = str(al.get("name", "")).strip()
            same_as = str(al.get("same_as", "")).strip()
            if not (name and same_as):
                continue
            n_id = self._ensure_entity(name, ep_id)
            s_id = self._ensure_entity(same_as, ep_id)
            n_aliases = self.data["nodes"][n_id].setdefault("aliases", [])
            if same_as.lower() not in [a.lower() for a in n_aliases]:
                n_aliases.append(same_as)
            s_aliases = self.data["nodes"][s_id].setdefault("aliases", [])
            if name.lower() not in [a.lower() for a in s_aliases]:
                s_aliases.append(name)
            if n_id != s_id:
                self._add_simple_edge(n_id, s_id, "synonym", 1.0)

        if save:
            self.save()

    def add_reflection_node(self, reflection_id: str, source_ids: list[str], save: bool = True) -> None:
        rpid = f"p:r:{reflection_id}"
        self.data["nodes"][rpid] = {"kind": "episode"}
        for sid in source_ids:
            target = episode_node_id(sid)
            if target in self.data["nodes"]:
                self._add_simple_edge(rpid, target, "related", 0.5)
        if save:
            self.save()

    def add_related_edge(self, ep1_id: str, ep2_id: str, weight: float = 0.5, save: bool = False) -> None:
        p1 = episode_node_id(ep1_id)
        p2 = episode_node_id(ep2_id)
        if p1 in self.data["nodes"] and p2 in self.data["nodes"] and p1 != p2:
            self._add_simple_edge(p1, p2, "related", weight)
        if save:
            self.save()

    def remove_episode(self, ep_id: str, save: bool = True) -> None:
        pid = episode_node_id(ep_id)
        self.data["nodes"].pop(pid, None)
        self.data["edges"] = [
            e for e in self.data["edges"]
            if e.get("src") != pid and e.get("dst") != pid
        ]
        for node in self.data["nodes"].values():
            if node.get("kind") == "entity" and ep_id in node.get("episode_ids", []):
                node["episode_ids"] = [x for x in node["episode_ids"] if x != ep_id]
        for e in self.data["edges"]:
            if "source_ids" in e and ep_id in e["source_ids"]:
                e["source_ids"] = [x for x in e["source_ids"] if x != ep_id]
        if save:
            self.save()

    def build_adjacency(self) -> dict[str, dict[str, float]]:
        adj: dict[str, dict[str, float]] = {nid: {} for nid in self.data["nodes"]}
        for e in self.data["edges"]:
            src = e.get("src")
            dst = e.get("dst")
            w = float(e.get("weight", 1.0))
            if src in adj and dst in adj and src != dst and w > 0:
                adj[src][dst] = adj[src].get(dst, 0.0) + w
                adj[dst][src] = adj[dst].get(src, 0.0) + w
        return adj

    def rebuild(self, episodes: list[dict], facts: list[dict]) -> None:
        self.data = {"version": 1, "nodes": {}, "edges": []}
        for ep in episodes:
            ep_id = str(ep.get("id", "")).strip()
            if ep_id:
                self._ensure_episode(ep_id)
        if facts:
            valid_facts = [f for f in facts if f.get("invalid_at") is None]
            if valid_facts:
                self.add_episode_graph("rebuilt_facts", facts=valid_facts, save=False)
        self.save()
