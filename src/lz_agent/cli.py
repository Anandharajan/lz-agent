"""Command-line entry point: ``lz-agent plan examples/requirement.yaml --out build/``."""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

import yaml

from .agents.network import StaticInventory
from .orchestrator import DirectoryPublisher, Orchestrator, State, render_pr_body

EXIT = {State.READY_FOR_REVIEW: 0, State.ESCALATED: 2, State.FAILED: 1}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="lz-agent", description="Agentic AWS landing zone factory")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("plan", help="requirement -> audited GitOps change set + PR body")
    p.add_argument("requirement", type=Path)
    p.add_argument("--out", type=Path, default=Path("build"))
    p.add_argument("--inventory", type=Path, help="AWS Transform / RVTools CSV with a 'cidr' column")
    p.add_argument("--bedrock-model", help="Bedrock model id for PR rationale (optional)")
    p.add_argument("--region", default="ap-south-1")
    p.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO if args.verbose else logging.WARNING,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    req = yaml.safe_load(args.requirement.read_text(encoding="utf-8"))
    llm = None
    if args.bedrock_model:
        from .llm import BedrockConverseClient  # noqa: PLC0415
        llm = BedrockConverseClient(args.bedrock_model, args.region)
    transform = StaticInventory.from_csv(args.inventory) if args.inventory else None

    result = Orchestrator(llm=llm, transform=transform).run(req)
    location = DirectoryPublisher(args.out).publish(result, render_pr_body(result, req))
    print(json.dumps({"run_id": result.run_id[:12], "state": result.state.value,
                      "files": len(result.files), "findings": len(result.findings),
                      "output": location, "error": result.error}, indent=2))
    return EXIT.get(result.state, 1)


if __name__ == "__main__":
    sys.exit(main())
