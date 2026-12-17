import datetime
import json
import math
import re
import uuid
from collections import Counter
from pathlib import Path

from .util import WORKSPACE_DIR, append_jsonl, atomic_write, now_iso


def tokenize(t: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", t.lower())


class BM25:
    def __init__(self, docs: list[str], k1: float = 1.5, b: float = 0.75):
        self.docs = [tokenize(d) for d in docs]
        self.N = len(self.docs)
        self.len = [len(d) for d in self.docs]
        self.avg = sum(self.len) / max(1, self.N)
        self.tf = [Counter(d) for d in self.docs]
        df = Counter()
        for d in self.docs:
            for w in set(d):
                df[w] += 1
        self.idf = {w: math.log(1 + (self.N - n + 0.5) / (n + 0.5)) for w, n in df.items()}
        self.k1 = k1
        self.b = b

    def scores(self, q: str) -> list[float]:
        qw = tokenize(q)
        out = []
        for i, tf in enumerate(self.tf):
            s = 0.0
            for w in qw:
                if w not in tf:
                    continue
                f = tf[w]
                idf = self.idf.get(w, 0.0)
                s += idf * f * (self.k1 + 1) / (f + self.k1 * (1 - self.b + self.b * self.len[i] / max(1.0, self.avg)))
            out.append(s)
        return out


def _parse_ts(ts_str: str) -> datetime.datetime:
    try:
        dt = datetime.datetime.fromisoformat(ts_str)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        return dt
    except Exception:
        return datetime.datetime.now(datetime.timezone.utc)


def _load_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    items = []
    try:
        with open(path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                    if isinstance(obj, dict):
                        items.append(obj)
                except json.JSONDecodeError:
                    continue
    except OSError:
        return []
    return items


def _rewrite_jsonl(path: Path, items: list[dict]) -> None:
    text = "".join(json.dumps(it, ensure_ascii=False) + "\n" for it in items)
    atomic_write(path, text)


class MemoryStore:
    def __init__(self, workspace_dir: Path | None = None):
        self.workspace_dir = workspace_dir or WORKSPACE_DIR
        self.episodes_path = self.workspace_dir / "episodes.jsonl"
        self.facts_path = self.workspace_dir / "facts.jsonl"
        self.workspace_dir.mkdir(parents=True, exist_ok=True)

    def load_episodes(self) -> list[dict]:
        return _load_jsonl(self.episodes_path)

    def load_facts(self, valid_only: bool = True) -> list[dict]:
        facts = _load_jsonl(self.facts_path)
        if valid_only:
            return [f for f in facts if f.get("invalid_at") is None]
        return facts

    def count(self) -> int:
        return len(self.load_facts(valid_only=True)) + len(self.load_episodes())

    def add_episode(
        self,
        summary: str,
        raw: str,
        importance: int = 5,
        emotion: str = "neutral",
        tags: list[str] | None = None,
        ts: str | None = None,
    ) -> dict:
        imp = max(1, min(10, int(importance))) if isinstance(importance, (int, float)) else 5
        valid_emotions = {"neutral", "happy", "stressed", "excited", "sad"}
        emo = emotion if emotion in valid_emotions else "neutral"
        ep = {
            "id": uuid.uuid4().hex[:12],
            "ts": ts or now_iso(),
            "summary": str(summary),
            "raw": str(raw),
            "importance": imp,
            "emotion": emo,
            "tags": tags or [],
        }
        append_jsonl(self.episodes_path, ep)
        return ep

    def add_fact(
        self,
        subject: str,
        predicate: str,
        obj: str,
        importance: int = 6,
        ts: str | None = None,
    ) -> dict:
        subj = str(subject).strip()
        pred = str(predicate).strip()
        val = str(obj).strip()
        now = ts or now_iso()
        imp = max(1, min(10, int(importance))) if isinstance(importance, (int, float)) else 6

        all_facts = _load_jsonl(self.facts_path)
        changed = False
        key = (subj.lower(), pred.lower())
        for f in all_facts:
            if f.get("invalid_at") is None:
                fkey = (str(f.get("subject", "")).strip().lower(), str(f.get("predicate", "")).strip().lower())
                if fkey == key:
                    f["invalid_at"] = now
                    changed = True

        if changed:
            _rewrite_jsonl(self.facts_path, all_facts)

        new_fact = {
            "id": uuid.uuid4().hex[:12],
            "ts": now,
            "subject": subj,
            "predicate": pred,
            "object": val,
            "importance": imp,
            "valid_at": now,
            "invalid_at": None,
        }
        append_jsonl(self.facts_path, new_fact)
        return new_fact

    def forget(self, query: str) -> int:
        q = query.strip().lower()
        if not q:
            return 0
        all_facts = _load_jsonl(self.facts_path)
        now = now_iso()
        count = 0
        for f in all_facts:
            if f.get("invalid_at") is not None:
                continue
            haystack = f"{f.get('subject', '')} {f.get('predicate', '')} {f.get('object', '')}".lower()
            if q in haystack:
                f["invalid_at"] = now
                count += 1
        if count > 0:
            _rewrite_jsonl(self.facts_path, all_facts)
        return count

    def recall(self, query: str, top_k: int = 6, token_budget: int = 1200) -> list[dict]:
        facts = self.load_facts(valid_only=True)
        episodes = self.load_episodes()

        candidates = []
        docs = []
        for f in facts:
            text = f"{f.get('subject', '')} {f.get('predicate', '')} {f.get('object', '')}".strip()
            candidates.append({
                "kind": "fact",
                "text": text,
                "ts": f.get("ts", ""),
                "importance": float(f.get("importance", 5)),
                "item": f,
            })
            docs.append(text)

        for e in episodes:
            text = str(e.get("summary", "")).strip()
            candidates.append({
                "kind": "episode",
                "text": text,
                "ts": e.get("ts", ""),
                "importance": float(e.get("importance", 5)),
                "item": e,
            })
            docs.append(text)

        if not candidates:
            return []

        bm25 = BM25(docs)
        raw_bm25 = bm25.scores(query)
        max_bm25 = max(raw_bm25) if raw_bm25 else 0.0
        now_dt = datetime.datetime.now(datetime.timezone.utc)

        scored = []
        for idx, cand in enumerate(candidates):
            bm25_norm = (raw_bm25[idx] / max_bm25) if max_bm25 > 0 else 0.0
            dt = _parse_ts(cand["ts"])
            age_hours = max(0.0, (now_dt - dt).total_seconds() / 3600.0)
            recency = math.exp(-age_hours / 72.0)
            imp = max(1.0, min(10.0, cand["importance"])) / 10.0
            score = 0.5 * bm25_norm + 0.3 * recency + 0.2 * imp
            scored.append((score, cand))

        scored.sort(key=lambda x: x[0], reverse=True)

        selected = []
        used_tokens = 0
        for score, cand in scored:
            if len(selected) >= top_k:
                break
            line = f"[{cand['kind']}] {cand['text']}"
            tok = max(1, len(line) // 4)
            if used_tokens + tok > token_budget and selected:
                break
            used_tokens += tok
            selected.append({
                "kind": cand["kind"],
                "text": cand["text"],
                "ts": cand["ts"],
                "score": round(score, 4),
            })
        return selected

    def format_recall_block(self, query: str, top_k: int = 6, token_budget: int = 1200) -> str:
        items = self.recall(query, top_k=top_k, token_budget=token_budget)
        if not items:
            return ""
        return "\n".join(f"- [{it['kind']}] {it['text']}" for it in items)

    def view_items(self, limit: int = 50) -> list[dict]:
        items = []
        for f in self.load_facts(valid_only=True):
            items.append({
                "kind": "fact",
                "text": f"{f.get('subject', '')} {f.get('predicate', '')} {f.get('object', '')}".strip(),
                "ts": f.get("ts", ""),
            })
        for e in self.load_episodes():
            items.append({
                "kind": "episode",
                "text": str(e.get("summary", "")),
                "ts": e.get("ts", ""),
            })
        items.sort(key=lambda x: x.get("ts", ""), reverse=True)
        return items[:limit]

    def extract_and_store(self, raw_extraction: str, user_text: str, feri_text: str) -> dict:
        raw_pair = f"USER: {user_text}\nFERI: {feri_text}"
        cleaned = raw_extraction.strip()
        if cleaned.startswith("```"):
            cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
            cleaned = re.sub(r"\s*```$", "", cleaned)

        try:
            obj = json.loads(cleaned)
            if not isinstance(obj, dict):
                raise ValueError("not a dict")
            summary = str(obj.get("episode_summary") or user_text[:120]).strip()
            importance = obj.get("importance", 5)
            emotion = str(obj.get("emotion", "neutral"))
            ep = self.add_episode(summary=summary, raw=raw_pair, importance=importance, emotion=emotion)

            facts_list = obj.get("facts", [])
            stored_facts = []
            if isinstance(facts_list, list):
                for f in facts_list[:3]:
                    if isinstance(f, dict) and f.get("subject") and f.get("predicate") and f.get("object"):
                        stored_facts.append(
                            self.add_fact(
                                subject=str(f["subject"]),
                                predicate=str(f["predicate"]),
                                obj=str(f["object"]),
                                importance=f.get("importance", 6),
                            )
                        )
            return {"episode": ep, "facts": stored_facts, "fallback": False}
        except Exception:
            summary = user_text[:120].strip() or "Brief exchange"
            ep = self.add_episode(summary=summary, raw=raw_pair, importance=5, emotion="neutral")
            return {"episode": ep, "facts": [], "fallback": True}
