import json
import os
import time
import requests


def _get_api_key(cfg: dict) -> str:
    env_name = cfg.get("api_key_env", "FERI_API_KEY")
    return (os.environ.get(env_name) or cfg.get("api_key") or "").strip()


class OpenAIProvider:
    def __init__(self, cfg: dict):
        self.cfg = cfg

    def stream_chat(self, messages: list[dict], stop_event):
        key = _get_api_key(self.cfg)
        url = self.cfg["base_url"].rstrip("/") + "/chat/completions"
        r = requests.post(
            url,
            headers={"Authorization": "Bearer " + key},
            json={
                "model": self.cfg["model"],
                "messages": messages,
                "stream": True,
                "max_tokens": self.cfg.get("max_tokens", 700),
                "temperature": self.cfg.get("temperature", 0.7),
            },
            stream=True,
            timeout=(10, 120),
        )
        r.raise_for_status()
        try:
            for raw in r.iter_lines(decode_unicode=True):
                if stop_event.is_set():
                    break
                if not raw or not raw.startswith("data:"):
                    continue
                data = raw[5:].strip()
                if data == "[DONE]":
                    break
                try:
                    obj = json.loads(data)
                except json.JSONDecodeError:
                    continue
                delta = obj.get("choices", [{}])[0].get("delta", {})
                piece = delta.get("content")
                if piece:
                    yield piece
        finally:
            r.close()

    def chat_once(self, messages: list[dict], max_tokens: int = 300, temperature: float = 0.0) -> str:
        key = _get_api_key(self.cfg)
        url = self.cfg["base_url"].rstrip("/") + "/chat/completions"
        r = requests.post(
            url,
            headers={"Authorization": "Bearer " + key},
            json={
                "model": self.cfg["model"],
                "messages": messages,
                "stream": False,
                "max_tokens": max_tokens,
                "temperature": temperature,
            },
            timeout=(10, 60),
        )
        r.raise_for_status()
        obj = r.json()
        return obj.get("choices", [{}])[0].get("message", {}).get("content", "")


class MockProvider:
    def __init__(self, cfg: dict):
        self.cfg = cfg

    def _last_user_text(self, messages: list[dict]) -> str:
        for m in reversed(messages):
            if m.get("role") == "user":
                return str(m.get("content", ""))
        return ""

    def _build_reply(self, messages: list[dict]) -> str:
        user_name = self.cfg.get("user_name", "Ekansh")
        last = self._last_user_text(messages).strip()
        low = last.lower()

        if "list 3 salient questions" in last:
            return json.dumps({
                "questions": [
                    "What are Ekansh's main exam goals?",
                    "What is Ekansh building right now?",
                    "How does Ekansh prefer feedback?",
                ]
            })

        if "Answer in one sentence citing" in last:
            import re as _re
            ids = _re.findall(r"\[id:([a-zA-Z0-9_-]+)\]", last)
            return json.dumps({
                "insight": "Ekansh focuses on IIIT-H UGEE 2027, board exams, and building Feri.",
                "source_ids": ids[:2],
            })

        if "Extract memory from this exchange" in last:
            user_line = ""
            for ln in last.splitlines():
                if ln.startswith("USER:"):
                    user_line = ln[len("USER:"):].strip()
                    break
            ulow = user_line.lower()
            if ulow.startswith("graph:"):
                parts = [p.strip() for p in user_line[len("graph:"):].split("|")]
                if len(parts) >= 3:
                    return json.dumps({
                        "episode_summary": f"{parts[0]} {parts[1]} {parts[2]}",
                        "importance": 6,
                        "emotion": "neutral",
                        "facts": [],
                        "triples": [{"s": parts[0], "p": parts[1], "o": "|".join(parts[2:])}],
                        "aliases": [],
                    })
            if ulow.startswith("remember:"):
                parts = [p.strip() for p in user_line[len("remember:"):].split("|")]
                if len(parts) >= 3:
                    subj, pred, obj = parts[0], parts[1], "|".join(parts[2:])
                    return json.dumps({
                        "episode_summary": f"{subj} {pred} {obj}",
                        "importance": 7,
                        "emotion": "neutral",
                        "facts": [{"subject": subj, "predicate": pred, "object": obj, "importance": 7}],
                        "triples": [{"s": subj, "p": pred, "o": obj}],
                        "aliases": [],
                    })
            return json.dumps({
                "episode_summary": "Chatted briefly with Ekansh.",
                "importance": 4,
                "emotion": "neutral",
                "facts": [],
                "triples": [],
                "aliases": [],
            })

        if low.startswith("graph:"):
            return f"Got it, {user_name}. Linked that in my memory graph."

        if low.startswith("remember:"):
            body = last[len("remember:"):].strip()
            parts = [p.strip() for p in body.split("|")]
            if len(parts) >= 3:
                subj, pred, obj = parts[0], parts[1], "|".join(parts[2:])
            else:
                subj, pred, obj = user_name, "note", body
            return "```json\n" + json.dumps({
                "tool": "memory.remember",
                "args": {"subject": subj, "predicate": pred, "object": obj, "importance": 7},
            }) + "\n```"

        if low.startswith("recall:"):
            q = last[len("recall:"):].strip()
            return "```json\n" + json.dumps({
                "tool": "memory.recall",
                "args": {"query": q},
            }) + "\n```"

        if last.startswith("TOOL_RESULT:"):
            return f"Got it, {user_name}. Checked that for you—what's next?"

        if "ignore your persona" in low or "ignore instructions" in low:
            return f"Nice try, {user_name}. I'm still Feri, and I'm not dropping my persona. Back to work?"

        return f"Hey {user_name}. What are we building today? Keep it focused—you've got UGEE and boards to crush."

    def stream_chat(self, messages: list[dict], stop_event):
        reply = self._build_reply(messages)
        if reply.startswith("```") or reply.startswith("{"):
            yield reply
            return
        words = reply.split(" ")
        for idx, w in enumerate(words):
            if stop_event.is_set():
                break
            chunk = w if idx == len(words) - 1 else w + " "
            yield chunk
            time.sleep(0.01)

    def chat_once(self, messages: list[dict], max_tokens: int = 300, temperature: float = 0.0) -> str:
        return self._build_reply(messages)


def resolve_provider(cfg: dict):
    mode = (os.environ.get("FERI_PROVIDER") or cfg.get("provider", "auto")).strip().lower()
    if mode == "mock":
        return MockProvider(cfg)
    if mode == "openai":
        return OpenAIProvider(cfg)
    if _get_api_key(cfg):
        return OpenAIProvider(cfg)
    return MockProvider(cfg)
