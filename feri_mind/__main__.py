import argparse
import sys

# P3: Ensure UTF-8 on Windows piped stdio before any I/O
if hasattr(sys.stdin, "reconfigure"):
    sys.stdin.reconfigure(encoding="utf-8")
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")

from .eval import format_eval_report, run_eval
from .loop import TurnLoop
from .protocol import STOP, main_stdio, set_mode
from .reflect import run_reflection
from .util import load_config


def run_cli(loop: TurnLoop) -> None:
    set_mode("cli")
    print("Feri CLI (mock/auto). Type /quit to exit.", file=sys.stderr)
    idx = 0
    while True:
        try:
            line = input("you> ").strip()
        except (EOFError, KeyboardInterrupt):
            print("", file=sys.stderr)
            break
        if not line:
            continue
        if line in ("/quit", "/exit"):
            break
        if line == "/stop":
            STOP.set()
            continue
        idx += 1
        STOP.clear()
        sys.stdout.write("feri> ")
        sys.stdout.flush()
        loop.handle_turn({"id": f"cli_{idx}", "text": line})


def main() -> None:
    parser = argparse.ArgumentParser(prog="feri_mind")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--stdio", action="store_true", help="Run JSON-lines stdio protocol")
    group.add_argument("--cli", action="store_true", help="Run interactive terminal chat")
    group.add_argument("--reflect", action="store_true", help="Run offline reflection and forgetting pass")
    group.add_argument("--eval", action="store_true", help="Run deterministic LongMemEval-style eval harness")
    parser.add_argument("--force", action="store_true", help="Force reflection even below importance threshold")
    args = parser.parse_args()

    if args.eval:
        rc, report = run_eval()
        print(format_eval_report(report))
        sys.exit(rc)

    cfg = load_config()
    loop = TurnLoop(cfg)

    if args.reflect:
        res = run_reflection(
            cfg, loop.memory, loop.graph, loop.provider, loop.audit, loop.budget, force=args.force
        )
        print(res.get("message", ""))
        return

    if args.cli:
        run_cli(loop)
    else:
        set_mode("stdio")
        main_stdio(loop.handle_turn, loop.handle_command, on_startup=loop.emit_status)


if __name__ == "__main__":
    main()
