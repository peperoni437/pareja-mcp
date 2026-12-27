"""Capture a file, approve it and verify its exact bytes through the real CLI.

All data is synthetic. Sessions are set up in process where the CLI step is not under test.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from pareja import core, filecheck, service
from pareja.store import Journal

# Part of almost every input. No capture, revise or verify output may repeat it.
MARK = "private-sentinel"
TEXT = (
    f"{MARK}\r\n\tif x:  \rafter a lone CR\n"
    "na\U000000efve cafe\U00000301 \U0001f331 \nno final newline"
)
DATA = TEXT.encode("utf-8")
BOM = b"\xef\xbb\xbf"
ANSWERS = [{"action": "accept", "reason": f"Añadida la unidad, {MARK}."}]

BLANK = "file must be nonempty text."
CONTROL = "file has unsupported control characters."
INVALID = (
    ("empty", b"", BLANK),
    ("blank", b" \t\r\n\n", BLANK),
    ("invalid UTF-8", DATA + b"\xff", "Input is not valid UTF-8."),
    ("NUL", DATA + b"\x00", CONTROL),
    ("bidi control", DATA + "\U0000202e".encode("utf-8"), CONTROL),
    ("too large", MARK.encode().ljust(core.MAX_DRAFT + 1, b"x"), "Input exceeds 32 KiB."),
)


def reply(ticket, verdict="approve"):
    concerns = ["Name the unit."] if verdict == "changes" else []
    return {
        "ticket": ticket,
        "verdict": verdict,
        "summary": "Read every line.",
        "concerns": concerns,
    }


class Files(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.home = root / "state"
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
        if args[0] in ("capture", "revise", "verify"):
            self.assertNotIn(MARK.encode(), proc.stdout + proc.stderr)
        return proc

    def state(self):
        """Every name and byte in the state folder, or None without a folder."""
        if not self.home.exists():
            return None
        return {path.name: path.read_bytes() for path in self.home.iterdir()}

    def unchanged(self, before):
        self.assertTrue(self.state() == before, "The command changed the state folder.")

    def capture(self, data):
        return json.loads(self.cli("capture", data=data).stdout)

    def verify(self, sid, data, *reasons):
        """Expect a match, or exactly these reasons in this order. State never changes."""
        before = self.state()
        proc = self.cli("verify", sid, data=data, expect=1 if reasons else 0)
        self.assertEqual(
            json.loads(proc.stdout),
            {"id": sid, "match": not reasons, "reasons": list(reasons)},
        )
        self.assertFalse(proc.stderr)
        self.unchanged(before)

    def refused(self, *args, data=DATA, message=""):
        before = self.state()
        proc = self.cli(*args, data=data, expect=2)
        self.assertFalse(proc.stdout)
        self.assertIn(message, proc.stderr.decode("utf-8"))
        self.unchanged(before)
        return proc

    def review(self, sid, verdict="approve", source="manual"):
        ticket = self.journal.get(sid)["rounds"][-1]["ticket"]
        self.journal.record(sid, reply(ticket, verdict), source=source)

    def close(self, sid):
        current = self.journal.get(sid)["rounds"][-1]
        concerns = (current["review"] or {}).get("concerns", [])
        answers = [{"action": "reject", "reason": "The unit is clear."} for _ in concerns]
        self.journal.close(sid, current["ticket"], "Keep this version.", answers=answers)

    def session(self, verdict="approve", source="manual", closed=True):
        sid = self.journal.start(filecheck.BRIEF, TEXT)["id"]
        if verdict:
            self.review(sid, verdict, source)
        if closed:
            self.close(sid)
        return sid

    def response(self, content):
        """Write a response file whose name is private too."""
        path = self.home.parent / f"{MARK}.json"
        if not isinstance(content, bytes):
            content = json.dumps(content, ensure_ascii=False).encode("utf-8")
        path.write_bytes(content)
        return str(path)

    def revise(self, sid, content, data):
        proc = self.cli("revise", sid, "--response-file", self.response(content), data=data)
        self.assertFalse(proc.stderr)
        return json.loads(proc.stdout)

    def awaiting_answers(self):
        sid = self.session("changes", closed=False)
        ticket = self.journal.get(sid)["rounds"][-1]["ticket"]
        return sid, {"ticket": ticket, "answers": ANSWERS}

    def test_full_flow_matches_only_the_same_bytes(self):
        start = self.capture(DATA)
        sid = start["id"]
        saved = self.journal.get(sid)
        self.assertEqual(start, service.receipt(saved))
        self.assertEqual((saved["mode"], saved["status"]), ("critique", "awaiting_review"))
        self.assertEqual(saved["brief"], filecheck.BRIEF)
        self.assertEqual(saved["rounds"][0]["draft"].encode("utf-8"), DATA)

        prompt = self.cli("prompt", sid).stdout.decode("utf-8")
        material = json.loads(prompt.split("\n\nMaterial\n")[-1])
        self.assertEqual(material, {"brief": filecheck.BRIEF, "draft": TEXT})

        self.cli("record", sid, data=json.dumps(reply(start["ticket"])).encode())
        decision = {
            "ticket": start["ticket"],
            "expected_status": "reviewed",
            "decision": "Keep this version.",
        }
        closed = json.loads(self.cli("close", sid, data=json.dumps(decision).encode()).stdout)
        self.assertEqual(closed["outcome"], "agreed")
        self.verify(sid, DATA)

        for label, other in (
            ("extra final newline", DATA + b"\n"),
            ("CRLF to LF", DATA.replace(b"\r\n", b"\n")),
            ("precomposed accent", TEXT.replace("e\U00000301", "\U000000e9").encode("utf-8")),
            ("BOM added", BOM + DATA),
            ("trailing space removed", DATA.replace(b" \n", b"\n")),
        ):
            with self.subTest(label):
                self.assertNotEqual(other, DATA)
                self.verify(sid, other, "different_bytes")

    def test_bom_is_part_of_the_file(self):
        sid = self.capture(BOM + DATA)["id"]
        self.assertEqual(self.journal.get(sid)["rounds"][0]["draft"], "\U0000feff" + TEXT)
        self.review(sid)
        self.close(sid)
        self.verify(sid, BOM + DATA)
        self.verify(sid, DATA, "different_bytes")

    def test_reasons_follow_the_session_state(self):
        for label, verdict, source, closed, reason in (
            ("awaiting review", None, "manual", False, "not_closed"),
            ("reviewed but open", "approve", "manual", False, "not_closed"),
            ("closed without review", None, "manual", True, "unreviewed"),
            ("closed after abstain", "abstain", "manual", True, "unreviewed"),
            ("closed after changes", "changes", "manual", True, "lead_decision"),
            ("simulated approval", "approve", "demo", True, "simulated_review"),
        ):
            with self.subTest(label):
                self.verify(self.session(verdict, source, closed), DATA, reason)
        with self.subTest("combined"):
            sid = self.session("changes", "demo")
            self.verify(sid, DATA + b"\n", "lead_decision", "simulated_review", "different_bytes")

    def test_approval_belongs_to_the_last_round(self):
        sid = self.session("changes", closed=False)
        ticket = self.journal.get(sid)["rounds"][-1]["ticket"]
        answers = [{"action": "accept", "reason": "Added the unit."}]
        self.journal.revise(sid, ticket, TEXT + " in seconds", answers=answers)
        self.review(sid)
        self.close(sid)
        self.verify(sid, DATA + b" in seconds")
        self.verify(sid, DATA, "different_bytes")

    def test_revise_takes_the_file_exactly_as_it_is(self):
        for label, data in (
            ("BOM and no final newline", BOM + DATA + b"\r\nin seconds"),
            ("final LF", DATA + b"\n"),
            ("final CRLF", DATA + b"\r\n"),
        ):
            with self.subTest(label):
                start = self.capture(DATA)
                sid = start["id"]
                self.review(sid, "changes")
                at = self.revise(sid, {"ticket": start["ticket"], "answers": ANSWERS}, data)
                saved = self.journal.get(sid)
                self.assertEqual(at, service.receipt(saved))
                self.assertEqual((at["round"], at["status"]), (2, "awaiting_review"))
                self.assertNotEqual(at["ticket"], start["ticket"])
                first, second = saved["rounds"]
                self.assertEqual(first["draft"].encode("utf-8"), DATA)
                self.assertEqual(first["answers"], ANSWERS)
                self.assertEqual(second["draft"].encode("utf-8"), data)
                self.review(sid)
                self.close(sid)
                self.verify(sid, data)
                self.verify(sid, DATA, "different_bytes")

    def test_revise_without_concerns_needs_only_the_ticket(self):
        for label, prefix, size in (
            ("plain", b"", 0),
            ("BOM", BOM, 0),
            ("exact size limit", b"", core.MAX_BYTES),
        ):
            with self.subTest(label):
                sid = self.session(closed=False)
                ticket = self.journal.get(sid)["rounds"][-1]["ticket"]
                content = (prefix + json.dumps({"ticket": ticket}).encode()).ljust(size)
                self.assertEqual(self.revise(sid, content, DATA + b"\n")["round"], 2)

    def test_revise_refuses_a_bad_response_and_keeps_the_ticket(self):
        sid, good = self.awaiting_answers()
        fields = "No other fields are accepted."
        for label, content, message in (
            ("malformed", f'{{"ticket": "{MARK}'.encode(), "Expected one UTF-8 JSON object."),
            ("array", [MARK], "Expected a JSON object."),
            ("duplicate key", f'{{"{MARK}": 1, "{MARK}": 2}}'.encode(), "Duplicate JSON key."),
            ("invalid UTF-8", MARK.encode() + b"\xff", "The response file is not valid UTF-8."),
            (
                "too large",
                json.dumps(good).encode().ljust(core.MAX_BYTES + 1),
                "The response file exceeds 128 KiB.",
            ),
            ("draft", good | {"draft": MARK}, fields),
            ("unknown field", good | {MARK: 1}, fields),
            ("missing ticket", {"answers": ANSWERS}, "Send a JSON object with ticket."),
            ("malformed ticket", good | {"ticket": MARK}, "Invalid session ID or review ticket."),
            ("stale ticket", good | {"ticket": "0" * 24}, "Stale or mismatched ticket."),
            ("null answers", good | {"answers": None}, "answers must be an array."),
            ("missing answers", {"ticket": good["ticket"]}, "Supply 1 answers"),
        ):
            with self.subTest(label):
                path = self.response(content)
                self.refused("revise", sid, "--response-file", path, message=message)
        self.assertEqual(self.revise(sid, good, DATA + b"\n")["round"], 2)

    def test_revise_refuses_a_bad_draft_and_keeps_the_ticket(self):
        sid, good = self.awaiting_answers()
        path = self.response(good)
        address = b"dev@lab.test"
        blocked = ("private data", DATA + b"\n" + address, "Blocked draft (email)")
        for label, data, message in (*INVALID, blocked):
            with self.subTest(label):
                proc = self.refused(
                    "revise", sid, "--response-file", path, data=data, message=message
                )
                self.assertNotIn(address, proc.stderr)
        self.assertEqual(self.revise(sid, good, DATA + b"\n")["round"], 2)

    def test_revise_reads_only_a_regular_response_file(self):
        sid, _ = self.awaiting_answers()
        folder = self.home.parent / f"{MARK}-folder"
        folder.mkdir()
        for label, path in (
            ("missing", f"{folder}-missing"),
            ("empty name", ""),
            ("directory", str(folder)),
            ("device", os.devnull),
        ):
            with self.subTest(label):
                self.refused(
                    "revise",
                    sid,
                    "--response-file",
                    path,
                    message="Cannot read the response file.",
                )
        with self.subTest("no value"):
            self.refused(
                "revise", sid, "--response-file", message="Check the value of --response-file."
            )

    @unittest.skipUnless(hasattr(os, "mkfifo"), "needs POSIX named pipes")
    def test_revise_does_not_wait_for_a_fifo(self):
        sid, _ = self.awaiting_answers()
        path = self.home.parent / f"{MARK}-fifo"
        os.mkfifo(path)  # Opening it for reading would block until the test times out.
        self.refused(
            "revise", sid, "--response-file", str(path), message="Cannot read the response file."
        )

    def test_invalid_input_is_refused_and_changes_nothing(self):
        sid = self.session()
        for label, data, message in INVALID:
            for args in (("capture",), ("verify", sid)):
                with self.subTest(label, command=args[0]):
                    self.refused(*args, data=data, message=message)

    def test_exact_size_limit_is_accepted(self):
        for label, data in (
            ("ASCII", MARK.encode().ljust(core.MAX_DRAFT, b"x")),
            ("multibyte", ("\U0001f331" * (core.MAX_DRAFT // 4)).encode("utf-8")),
        ):
            with self.subTest(label):
                self.assertEqual(len(data), core.MAX_DRAFT)
                sid = self.capture(data)["id"]
                self.review(sid)
                self.close(sid)
                self.verify(sid, data)

    def test_capture_refuses_private_data(self):
        address = b"dev@lab.test"
        proc = self.refused("capture", data=DATA + b"\n" + address, message="Blocked draft (email)")
        self.assertNotIn(address, proc.stderr)

    def test_term_blocked_after_approval_does_not_stop_a_match(self):
        sid = self.session()
        self.env["PAREJA_BLOCKED_TERMS"] = MARK
        self.refused("capture", message="Blocked draft (blocked_term)")
        self.verify(sid, DATA)

    def test_bad_ids_are_refused(self):
        self.session()
        for label, args, message in (
            ("malformed", (MARK,), "Invalid session ID"),
            ("uppercase", ("A" * 24,), "Invalid session ID"),
            ("unknown", ("0" * 24,), "Session not found."),
            ("missing", (), ""),
        ):
            with self.subTest(label):
                self.refused("verify", *args, message=message)

    def test_verify_does_not_create_the_state_folder(self):
        self.refused("verify", "0" * 24, message="Session not found.")
        self.assertFalse(self.home.exists())


if __name__ == "__main__":
    unittest.main()
