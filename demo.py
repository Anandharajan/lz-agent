"""Operator entry point (Python 3.11+, standard library only).

Manual workflow (two-day brief):
    python demo.py --example finance --out build            # successful Finance proposal
    python demo.py --example missing-supernet --out build   # clarification question
    python demo.py --example blocked --out build            # fully occupied /24 -> BLOCKED

Agentic mode (orchestrator agent + reviewer agent + human approval):
    python demo.py --agent "Create Finance dev and prod accounts in ap-south-1." --answer 10.42.0.0/16 --approve Anand
    python demo.py --agent "..." --provider ollama --model qwen3:4b          # local open-weight model
    python demo.py --agent "..." --provider huggingface                      # needs HF_TOKEN

Browser (both modes; agent mode at /agent):
    python demo.py --serve --host 127.0.0.1 --port 8765 [--provider ollama]   # Ctrl+C to stop
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))  # run from a fresh extraction without installing

from lz_agent.agentic.agent import AgentRunner  # noqa: E402
from lz_agent.agentic.models import make_client  # noqa: E402
from lz_agent.agentic.publisher import approve_and_publish  # noqa: E402
from lz_agent.agentic.session import NEEDS_INPUT, READY  # noqa: E402
from lz_agent.web import FINANCE_REQUEST, serve  # noqa: E402
from lz_agent.workflow import READY as MANUAL_READY  # noqa: E402
from lz_agent.workflow import run_attempt  # noqa: E402

INVENTORY = ROOT / "examples" / "finance_inventory.csv"


def example_form(name: str) -> dict[str, str]:
    base = {"request_text": FINANCE_REQUEST, "vpc_prefix": "24",
            "inventory_csv": INVENTORY.read_text(encoding="utf-8")}
    return {"finance": {**base, "supernet": "10.42.0.0/16"}, "missing-supernet": base,
            "blocked": {**base, "supernet": "10.42.0.0/24"}}[name]


def build_runner(args: argparse.Namespace) -> AgentRunner:
    env = dict(os.environ)
    if args.provider:
        env["LZ_MODEL_PROVIDER"] = args.provider
    if args.model:
        env["LZ_MODEL"] = args.model
    if args.base_url:
        env["LZ_BASE_URL"] = args.base_url
    return AgentRunner(make_client(env), args.out)


def run_agent(args: argparse.Namespace) -> int:
    runner = build_runner(args)
    inventory = (args.inventory or INVENTORY).read_text(encoding="utf-8")
    session = runner.start(args.agent, inventory)
    answers = list(args.answer or [])
    while session.status == NEEDS_INPUT and session.pending:
        print(f"\nAGENT ASKS: {session.pending['question']}")
        answer = answers.pop(0) if answers else (input("> ") if sys.stdin.isatty() else "")
        if not answer:
            break
        print(f"YOU: {answer}")
        session = runner.reply(session.session_id, answer)
    print("\nTRACE")
    for ev in session.trace:
        detail = ev.get("text") or ""
        if ev["kind"] in {"tool", "guardrail"}:
            detail = f"{ev.get('name')}: ok={ev.get('result', {}).get('ok', '-')}"
        print(f"  {ev['step']:>2} {ev['kind']:<9} {detail[:110]}")
    if session.status == READY and args.approve:
        session = approve_and_publish(session.session_id, args.out, args.approve)
    print(json.dumps({"status": session.status, "orchestrator": session.model_label,
                      "session_dir": str(session.directory(args.out)), "outcome": session.outcome,
                      "model_turns": session.turns_used}, indent=2, default=str))
    return 0 if session.status in {READY, "APPROVED", NEEDS_INPUT, "BLOCKED"} else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="LZ-Agent: agentic landing-zone planning prototype")
    parser.add_argument("--example", choices=["finance", "missing-supernet", "blocked"])
    parser.add_argument("--agent", metavar="REQUEST", help="run the orchestrator agent on a natural-language request")
    parser.add_argument("--answer", action="append", help="scripted reply to an agent question (repeatable)")
    parser.add_argument("--approve", metavar="NAME", help="approve a READY proposal (dry-run PR unless GitHub is configured)")
    parser.add_argument("--inventory", type=Path, help="occupied-CIDR CSV (default: examples/finance_inventory.csv)")
    parser.add_argument("--provider", help="ollama | huggingface | openrouter | openai-compatible | anthropic | bedrock | offline")
    parser.add_argument("--model", help="model id, e.g. qwen3:4b or openai/gpt-oss-120b")
    parser.add_argument("--base-url", help="OpenAI-compatible endpoint, e.g. http://localhost:8000/v1 (vLLM)")
    parser.add_argument("--out", type=Path, default=ROOT / "build", help="output root")
    parser.add_argument("--serve", action="store_true", help="start the local browser demo")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args(argv)

    if args.serve:
        serve(args.host, args.port, args.out, INVENTORY.read_text(encoding="utf-8"), build_runner(args))
        return 0
    if args.agent:
        return run_agent(args)
    if not args.example:
        parser.error("choose --example, --agent or --serve")
    attempt = run_attempt(example_form(args.example), args.out)
    print(json.dumps({
        "status": attempt.status, "run_dir": str(attempt.run_dir), "questions": attempt.questions,
        "issues": attempt.issues,
        "review": str(attempt.run_dir / "proposal" / "REVIEW.md") if attempt.status == MANUAL_READY else None,
    }, indent=2))
    expected = {"finance": MANUAL_READY, "missing-supernet": "NEEDS_INPUT", "blocked": "BLOCKED"}[args.example]
    return 0 if attempt.status == expected else 1


if __name__ == "__main__":
    sys.exit(main())
