"""When input is rejected, the original round must still be usable."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pareja.core import Invalid, parse
from pareja.store import Journal


class Boundaries(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.home = self.root / "author"
        self.book = Journal(self.home)

    @staticmethod
    def approval(ticket):
        return {"ticket": ticket, "verdict": "approve", "summary": "It fits.", "concerns": []}

    def test_blind_abstention_does_not_expose_the_next_draft(self):
        state = self.book.start("Allocate the remaining space.", "Private proposal", mode="blind")
        sid = state["id"]
        ticket = state["rounds"][0]["ticket"]
        review = self.approval(ticket) | {"verdict": "abstain", "summary": "Need more context."}
        self.book.record(sid, review)
        with self.assertRaisesRegex(Invalid, "blind alternative"):
            self.book.revise(sid, ticket, "Leaked proposal")
        self.assertEqual(len(self.book.get(sid)["rounds"]), 1)
        with self.assertRaises(Invalid):
            self.book.prompt(sid)
        closed = self.book.close(sid, ticket, "Keep this private.", expected_status="reviewed")
        self.assertEqual(closed["outcome"], "unreviewed")

    def test_ollama_source_is_reserved_for_the_adapter(self):
        start = self.book.start("Keep leading zeros.", "return identifier")
        sid = start["id"]
        ticket = start["rounds"][0]["ticket"]
        reply = self.approval(ticket)
        with self.assertRaises(Invalid):
            self.book.record(sid, reply, source="ollama")
        with self.assertRaises(Invalid):
            self.book.record(sid, reply | {"source": "ollama"})
        self.assertEqual(self.book.get(sid)["status"], "awaiting_review")
        with patch("pareja.ollama.review", return_value=json.dumps(reply)) as model:
            actual = self.book.ask(sid, ticket, model="test-model")
        model.assert_called_once()
        self.assertEqual(actual["rounds"][-1]["review"]["source"], "ollama")

    def test_long_model_reply_can_be_resubmitted_on_the_same_ticket(self):
        state = self.book.start("Add one.", "return x + 1")
        sid = state["id"]
        approval = self.approval(state["rounds"][0]["ticket"])
        with self.assertRaisesRegex(Invalid, "8192"):
            self.book.record(sid, approval | {"summary": "ñ" * 4097})
        self.assertEqual(self.book.get(sid), state)
        result = self.book.record(sid, approval | {"summary": "ñ" * 4096})
        self.assertEqual(result["status"], "reviewed")

    def test_ambiguous_numbers_and_duplicate_object_members_are_refused(self):
        for bad in (
            '{"private-name":1e9999}',
            '{"outer":{"private-name":null,"private-name":0}}',
            '{"private-name": NaN}',
            '{"private-name": -Infinity}',
        ):
            with self.subTest(bad=bad), self.assertRaises(Invalid) as caught:
                parse(bad)
            self.assertNotIn("private-name", str(caught.exception))

    @unittest.skipUnless(os.name == "posix", "POSIX permissions")
    def test_linked_journal_fails_before_access(self):
        session = self.book.start("Add one.", "return x + 1")
        sid = session["id"]
        alias = self.root / "alias"
        alias.symlink_to(self.home, target_is_directory=True)
        with self.assertRaises(Invalid):
            Journal(alias).get(sid)
        second = self.root / "second"
        os.link(self.home / "reviews.sqlite3", second)
        with self.assertRaises(Invalid):
            self.book.get(sid)
        second.unlink()
        self.assertEqual(session, self.book.get(sid))

    @unittest.skipUnless(os.name == "posix", "POSIX permissions")
    def test_owner_only_permissions_are_required(self):
        first = self.book.start("Add one.", "return x + 1")
        db = self.home / "reviews.sqlite3"
        self.assertEqual(db.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.home.stat().st_mode & 0o777, 0o700)
        db.chmod(0o640)
        with self.assertRaises(Invalid):
            self.book.get(first["id"])
        db.chmod(0o600)
        self.home.chmod(0o750)
        with self.assertRaises(Invalid):
            self.book.get(first["id"])
        self.home.chmod(0o700)
        self.assertEqual(first, self.book.get(first["id"]))
