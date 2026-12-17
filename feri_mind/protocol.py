import json
import sys
import threading

_lock = threading.Lock()
STOP = threading.Event()
_MODE = "stdio"


def set_mode(mode: str) -> None:
    global _MODE
    _MODE = mode


def get_mode() -> str:
    return _MODE


def emit(obj: dict) -> None:
    with _lock:
        if _MODE == "cli":
            t = obj.get("type")
            if t == "token":
                sys.stdout.write(obj.get("text", ""))
                sys.stdout.flush()
            elif t == "message_done":
                sys.stdout.write("\n")
                sys.stdout.flush()
            elif t == "error":
                sys.stderr.write(f"[error] {obj.get('message', '')}\n")
                sys.stderr.flush()
            return

        sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
        sys.stdout.flush()


def main_stdio(handle_turn, handle_command, on_startup=None, on_shutdown=None) -> None:
    if on_startup:
        on_startup()
    worker = None
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            emit({"type": "error", "message": "bad json"})
            continue
        if not isinstance(ev, dict):
            emit({"type": "error", "message": "bad json"})
            continue

        t = ev.get("type")
        if t == "user_message":
            if worker and worker.is_alive():
                emit({"type": "error", "id": ev.get("id"), "message": "busy, /stop first"})
                continue
            STOP.clear()
            worker = threading.Thread(target=handle_turn, args=(ev,), daemon=True)
            worker.start()
        elif t == "command":
            if str(ev.get("name", "")).strip().lower() == "reflect":
                if worker and worker.is_alive():
                    emit({"type": "error", "id": ev.get("id"), "message": "busy, /stop first"})
                    continue
                STOP.clear()
                worker = threading.Thread(target=handle_command, args=(ev,), daemon=True)
                worker.start()
            else:
                handle_command(ev)
        elif t == "shutdown":
            STOP.set()
            if worker and worker.is_alive():
                worker.join(timeout=2.0)
            if on_shutdown:
                on_shutdown()
            break
