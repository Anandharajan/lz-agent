"""Human-approved publication: open a pull request in the AFT account-request repository.

Only a human action (the Approve button or ``demo.py --approve``) calls this module; the agent
has no tool for it. Without ``GITHUB_TOKEN``/``LZ_GITHUB_REPO`` it runs as a dry run and writes
the exact planned API calls to ``agent/pr_request.json``.

Environment:
    LZ_GITHUB_REPO      owner/repo of the AFT account-request repository
    GITHUB_TOKEN        token with contents:write and pull_requests:write on that repository
    LZ_GITHUB_BASE      base branch (default: the repository's default branch)
    LZ_GITHUB_PATH      folder for account requests (default: terraform)
    LZ_COMMIT_AUTHOR_NAME / LZ_COMMIT_AUTHOR_EMAIL  commit author (default: the token's user)

Recommended instead of a personal token: a GitHub App installed only on the account-request
repository, with "Contents: write" and "Pull requests: write" (no merge rights via branch protection):
    LZ_GITHUB_APP_ID, LZ_GITHUB_APP_INSTALLATION_ID, LZ_GITHUB_APP_PRIVATE_KEY (PEM text or file path)
A short-lived installation token, scoped to that one repository and those two permissions, is
minted per approval (needs the optional ``cryptography`` package for RS256 signing).
"""

from __future__ import annotations

import base64
import json
import os
import time
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .session import APPROVED, READY, Session, now_iso

API = "https://api.github.com"
Http = Callable[[str, str, dict[str, Any] | None, str], dict[str, Any]]


def _http(method: str, url: str, body: dict[str, Any] | None, token: str) -> dict[str, Any]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers={  # noqa: S310 (api.github.com only)
        "Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as resp:  # noqa: S310 (fixed https URL)
        payload = resp.read()
    return json.loads(payload) if payload else {}


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def app_jwt(app_id: str, private_key_pem: str, now: float | None = None) -> str:
    """RS256 JWT for GitHub App authentication (valid 9 minutes, backdated 60 s for clock skew)."""
    from cryptography.hazmat.primitives import hashes, serialization  # noqa: PLC0415 (optional)
    from cryptography.hazmat.primitives.asymmetric import padding, rsa  # noqa: PLC0415

    issued = int(now if now is not None else time.time()) - 60
    header = _b64url(json.dumps({"alg": "RS256", "typ": "JWT"}, separators=(",", ":")).encode())
    payload = _b64url(json.dumps({"iat": issued, "exp": issued + 600, "iss": str(app_id)}, separators=(",", ":")).encode())
    key = serialization.load_pem_private_key(private_key_pem.encode("utf-8"), password=None)
    if not isinstance(key, rsa.RSAPrivateKey):
        raise ValueError("GitHub App private keys are RSA keys")
    signature = key.sign(f"{header}.{payload}".encode("ascii"), padding.PKCS1v15(), hashes.SHA256())
    return f"{header}.{payload}.{_b64url(signature)}"


def app_installation_token(env: dict[str, str], repo: str, http: Http) -> str:
    """Mint an installation token limited to ``repo`` with contents + pull_requests write."""
    key = env["LZ_GITHUB_APP_PRIVATE_KEY"]
    if not key.lstrip().startswith("-----BEGIN") and os.path.isfile(key):
        key = open(key, encoding="utf-8").read()  # noqa: SIM115 - short read of a key file
    jwt = app_jwt(env["LZ_GITHUB_APP_ID"], key)
    resp = http("POST", f"{API}/app/installations/{env['LZ_GITHUB_APP_INSTALLATION_ID']}/access_tokens",
                {"repositories": [repo.split("/", 1)[1]],
                 "permissions": {"contents": "write", "pull_requests": "write"}}, jwt)
    return str(resp["token"])


def plan_pull_request(session: Session, root: Path, path_prefix: str) -> dict[str, Any]:
    d = session.directory(root)
    requests = sorted((d / "proposal" / "account-requests").glob("*.tf"))
    review = (d / "proposal" / "REVIEW.md").read_text(encoding="utf-8")
    return {
        "branch": f"lz-agent/{session.session_id}",
        "title": f"LZ-Agent proposal {session.session_id}: {', '.join(p.stem for p in requests)}",
        "body": review + "\n\n---\nOpened after human approval in LZ-Agent. Example values must be substituted "
                         "before merge (see AFT_MODULE_CONTRACT.md in the review bundle).",
        "files": {f"{path_prefix.strip('/')}/{p.name}": p.read_text(encoding="utf-8") for p in requests},
    }


def approve_and_publish(session_id: str, root: Path, approver: str, env: dict[str, str] | None = None,
                        http: Http = _http) -> Session:
    env = dict(os.environ if env is None else env)
    session = Session.load(root, session_id)
    if session.status != READY:
        raise ValueError(f"only READY_FOR_REVIEW sessions can be approved (status {session.status})")
    approver = approver.strip()[:100] or "unnamed reviewer"
    plan = plan_pull_request(session, root, env.get("LZ_GITHUB_PATH", "terraform"))
    repo, token = env.get("LZ_GITHUB_REPO", ""), env.get("GITHUB_TOKEN", "")
    if repo and not token and env.get("LZ_GITHUB_APP_ID") and env.get("LZ_GITHUB_APP_INSTALLATION_ID") \
            and env.get("LZ_GITHUB_APP_PRIVATE_KEY"):
        token = app_installation_token(env, repo, http)
    out = session.directory(root) / "agent"
    out.mkdir(parents=True, exist_ok=True)
    record: dict[str, Any] = {"approved_by": approver, "approved_at": now_iso(), "repo": repo or None}
    if not repo or not token:
        (out / "pr_request.json").write_text(json.dumps({**plan, "repo": repo or "<LZ_GITHUB_REPO>"}, indent=2),
                                             encoding="utf-8")
        record.update(mode="dry-run", note="LZ_GITHUB_REPO/GITHUB_TOKEN not set; planned PR written to agent/pr_request.json")
    else:
        base = env.get("LZ_GITHUB_BASE") or http("GET", f"{API}/repos/{repo}", None, token)["default_branch"]
        sha = http("GET", f"{API}/repos/{repo}/git/ref/heads/{base}", None, token)["object"]["sha"]
        http("POST", f"{API}/repos/{repo}/git/refs", {"ref": f"refs/heads/{plan['branch']}", "sha": sha}, token)
        author = {"name": env["LZ_COMMIT_AUTHOR_NAME"], "email": env["LZ_COMMIT_AUTHOR_EMAIL"]} \
            if env.get("LZ_COMMIT_AUTHOR_NAME") and env.get("LZ_COMMIT_AUTHOR_EMAIL") else None
        for path, content in plan["files"].items():
            body: dict[str, Any] = {"message": f"Add proposed account request {Path(path).stem}",
                                    "content": base64.b64encode(content.encode("utf-8")).decode("ascii"),
                                    "branch": plan["branch"]}
            if author:
                body["author"] = body["committer"] = author
            http("PUT", f"{API}/repos/{repo}/contents/{path}", body, token)
        pr = http("POST", f"{API}/repos/{repo}/pulls",
                  {"title": plan["title"], "head": plan["branch"], "base": base, "body": plan["body"]}, token)
        record.update(mode="github", pull_request=pr.get("html_url"), branch=plan["branch"], base=base)
    (out / "approval.json").write_text(json.dumps(record, indent=2), encoding="utf-8")
    session.status = APPROVED
    session.outcome = {**session.outcome, "approval": record}
    session.log("human", text=f"Approved by {approver}", approval=record)
    session.save(root)
    return session
