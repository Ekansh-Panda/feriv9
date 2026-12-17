import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from feri_mind.audit import AuditLogger, hash_args
from feri_mind.policy import BudgetGovernor, PolicyGateway


def test_unknown_tool_denied_and_audited(tmp_path):
    gw = PolicyGateway()
    audit = AuditLogger(workspace_dir=tmp_path)

    decision, reason = gw.check("delete_files", {"path": "/tmp/x"}, "none")
    assert decision == "deny"
    assert "allowlist" in reason

    row = audit.record("e1", "delete_files", {"path": "/tmp/x"}, "none", decision, reason, False)
    assert row["decision"] == "deny"
    assert row["args_hash"] == hash_args({"path": "/tmp/x"})
    assert len(audit.load_all()) == 1


def test_floor_effect_denied():
    gw = PolicyGateway()
    decision, reason = gw.check("say", {"text": "hi"}, "delete")
    assert decision == "deny"
    assert "floor" in reason


def test_budget_governor_persists(tmp_path):
    gov1 = BudgetGovernor(cap=100, workspace_dir=tmp_path)
    assert not gov1.is_exceeded()
    gov1.add_tokens(120)
    assert gov1.is_exceeded()

    gov2 = BudgetGovernor(cap=100, workspace_dir=tmp_path)
    assert gov2.is_exceeded()
    assert gov2.tokens == 120
