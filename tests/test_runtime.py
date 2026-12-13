"""W7: MCP server protocol, AgentCore runtime HTTP contract, durable S3 session store (all offline)."""

from __future__ import annotations

import http.client
import io
import json
import shutil
import sys
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from lz_agent import mcp_server
from lz_agent.agentic.agent import AgentRunner
from lz_agent.agentic.session import S3SessionStore, Session, configure_store
from lz_agent.runtime_server import make_handler

INVENTORY = (ROOT / "examples" / "finance_inventory.csv").read_text(encoding="utf-8")
REQUEST = "Create Finance dev and prod accounts in ap-south-1"


class Tmp(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp(prefix="lz-rt-"))
        configure_store(None)

    def tearDown(self) -> None:
        configure_store(None)
        shutil.rmtree(self.root, ignore_errors=True)


class Mcp(Tmp):
    def rpc(self, messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
        out = io.StringIO()
        stdin = io.StringIO("".join(json.dumps(m) + "\n" for m in messages) + "not json\n")
        mcp_server.serve(AgentRunner(None, self.root), stdin, out)
        return [json.loads(line) for line in out.getvalue().splitlines()]

    def test_protocol_and_tools(self) -> None:
        msgs = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
             "params": {"name": "lz_start", "arguments": {"request": REQUEST, "inventory_csv": INVENTORY}}},
            {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "nope", "arguments": {}}},
            {"jsonrpc": "2.0", "id": 5, "method": "tools/call",
             "params": {"name": "lz_reply", "arguments": {"session_id": "bad", "answer": "x"}}},
            {"jsonrpc": "2.0", "id": 6, "method": "unknown/method"},
        ]
        r = self.rpc(msgs)
        by_id = {m.get("id"): m for m in r}
        self.assertEqual(by_id[1]["result"]["protocolVersion"], "2025-06-18")
        self.assertEqual(len(r), 7)  # notification gets no response; parse error gets one
        self.assertEqual({t["name"] for t in by_id[2]["result"]["tools"]}, {"lz_start", "lz_reply", "lz_status", "lz_import_ranges"})
        started = json.loads(by_id[3]["result"]["content"][0]["text"])
        self.assertEqual(started["status"], "NEEDS_INPUT")
        self.assertIn("CIDR", started["question"])
        self.assertEqual(by_id[4]["error"]["code"], -32602)
        self.assertTrue(by_id[5]["result"]["isError"])
        self.assertEqual(by_id[6]["error"]["code"], -32601)
        self.assertEqual(by_id[None]["error"]["code"], -32700)

    def test_full_session_over_mcp(self) -> None:
        r = self.rpc([{"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                       "params": {"name": "lz_start", "arguments": {"request": REQUEST, "inventory_csv": INVENTORY}}}])
        sid = json.loads(r[0]["result"]["content"][0]["text"])["session_id"]
        r = self.rpc([{"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                       "params": {"name": "lz_reply", "arguments": {"session_id": sid, "answer": "10.42.0.0/16"}}},
                      {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                       "params": {"name": "lz_status", "arguments": {"session_id": sid}}}])
        self.assertEqual(json.loads(r[0]["result"]["content"][0]["text"])["status"], "READY_FOR_REVIEW")
        self.assertTrue(json.loads(r[1]["result"]["content"][0]["text"])["trace"])


class Runtime(Tmp):
    def setUp(self) -> None:
        super().setUp()
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(AgentRunner(None, self.root)))
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        super().tearDown()

    def call(self, method: str, path: str, body: Any = None) -> tuple[int, dict[str, Any]]:
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        conn.request(method, path, json.dumps(body) if body is not None else None, {"Content-Type": "application/json"})
        r = conn.getresponse()
        data = json.loads(r.read() or b"{}")
        conn.close()
        return r.status, data

    def test_contract(self) -> None:
        self.assertEqual(self.call("GET", "/ping"), (200, {"status": "Healthy"}))
        status, started = self.call("POST", "/invocations", {"action": "start", "request": REQUEST, "inventory_csv": INVENTORY})
        self.assertEqual((status, started["status"]), (200, "NEEDS_INPUT"))
        status, done = self.call("POST", "/invocations", {"action": "reply", "session_id": started["session_id"],
                                                          "answer": "10.42.0.0/16"})
        self.assertEqual(done["status"], "READY_FOR_REVIEW")
        status, ranges = self.call("POST", "/invocations", {"action": "import_ranges", "name": "tf",
                                                            "text": (ROOT / "examples/artifacts/terraform-network.tf").read_text()})
        self.assertEqual([r["cidr"] for r in ranges["ranges"]], ["10.42.8.0/24", "10.42.8.0/26"])
        self.assertEqual(self.call("POST", "/invocations", {"action": "approve"})[0], 400)  # approval is not remote
        self.assertEqual(self.call("POST", "/invocations", [1, 2])[0], 400)
        self.assertEqual(self.call("GET", "/nope")[0], 404)


class FakeS3:
    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}

    def put_object(self, Bucket: str, Key: str, Body: bytes, **kw: Any) -> None:
        assert kw.get("ServerSideEncryption") == "AES256"
        self.objects[Key] = Body

    def list_objects_v2(self, Bucket: str, Prefix: str, **kw: Any) -> dict[str, Any]:
        return {"Contents": [{"Key": k} for k in sorted(self.objects) if k.startswith(Prefix)]}

    def get_object(self, Bucket: str, Key: str) -> dict[str, Any]:
        return {"Body": io.BytesIO(self.objects[Key])}


class DurableSessions(Tmp):
    def test_session_moves_between_instances_via_s3(self) -> None:
        s3 = FakeS3()
        configure_store(S3SessionStore("bucket", client=s3))
        s = AgentRunner(None, self.root / "instance-a").start(REQUEST, INVENTORY)
        self.assertTrue(any(k.endswith(f"{s.session_id}/session.json") for k in s3.objects))
        resumed = AgentRunner(None, self.root / "instance-b").reply(s.session_id, "10.42.0.0/16")  # different disk
        self.assertEqual(resumed.status, "READY_FOR_REVIEW")
        self.assertTrue(any(k.endswith("proposal/REVIEW.md") for k in s3.objects))
        self.assertEqual(Session.load(self.root / "instance-c", s.session_id).status, "READY_FOR_REVIEW")


if __name__ == "__main__":
    unittest.main()
