"""Verify a submission ZIP from a clean extraction (cross-platform, stdlib only).

    python scripts/verify_package.py dist/lz-agent-submission.zip [--log evidence/clean_extraction_log.txt]

Extracts into a new temporary directory and runs the documented commands with
``python -I -S`` (isolated, no site-packages) to prove no third-party dependency is
needed. Then it starts the server and checks the clarification, success and blocked
paths over HTTP.
"""

from __future__ import annotations

import argparse
import http.client
import json
import platform
import socket
import subprocess
import sys
import tempfile
import time
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlencode

PY = [sys.executable, "-I", "-S"]


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def post(port: int, form: dict[str, str]) -> str:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    conn.request("POST", "/plan", urlencode(form), {"Content-Type": "application/x-www-form-urlencoded"})
    text = conn.getresponse().read().decode("utf-8")
    conn.close()
    return text


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("zip", type=Path)
    parser.add_argument("--log", type=Path)
    args = parser.parse_args()
    lines = [f"Clean-extraction verification of {args.zip.name}",
             f"When (UTC): {datetime.now(UTC):%Y-%m-%d %H:%M:%S}",
             f"Python: {platform.python_version()} on {platform.system()} {platform.release()}",
             f"Interpreter flags: {' '.join(PY[1:])} (isolated, no site-packages)", ""]
    ok = True
    with tempfile.TemporaryDirectory(prefix="lz-clean-") as tmp:
        with zipfile.ZipFile(args.zip) as zf:
            zf.extractall(tmp)
        project = Path(tmp) / "lz-agent"
        lines.append(f"Extracted to a fresh temporary directory ({sum(1 for _ in project.rglob('*') if _.is_file())} files)")

        def run(cmd: list[str], expect: int = 0) -> subprocess.CompletedProcess[str]:
            nonlocal ok
            proc = subprocess.run(cmd, cwd=project, capture_output=True, text=True, check=False)
            shown = " ".join(["python", *cmd[3:]])
            passed = proc.returncode == expect
            ok &= passed
            lines.append(f"$ {shown}\n  exit={proc.returncode} ({'as expected' if passed else 'UNEXPECTED'})")
            return proc

        proc = run([*PY, "-m", "unittest", "discover", "-s", "tests", "-p", "test_*.py", "-v"])
        summary = [ln for ln in proc.stderr.splitlines() if ln.startswith(("Ran ", "OK", "FAILED"))]
        lines += [f"  {ln}" for ln in summary]
        for example, status in (("finance", "READY_FOR_REVIEW"), ("missing-supernet", "NEEDS_INPUT"), ("blocked", "BLOCKED")):
            proc = run([*PY, "demo.py", "--example", example, "--out", "build"])
            got = json.loads(proc.stdout)["status"] if proc.stdout.strip() else "no output"
            ok &= got == status
            lines.append(f"  status={got} (expected {status})")

        proc = run([*PY, "demo.py", "--agent", "Create Finance dev and prod accounts in ap-south-1.",
                    "--answer", "10.42.0.0/16", "--approve", "Verifier", "--out", "build"])
        agent_status = json.loads(proc.stdout[proc.stdout.index("{"):])["status"] if "{" in proc.stdout else "no output"
        ok &= agent_status == "APPROVED"
        lines.append(f"  agent status={agent_status} (expected APPROVED: clarify -> tools -> audit -> review -> human approval)")

        port = free_port()
        server = subprocess.Popen([*PY, "demo.py", "--serve", "--host", "127.0.0.1", "--port", str(port), "--out", "build"],
                                  cwd=project, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            for _ in range(50):
                try:
                    socket.create_connection(("127.0.0.1", port), timeout=0.2).close()
                    break
                except OSError:
                    time.sleep(0.1)
            inventory = (project / "examples" / "finance_inventory.csv").read_text(encoding="utf-8")
            base = {"request_text": "Create Finance dev and prod accounts in ap-south-1.", "vpc_prefix": "24",
                    "inventory_csv": inventory}
            checks = {
                "clarification (no supernet) -> NEEDS INPUT": "NEEDS INPUT" in post(port, base),
                "success (10.42.0.0/16) -> READY + 10.42.1.0/24 + 10.42.2.0/24": all(
                    s in post(port, {**base, "supernet": "10.42.0.0/16"})
                    for s in ("READY FOR REVIEW", "10.42.1.0/24", "10.42.2.0/24")),
                "blocked (10.42.0.0/24) -> BLOCKED ALLOC-EXHAUSTED": all(
                    s in post(port, {**base, "supernet": "10.42.0.0/24"}) for s in ("BLOCKED", "ALLOC-EXHAUSTED")),
            }
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
            conn.request("POST", "/agent/start", urlencode({"request_text": base["request_text"], "inventory_csv": inventory}),
                         {"Content-Type": "application/x-www-form-urlencoded"})
            resp = conn.getresponse()
            resp.read()
            location = resp.getheader("Location") or ""
            conn.close()
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
            conn.request("GET", location)
            agent_page = conn.getresponse().read().decode("utf-8")
            conn.close()
            checks["agent mode (/agent) -> agent asks for the supernet"] = resp.status == 303 and "The agent asks" in agent_page
            lines.append(f"$ python demo.py --serve --host 127.0.0.1 --port {port}   (HTTP checks)")
            for name, passed in checks.items():
                ok &= passed
                lines.append(f"  {'PASS' if passed else 'FAIL'}  {name}")
        finally:
            server.terminate()
            server.wait(timeout=10)
    lines += ["", f"RESULT: {'ALL CHECKS PASSED' if ok else 'FAILURES PRESENT'}"]
    text = "\n".join(lines) + "\n"
    print(text)
    if args.log:
        args.log.parent.mkdir(parents=True, exist_ok=True)
        args.log.write_text(text, encoding="utf-8")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
