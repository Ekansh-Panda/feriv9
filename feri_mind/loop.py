import json
import re
import time
from pathlib import Path
import requests

from .audit import AuditLogger
from .graph import GraphStore
from .memory import MemoryStore
from .policy import BudgetGovernor, PolicyGateway
from .prompts import EXTRACTION_PROMPT, build_system_prompt
from .protocol import STOP, emit
from .provider import resolve_provider
from .reflect import run_reflection
from .util import now_iso, setup_logging

TOOL_RE = re.compile(r"```json\s*(\{.*?\})\s*```", re.S)


def parse_tool(text: str):
    m = TOOL_RE.search(text)
    if not m:
        return None
    try:
        obj = json.loads(m.group(1))
    except json.JSONDecodeError:
        return None
    if not isinstance(obj, dict) or "tool" not in obj:
        return None
    return {
        "tool": str(obj["tool"]),
        "args": obj.get("args", {}) if isinstance(obj.get("args", {}), dict) else {},
        "effect": obj.get("effect", "none"),
    }


def _approx_tokens(text: str) -> int:
    return max(1, len(text) // 4)


class TurnLoop:
    def __init__(self, cfg: dict, workspace_dir: Path | None = None):
        self.cfg = cfg
        self.logger = setup_logging()
        self.provider = resolve_provider(cfg)
        self.memory = MemoryStore(workspace_dir=workspace_dir)
        self.graph = GraphStore(
            workspace_dir=workspace_dir,
            episodes=self.memory.load_episodes(),
            facts=self.memory.load_facts(valid_only=False),
        )
        self.audit = AuditLogger(workspace_dir=workspace_dir)
        self.policy = PolicyGateway()
        self.budget = BudgetGovernor(
            cap=int(cfg.get("daily_token_cap", 60000)),
            workspace_dir=workspace_dir,
        )
        self.history: list[dict] = []

    @property
    def tokens_today(self) -> int:
        return self.budget.tokens

    def emit_status(self) -> None:
        price = float(self.cfg.get("price_per_mtok", 0.3))
        cost_est = round((self.tokens_today / 1_000_000.0) * price, 6)
        emit({
            "type": "status",
            "model": self.cfg.get("model", "deepseek-chat"),
            "tokens_today": self.tokens_today,
            "cost_est": cost_est,
            "memories": self.memory.count(),
        })

    def _stream_llm_step(self, messages: list[dict], msg_id: str):
        """Stream one LLM call, suppressing token output if it starts with a tool block."""
        buf = ""
        decided = False
        suppress = False
        full_chunks: list[str] = []

        for piece in self.provider.stream_chat(messages, STOP):
            if STOP.is_set():
                break
            full_chunks.append(piece)
            if not decided:
                buf += piece
                stripped = buf.lstrip()
                if not stripped:
                    continue
                decided = True
                if stripped.startswith("```") or stripped.startswith("{"):
                    suppress = True
                else:
                    emit({"type": "state", "state": "speaking"})
                    emit({"type": "token", "id": msg_id, "text": buf})
            else:
                if not suppress:
                    emit({"type": "token", "id": msg_id, "text": piece})

        full_text = "".join(full_chunks)
        return full_text, suppress

    def _emit_say(self, text: str, msg_id: str) -> str:
        emit({"type": "state", "state": "speaking"})
        words = text.split(" ")
        emitted: list[str] = []
        for idx, w in enumerate(words):
            if STOP.is_set():
                break
            chunk = w if idx == len(words) - 1 else w + " "
            emitted.append(chunk)
            emit({"type": "token", "id": msg_id, "text": chunk})
            time.sleep(0.02)
        return "".join(emitted)

    def _execute_tool(self, tool_obj: dict) -> dict:
        name = tool_obj["tool"]
        args = tool_obj.get("args", {})
        if name == "time.now":
            return {"ok": True, "time": now_iso()}
        if name == "memory.recall":
            query = str(args.get("query", ""))
            top_k = int(self.cfg.get("recall_top_k", 6))
            budget = int(self.cfg.get("recall_token_budget", 1200))
            items = self.memory.recall(query, top_k=top_k, token_budget=budget, graph=self.graph)
            return {"ok": True, "items": items}
        if name == "memory.remember":
            subj = str(args.get("subject", "")).strip()
            pred = str(args.get("predicate", "")).strip()
            obj = str(args.get("object", "")).strip()
            imp = args.get("importance", 6)
            if not (subj and pred and obj):
                return {"ok": False, "error": "subject, predicate, and object are required"}
            fact = self.memory.add_fact(subj, pred, obj, importance=imp)
            return {"ok": True, "fact_id": fact["id"]}
        return {"ok": False, "error": f"tool '{name}' is not available"}

    def _run_extraction(self, user_text: str, feri_text: str) -> int:
        if STOP.is_set() or not feri_text.strip():
            return 0
        prompt = EXTRACTION_PROMPT.format(user_text=user_text, feri_text=feri_text)
        raw = ""
        tokens = 0
        try:
            raw = self.provider.chat_once(
                [{"role": "user", "content": prompt}],
                max_tokens=300,
                temperature=0.0,
            )
            tokens = _approx_tokens(prompt) + _approx_tokens(raw)
        except Exception as e:
            self.logger.warning("Extraction LLM call failed: %s", type(e).__name__)
        if STOP.is_set():
            return tokens
        res = self.memory.extract_and_store(raw, user_text, feri_text)
        if not res.get("fallback") and (res.get("facts") or res.get("triples") or res.get("aliases")):
            self.graph.add_episode_graph(
                res["episode"]["id"],
                facts=res.get("facts"),
                triples=res.get("triples"),
                aliases=res.get("aliases"),
            )
        return tokens

    def handle_turn(self, ev: dict) -> None:
        msg_id = str(ev.get("id", ""))
        user_text = str(ev.get("text", ""))

        if self.budget.is_exceeded():
            msg = "Budget's done for today—go study, we'll pick up tomorrow."
            emit({"type": "state", "state": "speaking"})
            emit({"type": "token", "id": msg_id, "text": msg})
            emit({"type": "message_done", "id": msg_id, "text": msg})
            emit({"type": "state", "state": "idle"})
            self.emit_status()
            return

        emit({"type": "state", "state": "thinking"})

        recalled_block = self.memory.format_recall_block(
            user_text,
            top_k=int(self.cfg.get("recall_top_k", 6)),
            token_budget=int(self.cfg.get("recall_token_budget", 1200)),
            graph=self.graph,
        )
        system_prompt = build_system_prompt(recalled_block=recalled_block)
        self.history.append({"role": "user", "content": user_text})
        turn_messages = [{"role": "system", "content": system_prompt}] + self.history[-20:]
        turn_tokens = _approx_tokens(user_text)

        final_text = ""
        max_steps = min(int(self.cfg.get("max_steps", 8)), self.policy.max_steps)

        try:
            for _ in range(max_steps):
                if STOP.is_set():
                    break
                raw_reply, suppressed = self._stream_llm_step(turn_messages, msg_id)
                turn_tokens += _approx_tokens(raw_reply)

                if STOP.is_set():
                    if not suppressed:
                        final_text = raw_reply
                    break

                tool_obj = parse_tool(raw_reply)
                if not tool_obj:
                    if suppressed and raw_reply.strip():
                        emit({"type": "state", "state": "speaking"})
                        emit({"type": "token", "id": msg_id, "text": raw_reply})
                    final_text = raw_reply
                    break

                decision, reason = self.policy.check(
                    tool_obj["tool"], tool_obj["args"], tool_obj["effect"]
                )
                if decision == "deny":
                    self.audit.record(
                        msg_id,
                        tool_obj["tool"],
                        tool_obj["args"],
                        tool_obj["effect"],
                        "deny",
                        reason,
                        False,
                    )
                    turn_messages.append({"role": "assistant", "content": raw_reply})
                    turn_messages.append({
                        "role": "user",
                        "content": "TOOL_RESULT: " + json.dumps(
                            {"ok": False, "denied": True, "reason": reason},
                            ensure_ascii=False,
                        ),
                    })
                    continue

                if tool_obj["tool"] == "say":
                    self.audit.record(
                        msg_id, "say", tool_obj["args"], tool_obj["effect"], "allow", reason, True
                    )
                    say_text = str(tool_obj["args"].get("text", ""))
                    final_text = self._emit_say(say_text, msg_id)
                    break

                result = self._execute_tool(tool_obj)
                self.audit.record(
                    msg_id,
                    tool_obj["tool"],
                    tool_obj["args"],
                    tool_obj["effect"],
                    "allow",
                    reason,
                    bool(result.get("ok")),
                )
                turn_messages.append({"role": "assistant", "content": raw_reply})
                turn_messages.append({
                    "role": "user",
                    "content": "TOOL_RESULT: " + json.dumps(result, ensure_ascii=False),
                })

            if not final_text and not STOP.is_set():
                final_text = "Hit my step limit on that one. Say it simpler?"
        except requests.RequestException as e:
            self.logger.error("Provider request error: %s", type(e).__name__)
            emit({"type": "error", "id": msg_id, "message": "Network error reaching model"})
            final_text = "my brain hiccupped — say that again?"
        except Exception as e:
            self.logger.error("Turn error: %s", type(e).__name__)
            emit({"type": "error", "id": msg_id, "message": "Internal error"})
            if not final_text:
                final_text = "my brain hiccupped — say that again?"

        if final_text:
            self.history.append({"role": "assistant", "content": final_text})

        turn_tokens += self._run_extraction(user_text, final_text)
        self.budget.add_tokens(turn_tokens)

        emit({"type": "message_done", "id": msg_id, "text": final_text})
        emit({"type": "state", "state": "idle"})
        self.emit_status()

    def handle_command(self, ev: dict) -> None:
        name = str(ev.get("name", "")).strip().lower()
        if name == "stop":
            STOP.set()
        elif name == "memory":
            emit({"type": "memory_view", "items": self.memory.view_items()})
        elif name == "audit":
            emit({"type": "audit_view", "items": self.audit.view_items()})
        elif name == "forget":
            args = ev.get("args", {})
            query = str(args.get("query", "")) if isinstance(args, dict) else ""
            self.memory.forget(query)
            emit({"type": "memory_view", "items": self.memory.view_items()})
            self.emit_status()
        elif name == "reflect":
            msg_id = str(ev.get("id", "reflect"))
            emit({"type": "state", "state": "thinking"})
            res = run_reflection(
                self.cfg,
                self.memory,
                self.graph,
                self.provider,
                self.audit,
                self.budget,
                force=True,
            )
            text = res.get("message", "Done reflecting.")
            if res.get("insight_texts"):
                text = "Insights:\n" + "\n".join(f"- {t}" for t in res["insight_texts"]) + f"\n({text})"
            final_text = self._emit_say(text, msg_id)
            emit({"type": "message_done", "id": msg_id, "text": final_text})
            emit({"type": "state", "state": "idle"})
            self.emit_status()
