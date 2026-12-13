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

Generic deployment (see docs/END_TO_END_PLAN.md):
    --profile examples/profiles-acme.json        organization conventions (OU strategy, naming, sizes, ...)
    --artifact path/to/network-export.yaml       AWS Transform / LZA / CloudFormation / Terraform network export
    --discover-org --aws-profile <readonly>      read existing OUs/accounts from AWS Organizations (read-only)
    --eval [--provider ... --model ...]          golden-set evaluation report (build/evals/report.md)
    --deployment-status <session> --aws-profile <mgmt-readonly>
    --post-deploy <session> --aws-profile <tooling> [--skip-prowler]
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))  # run from a fresh extraction without installing

from lz_agent import evals, postdeploy  # noqa: E402
from lz_agent.agentic.agent import AgentRunner  # noqa: E402
from lz_agent.agentic.models import make_client, make_reviewer_client  # noqa: E402
from lz_agent.agentic.publisher import approve_and_publish  # noqa: E402
from lz_agent.agentic.session import NEEDS_INPUT, READY, Session  # noqa: E402
from lz_agent.aws_readers import read_org_snapshot  # noqa: E402
from lz_agent.profile import DEMO_PROFILE, load_profile  # noqa: E402
from lz_agent.web import FINANCE_REQUEST, serve  # noqa: E402
from lz_agent.workflow import READY as MANUAL_READY  # noqa: E402
from lz_agent.workflow import run_attempt  # noqa: E402

INVENTORY = ROOT / "examples" / "finance_inventory.csv"


def example_form(name: str) -> dict[str, str]:
    base = {"request_text": FINANCE_REQUEST, "vpc_prefix": "24",
            "inventory_csv": INVENTORY.read_text(encoding="utf-8")}
    return {"finance": {**base, "supernet": "10.42.0.0/16"}, "missing-supernet": base,
            "blocked": {**base, "supernet": "10.42.0.0/24"}}[name]


def model_env(args: argparse.Namespace) -> dict[str, str]:
    env = dict(os.environ)
    if args.provider:
        env["LZ_MODEL_PROVIDER"] = args.provider
    if args.model:
        env["LZ_MODEL"] = args.model
    if args.base_url:
        env["LZ_BASE_URL"] = args.base_url
    return env


def org_reader(args: argparse.Namespace) -> object:
    if not args.discover_org:
        return None
    import boto3  # noqa: PLC0415 - optional dependency, only for live discovery

    session = boto3.Session(profile_name=args.aws_profile)
    return lambda: read_org_snapshot(lambda service, region=None: session.client(service, region_name=region))


def build_runner(args: argparse.Namespace, profile: object = None) -> AgentRunner:
    env = model_env(args)
    max_tokens = int(env["LZ_MAX_TOKENS"]) if env.get("LZ_MAX_TOKENS") else None
    return AgentRunner(make_client(env), args.out, review_model=make_reviewer_client(env),
                       profile=profile or (load_profile(args.profile) if args.profile else DEMO_PROFILE),
                       org_reader=org_reader(args), max_total_tokens=max_tokens)


def run_agent(args: argparse.Namespace) -> int:
    runner = build_runner(args)
    inventory = (args.inventory or INVENTORY).read_text(encoding="utf-8")
    artifacts = {p.name: p.read_text(encoding="utf-8") for p in (args.artifact or [])}
    session = runner.start(args.agent, inventory, artifacts=artifacts)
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
    parser.add_argument("--profile", type=Path, help="organization profile (JSON, or YAML with PyYAML)")
    parser.add_argument("--artifact", type=Path, action="append", help="network export to import (repeatable)")
    parser.add_argument("--discover-org", action="store_true", help="read existing OUs/accounts (read-only, boto3)")
    parser.add_argument("--aws-profile", help="AWS CLI profile for discovery / post-deployment checks")
    parser.add_argument("--eval", action="store_true", help="run the golden-set evaluation")
    parser.add_argument("--deployment-status", metavar="SESSION", help="show AFT/Organizations status of a session")
    parser.add_argument("--post-deploy", metavar="SESSION", help="verify, probe guardrails and scan an approved session")
    parser.add_argument("--skip-prowler", action="store_true", help="skip the Prowler scan in --post-deploy")
    parser.add_argument("--out", type=Path, default=ROOT / "build", help="output root")
    parser.add_argument("--serve", action="store_true", help="start the local browser demo")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args(argv)

    if args.serve:
        serve(args.host, args.port, args.out, INVENTORY.read_text(encoding="utf-8"), build_runner(args))
        return 0
    if args.eval:
        env = model_env(args)
        report = evals.run(lambda prof, org: AgentRunner(make_client(env), args.out / "eval-sessions",
                                                          review_model=make_reviewer_client(env), profile=prof),
                           evals.load_scenarios(ROOT / "evals" / "scenarios.json"), ROOT)
        path = evals.write_report(report, args.out / "evals")
        print(json.dumps({k: report[k] for k in ("model", "scenarios", "passed", "pass_rate", "guardrail_pass_rate",
                                                 "avg_turns", "tool_errors")} | {"report": str(path)}, indent=2))
        return 0 if report["pass_rate"] == 1.0 else 1
    if args.deployment_status or args.post_deploy:
        client_for, account_client_for = postdeploy.boto3_factories(args.aws_profile, dict(os.environ))
        if args.deployment_status:
            status = postdeploy.deployment_status(Session.load(args.out, args.deployment_status), client_for)
            print(json.dumps(status, indent=2))
            return 0
        done = postdeploy.post_deploy(args.post_deploy, args.out, client_for, account_client_for,
                                      prowler_runner=None if args.skip_prowler else postdeploy.subprocess.run)
        print(json.dumps({"status": done.status, "evidence": str(done.directory(args.out) / "agent" / "EVIDENCE.md")}, indent=2))
        return 0 if done.status == postdeploy.VERIFIED else 1
    if args.agent:
        return run_agent(args)
    if not args.example:
        parser.error("choose --example, --agent, --serve, --eval, --deployment-status or --post-deploy")
    profile = load_profile(args.profile) if args.profile else DEMO_PROFILE
    attempt = run_attempt(example_form(args.example), args.out, profile=profile)
    print(json.dumps({
        "status": attempt.status, "run_dir": str(attempt.run_dir), "questions": attempt.questions,
        "issues": attempt.issues,
        "review": str(attempt.run_dir / "proposal" / "REVIEW.md") if attempt.status == MANUAL_READY else None,
    }, indent=2))
    expected = {"finance": MANUAL_READY, "missing-supernet": "NEEDS_INPUT", "blocked": "BLOCKED"}[args.example]
    return 0 if attempt.status == expected else 1


if __name__ == "__main__":
    sys.exit(main())
