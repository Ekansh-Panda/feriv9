import datetime
import json
from pathlib import Path

from .util import WORKSPACE_DIR, atomic_write

POLICY_PATH = Path(__file__).resolve().parent / "policy.json"


class PolicyGateway:
    def __init__(self, policy_path: Path | None = None):
        path = policy_path or POLICY_PATH
        defaults = {
            "floors": [
                "pay", "credentials", "delete", "send_as_user",
                "install", "self_modify", "shell", "browser", "desktop",
            ],
            "allow": ["memory.recall", "memory.remember", "memory.reflect", "say", "time.now"],
            "default": "deny",
            "max_steps": 8,
        }
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                defaults.update(loaded)
        except Exception:
            pass
        self.floors = set(defaults.get("floors", []))
        self.allow = set(defaults.get("allow", []))
        self.default = defaults.get("default", "deny")
        self.max_steps = int(defaults.get("max_steps", 8))

    def check(self, tool_name: str, args: dict | None = None, effect: str = "none") -> tuple[str, str]:
        eff = str(effect or "none").strip().lower()
        if eff in self.floors:
            return "deny", f"blocked by safety floor: {eff}"
        if tool_name not in self.allow:
            return "deny", f"tool '{tool_name}' is not in allowlist"
        return "allow", "allowed"


class BudgetGovernor:
    def __init__(self, cap: int, workspace_dir: Path | None = None):
        self.cap = int(cap)
        self.workspace_dir = workspace_dir or WORKSPACE_DIR
        self.usage_path = self.workspace_dir / "usage.json"
        self.workspace_dir.mkdir(parents=True, exist_ok=True)
        self.date, self.tokens = self._load()

    def _today(self) -> str:
        return datetime.date.today().isoformat()

    def _load(self) -> tuple[str, int]:
        today = self._today()
        if not self.usage_path.exists():
            return today, 0
        try:
            obj = json.loads(self.usage_path.read_text(encoding="utf-8"))
            if isinstance(obj, dict) and obj.get("date") == today:
                return today, int(obj.get("tokens", 0))
        except Exception:
            pass
        return today, 0

    def _sync_date(self) -> None:
        today = self._today()
        if self.date != today:
            self.date = today
            self.tokens = 0

    def is_exceeded(self) -> bool:
        self._sync_date()
        return self.tokens >= self.cap

    def add_tokens(self, n: int) -> None:
        self._sync_date()
        self.tokens += max(0, int(n))
        atomic_write(self.usage_path, json.dumps({"date": self.date, "tokens": self.tokens}))
