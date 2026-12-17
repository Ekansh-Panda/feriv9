from pathlib import Path

from .util import CHARTER_DIR, WORKSPACE_DIR

TOOL_INSTRUCTIONS = """
TOOLS:
You may use a tool when needed. Available tools:
- memory.recall: {"query": "..."} -> searches past facts and episodes.
- memory.remember: {"subject": "...", "predicate": "...", "object": "...", "importance": 1-10} -> stores a durable fact.
- time.now: {} -> returns current UTC ISO timestamp.
- say: {"text": "..."} -> delivers your final reply to the user.

To use a tool, reply with ONLY a fenced JSON block:
```json
{"tool":"memory.recall","args":{"query":"..."}}
```
A tool call must be the ENTIRE message: one ```json block, nothing before or after it.
If you do not need a tool, just reply directly in plain text as Feri.
""".strip()

EXTRACTION_PROMPT = """Extract memory from this exchange. Return ONLY JSON, no prose:
{{"episode_summary":"one sentence","importance":1-10,"emotion":"neutral|happy|stressed|excited|sad",
 "facts":[{{"subject":"...","predicate":"...","object":"...","importance":1-10}}]}}
Rules: facts are durable truths about the user or Feri, not chit-chat. Max 3 facts. If nothing durable, facts=[].
USER: {user_text}
FERI: {feri_text}"""


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def build_system_prompt(recalled_block: str = "") -> str:
    charter = _read_text(CHARTER_DIR / "feri.md")
    core = _read_text(WORKSPACE_DIR / "core_block.md")
    parts = [charter]
    if core:
        parts.append("CORE MEMORY:\n" + core)
    if recalled_block:
        parts.append("RECALLED MEMORY:\n" + recalled_block)
    parts.append(TOOL_INSTRUCTIONS)
    return "\n\n".join(p for p in parts if p)
