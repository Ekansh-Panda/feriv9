import hashlib
import json
from pathlib import Path

from .util import WORKSPACE_DIR, append_jsonl, now_iso


def hash_args(args: dict) -> str:
    canonical = json.dumps(args, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class AuditLogger:
    def __init__(self, workspace_dir: Path | None = None):
        self.workspace_dir = workspace_dir or WORKSPACE_DIR
        self.audit_path = self.workspace_dir / "audit.jsonl"
        self.workspace_dir.mkdir(parents=True, exist_ok=True)

    def record(
        self,
        event_id: str,
        tool: str,
        args: dict,
        effect: str,
        decision: str,
        reason: str,
        result_ok: bool,
    ) -> dict:
        row = {
            "ts": now_iso(),
            "event_id": str(event_id),
            "tool": str(tool),
            "args_hash": hash_args(args if isinstance(args, dict) else {}),
            "effect": str(effect),
            "decision": decision,
            "reason": str(reason),
            "result_ok": bool(result_ok),
        }
        append_jsonl(self.audit_path, row)
        return row

    def load_all(self) -> list[dict]:
        if not self.audit_path.exists():
            return []
        rows = []
        try:
            with open(self.audit_path, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        obj = json.loads(line)
                        if isinstance(obj, dict):
                            rows.append(obj)
                    except json.JSONDecodeError:
                        continue
        except OSError:
            return []
        return rows

    def view_items(self, limit: int = 50) -> list[dict]:
        rows = self.load_all()
        rows.reverse()
        return [
            {
                "ts": r.get("ts", ""),
                "tool": r.get("tool", ""),
                "decision": r.get("decision", ""),
                "reason": r.get("reason", ""),
            }
            for r in rows[:limit]
        ]
