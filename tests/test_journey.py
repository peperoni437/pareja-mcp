"""Journal behaviour through its public API. Local only: the model is always faked."""

import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from unittest.mock import patch

from pareja.core import Invalid
from pareja.store import Journal

BRIEF = 'Try each export for client "Norte" at most three times, then alert.'
DRAFT = "for attempt in range(4):\n    send(export, host='legacy-gateway')"
FIXED = DRAFT.replace("range(4)", "range(3)")


def reply(session, verdict, summary, *concerns):
    return {
        "ticket": session["rounds"][-1]["ticket"],
        "verdict": verdict,
        "summary": summary,
        "concerns": list(concerns),
    }


def literal_guard(value, terms=()):
    return ["blocked term"] if any(term in value for term in terms) else []


def stricter_guard(value, terms=()):
    return ["internal host"] if "legacy-gateway" in value else []


class JournalCase(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.home = self.root / "state"
        self.book = Journal(self.home)
        self.session = self.book.start(BRIEF, DRAFT)
        self.sid = self.session["id"]
        self.ticket = self.session["rounds"][-1]["ticket"]


class CurrentBehaviour(JournalCase):
    def test_racing_reviews_store_exactly_one(self):
        gate = Barrier(2)
        replies = [
            reply(self.session, "approve", "Looks bounded."),
            reply(self.session, "changes", "Off by one.", "range(4) tries four times."),
        ]

        def attempt(body):
            book = Journal(self.home)
            gate.wait(10)
            try:
                return book.record(self.sid, body)
            except Invalid as error:
                return error

        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(attempt, replies))
        winners = [r for r in results if isinstance(r, dict)]
        losers = [r for r in results if isinstance(r, Invalid)]
        self.assertEqual((len(winners), len(losers)), (1, 1))
        self.assertIn("already has a review", str(losers[0]))
        self.assertEqual(self.book.get(self.sid), winners[0])

    def test_blind_hides_draft_and_late_edit_voids_approval(self):
        s = self.book.start(BRIEF, DRAFT, mode="blind", max_rounds=3)
        sid = s["id"]
        self.assertNotIn("legacy-gateway", self.book.prompt(sid))
        s = self.book.record(sid, reply(s, "alternative", "Loop three times."))
        s = self.book.revise(sid, s["rounds"][-1]["ticket"], FIXED)
        self.assertIn("legacy-gateway", self.book.prompt(sid))
        s = self.book.record(sid, reply(s, "approve", "Three attempts, as required."))
        s = self.book.revise(sid, s["rounds"][-1]["ticket"], FIXED + "\nalert()")
        s = self.book.close(sid, s["rounds"][-1]["ticket"], "Added the alert.")
        self.assertEqual(s["outcome"], "unreviewed")

    def test_blocked_review_is_neither_stored_nor_quoted(self):
        book = Journal(self.home, blocked_terms=("Proyecto Lince",))
        with self.assertRaises(Invalid) as caught:
            book.record(self.sid, reply(self.session, "approve", "Same as Proyecto Lince."))
        self.assertNotIn("lince", str(caught.exception).casefold())
        self.assertEqual(book.get(self.sid), self.session)
        saved = book.record(self.sid, reply(self.session, "abstain", "Need the logs."))
        self.assertEqual(saved["status"], "reviewed")

    def test_malformed_model_output_can_be_retried(self):
        good = reply(self.session, "changes", "Off by one.", "Use range(3).")
        outputs = [
            "```json\n" + json.dumps(good) + "\n```",
            json.dumps({**good, "confidence": 0.9}),
            json.dumps(good),
        ]
        with patch("pareja.ollama.review", side_effect=outputs):
            for _ in range(2):
                with self.assertRaises(Invalid):
                    self.book.ask(self.sid, self.ticket, model="fake")
                self.assertEqual(self.book.get(self.sid), self.session)
            saved = self.book.ask(self.sid, self.ticket, model="fake")
        self.assertEqual(saved["rounds"][-1]["review"]["source"], "ollama")

    def test_oversized_revision_rolls_back_and_can_be_shortened(self):
        quoted = '"\n'  # Doubles in size once JSON-escaped.
        s = self.book.start(quoted * 8192, quoted * 16384)
        sid, ticket = s["id"], s["rounds"][-1]["ticket"]
        concerns = [f"{n:02d} " + '"' * 1000 for n in range(12)]
        self.book.record(sid, reply(s, "changes", quoted * 4096, *concerns))
        answers = [{"action": "accept", "reason": '"' * 1000} for _ in concerns]
        before = self.book.get(sid)
        with self.assertRaisesRegex(Invalid, "exceeds|too large"):
            self.book.revise(sid, ticket, quoted * 16384, answers=answers)
        self.assertEqual(self.book.get(sid), before)
        after = self.book.revise(sid, ticket, FIXED, answers=answers)
        self.assertEqual(len(after["rounds"]), 2)


class RegressionTests(JournalCase):
    def test_reading_a_mistyped_home_creates_nothing(self):
        typo = self.root / "sttae"
        with self.assertRaises(Invalid):
            Journal(typo).get(self.sid)
        self.assertFalse(typo.exists())

    def test_damaged_database_gives_an_expected_error(self):
        (self.home / "reviews.sqlite3").write_bytes(b"partial sync " * 200)
        with self.assertRaises(Invalid):
            self.book.get(self.sid)

    def test_stricter_guard_keeps_history_readable_and_closable(self):
        with patch("pareja.core.findings", stricter_guard):
            self.assertEqual(self.book.get(self.sid), self.session)
            with self.assertRaises(Invalid):
                self.book.prompt(self.sid)
            closed = self.book.close(self.sid, self.ticket, "Superseded.")
        self.assertEqual(closed["outcome"], "unreviewed")

    def test_term_added_later_blocks_quoted_text(self):
        late = Journal(self.home, blocked_terms=('client "Norte"',))
        with patch("pareja.core.findings", literal_guard), self.assertRaises(Invalid):
            late.prompt(self.sid)


if __name__ == "__main__":
    unittest.main()
