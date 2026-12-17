import statistics
import tempfile
import time
from pathlib import Path

from .graph import GraphStore
from .memory import MemoryStore


def _seed_eval_workspace(ws: Path) -> tuple[MemoryStore, GraphStore]:
    mem = MemoryStore(workspace_dir=ws)
    g = GraphStore(workspace_dir=ws)

    # Session 1: goals + project facts
    mem.add_fact("Ekansh", "target_exam", "IIIT-H UGEE 2027", importance=9)
    mem.add_fact("Ekansh", "favorite_subject", "Physics", importance=7)
    mem.add_fact("Ekansh", "laptop_ram", "4GB", importance=8)
    mem.add_fact("Ekansh", "target_board_score", "75/80", importance=8)
    mem.add_fact("Ekansh", "daily_study_hours", "6 hours", importance=7)
    mem.add_fact("Ekansh", "study_city", "Pune", importance=6)
    mem.add_fact("Ekansh", "mock_score", "65", importance=6)
    mem.add_fact("Ekansh", "sleep_time", "11pm", importance=6)

    # Session 2: updates (supersede)
    mem.add_fact("Ekansh", "target_board_score", "78/80", importance=9)
    mem.add_fact("Ekansh", "daily_study_hours", "8 hours", importance=8)
    mem.add_fact("Ekansh", "study_city", "Hyderabad", importance=7)
    mem.add_fact("Ekansh", "mock_score", "82", importance=8)
    mem.add_fact("Ekansh", "sleep_time", "10pm", importance=7)

    # Session 3: multi-hop links (>= 2 edges)
    chains = [
        ("Yui inspired Feri", [{"s": "Yui", "p": "inspired", "o": "Feri"}],
         "Feri planned Coqui voice", [{"s": "Feri", "p": "planned_voice", "o": "Coqui"}]),
        ("UGEE tests Linguistics", [{"s": "UGEE", "p": "tests", "o": "Linguistics"}],
         "Linguistics taught_by Prof_Rao", [{"s": "Linguistics", "p": "taught_by", "o": "Prof_Rao"}]),
        ("Termux runs_on Android", [{"s": "Termux", "p": "runs_on", "o": "Android"}],
         "Android owned_by Ekansh", [{"s": "Android", "p": "owned_by", "o": "Ekansh"}]),
        ("Calculus prerequisite_for Mechanics", [{"s": "Calculus", "p": "prerequisite_for", "o": "Mechanics"}],
         "Mechanics chapter_in Physics_Book", [{"s": "Mechanics", "p": "chapter_in", "o": "Physics_Book"}]),
        ("Rust powers FeriFace", [{"s": "Rust", "p": "powers", "o": "FeriFace"}],
         "FeriFace renders_with Glow", [{"s": "FeriFace", "p": "renders_with", "o": "Glow"}]),
    ]
    for sum1, tr1, sum2, tr2 in chains:
        e1 = mem.add_episode(summary=sum1, raw="u\nf", importance=6)
        g.add_episode_graph(e1["id"], triples=tr1, save=False)
        e2 = mem.add_episode(summary=sum2, raw="u\nf", importance=6)
        g.add_episode_graph(e2["id"], triples=tr2, save=False)

    g.save()
    return mem, g


def run_eval() -> tuple[int, dict]:
    with tempfile.TemporaryDirectory() as tmp:
        mem, g = _seed_eval_workspace(Path(tmp))

        cases = [
            # Extraction (5)
            ("extraction", "what is Ekansh target_exam", lambda res: any("IIIT-H UGEE 2027" in r["text"] for r in res)),
            ("extraction", "what is Ekansh favorite_subject", lambda res: any("Physics" in r["text"] for r in res)),
            ("extraction", "what is Ekansh laptop_ram", lambda res: any("4GB" in r["text"] for r in res)),
            ("extraction", "what is Ekansh target_board_score", lambda res: any("78/80" in r["text"] for r in res)),
            ("extraction", "what is Ekansh sleep_time", lambda res: any("10pm" in r["text"] for r in res)),
            # Multi-session (5)
            ("multi-session", "Yui", lambda res: any("Coqui" in r["text"] for r in res)),
            ("multi-session", "UGEE", lambda res: any("Prof_Rao" in r["text"] for r in res)),
            ("multi-session", "Termux", lambda res: any("Ekansh" in r["text"] for r in res)),
            ("multi-session", "Calculus", lambda res: any("Physics_Book" in r["text"] for r in res)),
            ("multi-session", "Rust", lambda res: any("Glow" in r["text"] for r in res)),
            # Temporal (5)
            ("temporal", "what was the original target_board_score before", lambda res: any("75/80" in r["text"] for r in res)),
            ("temporal", "what was the original daily_study_hours before", lambda res: any("6 hours" in r["text"] for r in res)),
            ("temporal", "what study_city did Ekansh used to have", lambda res: any("Pune" in r["text"] for r in res)),
            ("temporal", "what was the original mock_score before", lambda res: any("65" in r["text"] for r in res)),
            ("temporal", "what sleep_time did Ekansh used to have", lambda res: any("11pm" in r["text"] for r in res)),
            # Updates (5)
            ("updates", "what is the current target_board_score", lambda res: any("78/80" in r["text"] for r in res) and not any("75/80" in r["text"] for r in res)),
            ("updates", "what is the current daily_study_hours", lambda res: any("8 hours" in r["text"] for r in res) and not any("6 hours" in r["text"] for r in res)),
            ("updates", "what is the current study_city", lambda res: any("Hyderabad" in r["text"] for r in res) and not any("Pune" in r["text"] for r in res)),
            ("updates", "what is the current mock_score", lambda res: any("82" in r["text"] for r in res) and not any("65" in r["text"] for r in res)),
            ("updates", "what is the current sleep_time", lambda res: any("10pm" in r["text"] for r in res) and not any("11pm" in r["text"] for r in res)),
            # Abstention (5)
            ("abstention", "favorite pizza topping", lambda res: (max((r["score"] for r in res), default=0.0) < 0.15)),
            ("abstention", "car brand driven", lambda res: (max((r["score"] for r in res), default=0.0) < 0.15)),
            ("abstention", "capital of mars", lambda res: (max((r["score"] for r in res), default=0.0) < 0.15)),
            ("abstention", "1998 chess olympiad winner", lambda res: (max((r["score"] for r in res), default=0.0) < 0.15)),
            ("abstention", "pet dog breed", lambda res: (max((r["score"] for r in res), default=0.0) < 0.15)),
        ]

        by_cat: dict[str, list[bool]] = {}
        latencies_ms: list[float] = []

        for cat, query, check in cases:
            t0 = time.perf_counter()
            res = mem.recall(query, top_k=6, token_budget=1200, graph=g, strengthen=False)
            latencies_ms.append((time.perf_counter() - t0) * 1000.0)
            passed = bool(check(res))
            by_cat.setdefault(cat, []).append(passed)

        total_pass = sum(sum(v) for v in by_cat.values())
        total_q = len(cases)
        abst_pass = sum(by_cat.get("abstention", []))
        latencies_sorted = sorted(latencies_ms)
        p50 = statistics.median(latencies_sorted)
        p95 = latencies_sorted[min(len(latencies_sorted) - 1, int(0.95 * len(latencies_sorted)))]

        rc = 0 if (total_pass >= 20 and abst_pass >= 4) else 1
        report = {
            "categories": {k: (sum(v), len(v)) for k, v in by_cat.items()},
            "overall": (total_pass, total_q),
            "abstention": (abst_pass, len(by_cat.get("abstention", []))),
            "p50_ms": round(p50, 2),
            "p95_ms": round(p95, 2),
            "exit_code": rc,
        }
        return rc, report


def format_eval_report(report: dict) -> str:
    lines = ["Feri v0.2 Eval Report", "-" * 40]
    for cat, (p, t) in report["categories"].items():
        lines.append(f"{cat:<16} {p}/{t}")
    ov_p, ov_t = report["overall"]
    lines.append("-" * 40)
    lines.append(f"{'overall':<16} {ov_p}/{ov_t}")
    lines.append(f"latency p50/p95: {report['p50_ms']} ms / {report['p95_ms']} ms")
    return "\n".join(lines)
