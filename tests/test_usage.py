"""Regression cases for the assembled CLI and stdio server. All data is synthetic.

Run from a trusted checkout with the package importable from the current directory.
The optional Ollama checks only inspect startup and tools/list. They never call a model.
"""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from pareja import core, service
from pareja.store import Journal

META = {
    "io.modelcontextprotocol/protocolVersion": "2026-07-28",
    "io.modelcontextprotocol/clientCapabilities": {},
}


def request(number, method, **params):
    obj = {
        "jsonrpc": "2.0",
        "id": number,
        "method": method,
        "params": {"_meta": META, **params},
    }
    return json.dumps(obj, ensure_ascii=False).encode("utf-8")


class Usage(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.home = root / "state #é"
        self.journal = Journal(self.home)
        self.env = {
            "PAREJA_HOME": str(self.home),
            "HOME": str(root),
            "USERPROFILE": str(root),
            "TMPDIR": str(root),
            "TEMP": str(root),
            "TMP": str(root),
            "PATH": os.defpath,
            "PYTHONNOUSERSITE": "1",
            "PYTHONUTF8": "1",
        }
        if os.name == "nt":
            self.env["SystemRoot"] = os.environ["SystemRoot"]

    def cli(self, *args, data=b"", expect=0):
        proc = subprocess.run(
            [sys.executable, "-B", "-m", "pareja", *args],
            cwd=self.home.parent,
            env={**self.env, "PYTHONPATH": str(Path(service.__file__).resolve().parents[1])},
            input=data,
            capture_output=True,
            timeout=12,
            check=False,
        )
        self.assertEqual(proc.returncode, expect, proc.stderr.decode("utf-8"))
        self.assertNotIn(b"Traceback", proc.stderr)
        return proc

    def test_exported_prompt_fits_check_and_redact(self):
        """A valid prompt can reach the limit before the CLI adds a trailing newline."""
        quote = '"'
        start = service.start(self.journal, {"brief": quote * 16384, "draft": "before"})
        sid = start["id"]
        service.record(
            self.journal,
            sid,
            {
                "ticket": start["ticket"],
                "verdict": "changes",
                "summary": quote * 8192,
                "concerns": [chr(65 + i) + quote * 1023 for i in range(12)],
            },
        )
        answers = [{"action": "accept", "reason": quote * 1024} for _ in range(12)]
        preview = self.journal.get(sid)
        core.apply(
            preview,
            "revise",
            {
                "ticket": start["ticket"],
                "next_ticket": core.token(),
                "answers": answers,
                "draft": "x",
            },
        )
        # A double quote occupies two bytes in JSON. Compute the boundary from the
        # active prompt template so editorial changes do not break this fixture.
        space = core.MAX_BYTES + 1 - len(core.prompt(preview).encode("utf-8"))
        for size in (space, space - 1):
            draft = quote * (size // 2) + "x" * (size % 2)
            try:
                self.journal.revise(sid, start["ticket"], draft, answers=answers)
                break
            except core.Invalid:
                if size != space:
                    raise
        exported = self.cli("prompt", sid).stdout
        self.assertLessEqual(len(exported), core.MAX_BYTES)
        self.assertEqual(exported.rstrip(b"\n"), self.journal.prompt(sid).rstrip("\n").encode())
        self.cli("check", data=exported)
        self.assertEqual(self.cli("redact", data=exported).stdout, exported)

    def damaged(self, payload):
        """Put a malformed event in a separate synthetic session without editing prior rows."""
        live = service.start(self.journal, {"brief": "Check the formula.", "draft": "return n + 1"})
        sid = core.token()
        db = sqlite3.connect(self.home / "reviews.sqlite3")
        try:
            with db:
                db.execute("INSERT INTO events VALUES(?, 0, 'start', ?)", (sid, payload))
        finally:
            db.close()
        self.assertEqual(self.journal.get(live["id"])["status"], "awaiting_review")
        return sid

    def test_blob_in_journal_is_a_controlled_error(self):
        sid = self.damaged(b"private-sentinel")
        with self.assertRaises(core.Invalid) as caught:
            self.journal.get(sid)
        self.assertRegex(str(caught.exception).lower(), "journal|corrupt|storage|event")
        self.assertNotIn("private-sentinel", str(caught.exception))

    def test_truncated_saved_json_is_distinguished_from_user_input(self):
        sid = self.damaged('{"brief":"private-sentinel"')
        failed = self.cli("show", sid, expect=2)
        self.assertFalse(failed.stdout)
        wire = request(1, "tools/call", name="review_show", arguments={"id": sid})
        result = json.loads(self.cli("serve", data=wire + b"\n").stdout)["result"]
        self.assertTrue(result["isError"])
        for surface, message in (
            ("cli", failed.stderr.decode("utf-8")),
            ("mcp", result["content"][0]["text"]),
        ):
            with self.subTest(surface=surface):
                self.assertNotIn("private-sentinel", message)
                self.assertRegex(message.lower(), "journal|corrupt|storage|event")

    def test_local_reviewer_can_be_listed_offline(self):
        reply = self.cli(
            "serve",
            "--ollama-model",
            "test-model:1b",
            data=request(1, "tools/list") + b"\n",
        )
        listed = json.loads(reply.stdout)["result"]["tools"]
        self.assertIn("review_ask", {tool["name"] for tool in listed})
        self.assertFalse(self.home.exists())

    def test_continues_after_bad_utf8_and_truncated_json(self):
        data = b'{"a":"\xff"}\r\n{"truncated":\n' + request(4, "tools/list")
        response = self.cli("serve", data=data)
        self.assertFalse(response.stderr)
        first, second, listing = map(json.loads, response.stdout.split(b"\n")[:-1])
        self.assertEqual(first["error"]["code"], -32700)
        self.assertEqual(second["error"]["code"], -32700)
        self.assertTrue(listing["result"]["tools"])

    def test_large_unicode_and_mixed_line_endings_round_trip(self):
        draft = "α\r\nβ\rγ\nδ\u2028line\u2029" + "🌱" * 8000
        start = request(
            1,
            "tools/call",
            name="review_start",
            arguments={"brief": "Keep all lines.", "draft": draft},
        )
        self.assertLess(len(start), core.MAX_BYTES)
        first = self.cli("serve", data=start + b"\r\n")
        sid = json.loads(first.stdout)["result"]["structuredContent"]["id"]
        read = request(2, "tools/call", name="review_show", arguments={"id": sid})
        export = request(3, "tools/call", name="review_prompt", arguments={"id": sid})
        data = self.cli("serve", data=read + b"\r\n" + export).stdout
        show, prompt = [json.loads(line)["result"] for line in data.rstrip(b"\n").split(b"\n")]
        for result in (show, prompt):
            self.assertEqual(json.loads(result["content"][0]["text"]), result["structuredContent"])
        self.assertEqual(show["structuredContent"]["draft"], draft)
        exported = prompt["structuredContent"]["prompt"]
        self.assertEqual(json.loads(exported.split("\n\nMaterial\n")[-1])["draft"], draft)
        self.assertEqual(self.cli("prompt", sid).stdout.rstrip(b"\n"), exported.encode("utf-8"))

    def test_invalid_manual_review_file_does_not_consume_ticket(self):
        start = service.start(
            self.journal, {"brief": "Check the formula.", "draft": "return n + 1"}
        )
        sid = start["id"]
        for malformed in (
            b'{"summary":"private-sentinel"',
            b'{"summary":"\xff"}',
            b'{"verdict":"approve","verdict":"changes"}',
        ):
            failed = self.cli("record", sid, data=malformed, expect=2)
            self.assertNotIn(b"private-sentinel", failed.stderr)
            self.assertEqual(self.journal.get(sid)["status"], "awaiting_review")
        valid = {
            "ticket": start["ticket"],
            "verdict": "approve",
            "summary": "All good.",
            "concerns": [],
        }
        receipt = self.cli(
            "record", sid, data=b"\xef\xbb\xbf" + json.dumps(valid).encode() + b"\r\n"
        )
        self.assertEqual(json.loads(receipt.stdout)["status"], "reviewed")


if __name__ == "__main__":
    unittest.main()
