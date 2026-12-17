import datetime
import json
import math
import re
import uuid
from pathlib import Path

from .memory import _parse_ts
from .prompts import REFLECTION_INSIGHT_PROMPT, REFLECTION_QUESTIONS_PROMPT
from .util import append_jsonl, atomic_write, now_iso


def _approx_tokens(text: str) -> int:
    return max(1, len(text) // 4)


def _strip_fences(raw: str) -> str:
    cleaned = raw.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    return cleaned


def _update_core_block(workspace_dir: Path, insights: list[str]) -> None:
    if not insights:
        return
    core_path = workspace_dir / "core_block.md"
    existing = ""
    if core_path.exists():
        existing = core_path.read_text(encoding="utf-8")

    marker = "## Learned patterns"
    if marker in existing:
        base = existing.split(marker)[0].rstrip()
    else:
        base = existing.rstrip()

    bullets = []
    for ins in insights[:5]:
        line = " ".join(str(ins).split()).strip()
        if len(line) > 120:
            line = line[:117].rstrip() + "..."
        if line:
            bullets.append(f"- {line}")

    if not bullets:
        return

    section = marker + "\n" + "\n".join(bullets)
    new_text = (base + "\n\n" + section + "\n") if base else (section + "\n")
    atomic_write(core_path, new_text)


def _add_related_edges(graph) -> int:
    nodes = graph.data.get("nodes", {})
    ep_entities: dict[str, set[str]] = {}
    for eid, node in nodes.items():
        if node.get("kind") != "entity":
            continue
        for ep_id in node.get("episode_ids", []):
            ep_entities.setdefault(ep_id, set()).add(eid)

    ep_ids = list(ep_entities.keys())
    added = 0
    for i in range(len(ep_ids)):
        for j in range(i + 1, len(ep_ids)):
            e1, e2 = ep_ids[i], ep_ids[j]
            if len(ep_entities[e1] & ep_entities[e2]) >= 2:
                graph.add_related_edge(e1, e2, weight=0.5, save=False)
                added += 1
    return added


def run_reflection(
    cfg: dict,
    memory,
    graph,
    provider,
    audit,
    budget,
    force: bool = False,
) -> dict:
    if budget.is_exceeded():
        return {
            "ok": False,
            "budget_exceeded": True,
            "message": "Budget's done for today—go study, we'll reflect tomorrow.",
        }

    ws = memory.workspace_dir
    state_path = ws / "reflect_state.json"
    last_ts = ""
    if state_path.exists():
        try:
            st = json.loads(state_path.read_text(encoding="utf-8"))
            if isinstance(st, dict):
                last_ts = str(st.get("last_ts", ""))
        except Exception:
            pass

    episodes = memory.load_episodes()
    new_eps = [e for e in episodes if not last_ts or e.get("ts", "") > last_ts]
    importance_sum = sum(int(e.get("importance", 5)) for e in new_eps)
    threshold = int(cfg.get("reflect_threshold", 50))

    if importance_sum < threshold and not force:
        return {
            "ok": True,
            "skipped": True,
            "message": "nothing to consolidate",
            "insights": 0,
            "archived": 0,
            "graph_nodes": len(graph.data["nodes"]),
        }

    recent_summaries = "\n".join(
        f"- [id:{e.get('id', '')}] {e.get('summary', '')}"
        for e in episodes[-20:]
    ) or "- (no episodes yet)"

    q_prompt = REFLECTION_QUESTIONS_PROMPT.format(memories=recent_summaries)
    questions: list[str] = []
    try:
        q_raw = provider.chat_once(
            [{"role": "user", "content": q_prompt}],
            max_tokens=300,
            temperature=0.0,
        )
        budget.add_tokens(_approx_tokens(q_prompt) + _approx_tokens(q_raw))
        q_obj = json.loads(_strip_fences(q_raw))
        if isinstance(q_obj, dict) and isinstance(q_obj.get("questions"), list):
            questions = [str(q).strip() for q in q_obj["questions"] if str(q).strip()][:3]
    except Exception:
        questions = []

    reflections_path = ws / "reflections.jsonl"
    insights: list[str] = []

    for q in questions[:3]:
        if budget.is_exceeded():
            break
        recalled = memory.recall(q, top_k=6, token_budget=1200, graph=graph, strengthen=False)
        valid_ids = {str(it.get("id", "")) for it in recalled if it.get("id")}
        context = "\n".join(
            f"- [id:{it.get('id', '')}] [{it.get('kind', '')}] {it.get('text', '')}"
            for it in recalled
        ) or "- (no matching memories)"

        i_prompt = REFLECTION_INSIGHT_PROMPT.format(question=q, context=context)
        try:
            i_raw = provider.chat_once(
                [{"role": "user", "content": i_prompt}],
                max_tokens=300,
                temperature=0.0,
            )
            budget.add_tokens(_approx_tokens(i_prompt) + _approx_tokens(i_raw))
            i_obj = json.loads(_strip_fences(i_raw))
            if not isinstance(i_obj, dict):
                continue
            insight_text = str(i_obj.get("insight", "")).strip()
            if not insight_text:
                continue
            raw_sids = i_obj.get("source_ids", [])
            source_ids = [str(s) for s in raw_sids if str(s) in valid_ids] if isinstance(raw_sids, list) else []
            ref_id = uuid.uuid4().hex[:12]
            rec = {
                "id": ref_id,
                "ts": now_iso(),
                "insight": insight_text,
                "source_ids": source_ids,
                "importance": 8,
            }
            append_jsonl(reflections_path, rec)
            graph.add_reflection_node(ref_id, source_ids, save=False)
            insights.append(insight_text)
        except Exception:
            continue

    _add_related_edges(graph)
    _update_core_block(ws, insights)

    # Forgetting pass (Ebbinghaus curve)
    now_dt = datetime.datetime.now(datetime.timezone.utc)
    to_archive: set[str] = set()
    for ep in episodes:
        if ep.get("kind") == "reflection":
            continue
        imp = int(ep.get("importance", 5))
        if imp >= 8:
            continue
        strength = max(0.1, float(ep.get("strength", 7.0)))
        dt = _parse_ts(str(ep.get("ts", "")))
        age_days = max(0.0, (now_dt - dt).total_seconds() / 86400.0)
        retention = math.exp(-age_days / strength)
        if retention < 0.05 and ep.get("id"):
            to_archive.add(ep["id"])

    archived_count = memory.archive_episodes(to_archive)
    for ep_id in to_archive:
        graph.remove_episode(ep_id, save=False)

    graph.save()
    audit.record("reflect", "memory.reflect", {"force": force}, "none", "allow", "reflection consolidation", True)
    atomic_write(state_path, json.dumps({"last_ts": now_iso(), "importance_sum": 0}))

    summary_msg = f"Consolidated {len(insights)} insight(s), archived {archived_count} old episode(s), graph has {len(graph.data['nodes'])} nodes."
    return {
        "ok": True,
        "skipped": False,
        "insights": len(insights),
        "archived": archived_count,
        "graph_nodes": len(graph.data["nodes"]),
        "insight_texts": insights,
        "message": summary_msg,
    }
