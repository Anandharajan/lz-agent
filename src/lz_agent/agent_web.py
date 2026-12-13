"""Browser pages for the agentic mode (server-rendered; no JavaScript; all output escaped)."""

from __future__ import annotations

import json
from html import escape
from pathlib import Path
from typing import Any
from urllib.parse import quote

from .agentic.session import APPROVED, BLOCKED, ESCALATED, NEEDS_INPUT, READY, REJECTED, Session

FINANCE_REQUEST = "Create Finance dev and prod accounts in ap-south-1."
STYLE = {READY: ("#e7f6ec", "#1b6e35"), APPROVED: ("#e7f6ec", "#1b6e35"), NEEDS_INPUT: ("#fff6e0", "#8a5a00"),
         BLOCKED: ("#fdeaea", "#a12020"), REJECTED: ("#fdeaea", "#a12020"), ESCALATED: ("#fdeaea", "#a12020")}
KIND_COLOR = {"human": "#2b3a8c", "model": "#6b3fa0", "tool": "#1b6e35", "guardrail": "#a12020", "system": "#555"}

EXTRA_CSS = """
.trace{border-left:3px solid #ddd;margin:8px 0 16px 6px;padding-left:14px}
.ev{margin:8px 0}.ev .k{display:inline-block;min-width:78px;font-size:12px;font-weight:700;text-transform:uppercase}
.ev pre{margin:4px 0 0;max-height:220px}.reply{background:#fff6e0;padding:12px;border-radius:6px;margin:12px 0}
.reply input{width:60%}.review li{margin:4px 0}.warn{color:#8a5a00;font-weight:600}
"""


def e(v: Any) -> str:
    return escape(str(v), quote=True)


def start_form(inventory_csv: str, model_label: str) -> str:
    return (
        f"<style>{EXTRA_CSS}</style><h2>Agent mode</h2>"
        f"<p><span class='mode'>Orchestrator: {e(model_label)}</span></p>"
        "<p>Describe what you need in plain language. The agent validates it, asks for anything missing, calls the "
        "planning tools, gets an independent security review, and prepares a proposal for your approval.</p>"
        "<form method='post' action='/agent/start'>"
        "<label for='request_text'>Request</label>"
        f"<textarea id='request_text' name='request_text'>{e(FINANCE_REQUEST)}</textarea>"
        "<label for='inventory_csv'>Occupied-CIDR inventory (CSV: cidr,description)</label>"
        f"<textarea id='inventory_csv' name='inventory_csv'>{e(inventory_csv)}</textarea>"
        "<label for='artifact_text'>Network export (optional)</label>"
        "<textarea id='artifact_text' name='artifact_text' placeholder='Paste an AWS Transform / LZA network-config, "
        "CloudFormation or Terraform network export; its address ranges are treated as occupied.'></textarea>"
        "<button type='submit'>Run agent</button></form>"
    )


def _event(ev: dict[str, Any]) -> str:
    color = KIND_COLOR.get(ev["kind"], "#333")
    label = {"model": "agent"}.get(ev["kind"], ev["kind"])
    parts = [f"<div class='ev'><span class='k' style='color:{color}'>{e(label)}</span> <small>#{ev['step']}</small> "]
    if ev.get("text"):
        parts.append(e(ev["text"]))
    if ev["kind"] == "model" and ev.get("tool_calls"):
        calls = "; ".join(f"{c['name']}({json.dumps(c['input'])})" for c in ev["tool_calls"])
        parts.append(f"<br><small>calls: {e(calls)}</small>")
    if ev["kind"] in {"tool", "guardrail"} and ev.get("name"):
        result = json.dumps(ev.get("result", {}), indent=1)
        if len(result) > 1500:
            result = result[:1500] + "\n..."
        parts.append(f"<b>{e(ev['name'])}</b><pre>{e(result)}</pre>")
    parts.append("</div>")
    return "".join(parts)


def session_page(session: Session, root: Path) -> str:
    bg, fg = STYLE.get(session.status, ("#eef2ff", "#2b3a8c"))
    sid = quote(session.session_id)
    out = [f"<style>{EXTRA_CSS}</style>",
           f"<div class='banner' style='background:{bg};color:{fg}'>{e(session.status.replace('_', ' '))} - agent session "
           f"{e(session.session_id)}</div>",
           f"<p><span class='mode'>Orchestrator: {e(session.model_label)}</span> &middot; model turns used: "
           f"{session.turns_used}</p>",
           f"<p><b>Request:</b> {e(session.request_text)}</p>"]
    if session.status == NEEDS_INPUT and session.pending:
        out.append(f"<div class='reply'><b>The agent asks:</b> {e(session.pending['question'])}"
                   f"<form method='post' action='/agent/s/{sid}/reply' style='display:block;margin:8px 0 0'>"
                   "<input name='answer' autocomplete='off' autofocus> <button type='submit'>Reply</button></form></div>")
    if session.outcome.get("reason"):
        out.append(f"<div class='issue'><b>Reason:</b> {e(session.outcome['reason'])}"
                   + (f"<br><i>Fix:</i> {e(session.outcome['fix'])}" if session.outcome.get("fix") else "") + "</div>")
    if session.outcome.get("summary"):
        out.append(f"<p><b>Agent summary:</b> {e(session.outcome['summary'])}</p>")
    review = session.state.get("review")
    if review:
        items = "".join(f"<li><span class='{'warn' if c['severity'] == 'warning' else ''}'>{e(c['severity'])}</span>: "
                        f"{e(c['comment'])}</li>" for c in review.get("comments", []))
        out.append(f"<h3>Security review (advisory)</h3><p>{e(review['reviewer'])}; verdict: <b>{e(review['verdict'])}</b>"
                   f"{(' &middot; ' + e(review['note'])) if review.get('note') else ''}</p><ul class='review'>{items}</ul>")
    if session.status == READY:
        out.append(f"<h3>Human approval</h3><form method='post' action='/agent/s/{sid}/approve'>"
                   "<label for='approver'>Your name</label><input id='approver' name='approver' autocomplete='off'>"
                   "<button type='submit'>Approve and open pull request</button></form>"
                   "<p class='hint'>Opens a PR in the AFT account-request repository if LZ_GITHUB_REPO and GITHUB_TOKEN "
                   "are set; otherwise records a dry run with the exact planned PR.</p>")
    approval = session.outcome.get("approval")
    if approval:
        target = approval.get("pull_request") or "dry run: see agent/pr_request.json"
        out.append(f"<p><b>Approved by</b> {e(approval['approved_by'])} at {e(approval['approved_at'])}: {e(target)}</p>")
    d = session.directory(root)
    files = sorted(p.relative_to(d).as_posix() for p in d.rglob("*") if p.is_file()) if d.exists() else []
    if files:
        out.append("<h3>Files from this session</h3><div class='links'>"
                   + "".join(f"<a href='/agent/s/{sid}/files/{quote(f)}'>{e(f)}</a>" for f in files) + "</div>")
    out.append("<h3>Agent trace</h3><div class='trace'>" + "".join(_event(ev) for ev in session.trace) + "</div>")
    review_md = d / "proposal" / "REVIEW.md"
    if review_md.is_file():
        out.append("<h3>REVIEW.md</h3><pre>" + e(review_md.read_text(encoding="utf-8")) + "</pre>")
    return "".join(out)
