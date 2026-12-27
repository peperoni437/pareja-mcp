"""The shared contract behind both front ends."""

import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from pareja import service
from pareja.core import Invalid
from pareja.store import Journal

START = {"brief": "Return the larger of two integers.", "draft": "return max(a, b)"}


class ServiceTest(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.book = Journal(Path(folder.name) / "state")

    def reply(self, at: dict, verdict: str, *concerns: str) -> dict:
        data = {
            "ticket": at["ticket"],
            "verdict": verdict,
            "summary": "Checked both branches.",
            "concerns": list(concerns),
        }
        return service.record(self.book, at["id"], data)

    def test_start_defaults_and_next_step(self) -> None:
        at = service.start(self.book, START)
        self.assertEqual((at["mode"], at["max_rounds"], at["round"]), ("critique", 3, 1))
        self.assertEqual(at["status"], "awaiting_review")
        self.assertIsNone(at["verdict"])
        self.assertIn("pareja record", at["next"])
        self.assertNotIn(START["draft"], str(at))

    def test_unknown_and_missing_fields_do_not_echo_names(self) -> None:
        for data in (START | {"private-name": 1}, {"brief": "x"}, [], None):
            with self.subTest(kind=type(data).__name__), self.assertRaises(Invalid) as caught:
                service.start(self.book, data)
            self.assertNotIn("private-name", str(caught.exception))

    def test_changes_need_one_answer_each(self) -> None:
        at = self.reply(service.start(self.book, START), "changes", "Name the inputs.")
        self.assertEqual(at["concern_count"], 1)
        self.assertIn("one answer per concern", at["next"])
        data = {"ticket": at["ticket"], "draft": "def larger(a, b): return max(a, b)"}
        with self.assertRaises(Invalid):
            service.revise(self.book, at["id"], data)
        answers = [{"action": "accept", "reason": "Named them."}]
        after = service.revise(self.book, at["id"], data | {"answers": answers})
        self.assertEqual(after["round"], 2)
        self.assertNotEqual(after["ticket"], at["ticket"])

    def test_approval_does_not_survive_an_identical_revision(self) -> None:
        at = self.reply(service.start(self.book, START), "approve")
        after = service.revise(
            self.book, at["id"], {"ticket": at["ticket"], "draft": START["draft"]}
        )
        done = service.close(
            self.book, at["id"], {"ticket": after["ticket"], "decision": "Ship nothing yet."}
        )
        self.assertEqual(done["outcome"], "unreviewed")
        self.assertIn("pareja report", done["next"])

    def test_show_separates_reviewer_text(self) -> None:
        at = service.start(self.book, START)
        self.assertIsNone(service.show(self.book, at["id"])["untrusted_review"])
        self.reply(at, "approve")
        view = service.show(self.book, at["id"])
        self.assertEqual(view["draft"], START["draft"])
        self.assertEqual(view["untrusted_review"]["notice"], service.NOTICE)
        self.assertEqual(view["untrusted_review"]["source"], "manual")

    def test_close_accepts_the_status_the_caller_saw(self) -> None:
        for reviewed, outcome in ((False, "unreviewed"), (True, "agreed")):
            with self.subTest(reviewed=reviewed):
                at = service.start(self.book, START)
                if reviewed:
                    at = self.reply(at, "approve")
                data = {
                    "ticket": at["ticket"],
                    "decision": "Stop here.",
                    "expected_status": at["status"],
                }
                self.assertEqual(service.close(self.book, at["id"], data)["outcome"], outcome)

    def test_close_notices_a_review_that_arrived_in_between(self) -> None:
        seen = service.start(self.book, START)
        self.reply(seen, "changes", "Name the inputs.")
        data = {
            "ticket": seen["ticket"],
            "decision": "Stop here.",
            "expected_status": seen["status"],
        }
        with self.assertRaisesRegex(Invalid, "Review status changed"):
            service.close(self.book, seen["id"], data)
        self.assertEqual(service.show(self.book, seen["id"])["status"], "reviewed")

    def test_close_without_a_status_uses_the_latest_state(self) -> None:
        seen = service.start(self.book, START)
        self.reply(seen, "approve")
        data = {"ticket": seen["ticket"], "decision": "Ship it."}
        self.assertEqual(service.close(self.book, seen["id"], data)["outcome"], "agreed")

    def test_expected_status_is_a_closed_choice(self) -> None:
        at = service.start(self.book, START)
        data = {"ticket": at["ticket"], "decision": "Stop here."}
        for value in (None, "", "closed", "private-value", 1, [], ["awaiting_review"], {}):
            with (
                self.subTest(value=value),
                mock.patch.object(self.book, "close") as close,
                self.assertRaises(Invalid) as caught,
            ):
                service.close(self.book, at["id"], data | {"expected_status": value})
            close.assert_not_called()
            text = str(caught.exception)
            self.assertIn("expected_status must be reviewed or awaiting_review.", text)
            self.assertNotIn("private-value", text)

    def test_null_answers_never_reach_the_journal(self) -> None:
        at = self.reply(service.start(self.book, START), "approve")
        for name, field in (("revise", "draft"), ("close", "decision")):
            data = {"ticket": at["ticket"], field: "Some text.", "answers": None}
            with (
                self.subTest(operation=name),
                mock.patch.object(self.book, name) as operation,
                self.assertRaisesRegex(Invalid, "^answers must be an array"),
            ):
                getattr(service, name)(self.book, at["id"], data)
            operation.assert_not_called()

    def test_show_applies_the_current_terms_to_saved_text(self) -> None:
        at = service.start(self.book, START)
        self.reply(at, "changes", "Name the inputs.")
        saved = self.book.get(at["id"])
        for field, term in (
            ("draft", "max(a, b)"),
            ("summary", "both branches"),
            ("concern", "the inputs"),
        ):
            late = Journal(self.book.home, blocked_terms=(term,))
            with self.subTest(field=field):
                with self.assertRaises(Invalid) as caught:
                    service.show(late, at["id"])
                text = str(caught.exception)
                self.assertIn(f"Blocked {field} (blocked_term)", text)
                self.assertIn("pareja report ID", text)
                self.assertNotIn(term, text)
                self.assertEqual(late.get(at["id"]), saved)

    def test_show_keeps_every_detail_when_nothing_matches(self) -> None:
        at = service.start(self.book, START)
        self.reply(at, "changes", "Name the inputs.", "Test equal values.")
        view = service.show(Journal(self.book.home, blocked_terms=("Cedar",)), at["id"])
        self.assertEqual(view, service.show(self.book, at["id"]))
        self.assertEqual(view["draft"], START["draft"])
        self.assertEqual(
            view["untrusted_review"],
            {
                "notice": service.NOTICE,
                "source": "manual",
                "summary": "Checked both branches.",
                "concerns": ["Name the inputs.", "Test equal values."],
            },
        )

    def test_blind_reply_leads_to_a_critique_round(self) -> None:
        at = self.reply(service.start(self.book, START | {"mode": "blind"}), "alternative")
        self.assertIn("critique round", at["next"])

    def test_blind_abstention_leads_to_a_close(self) -> None:
        at = self.reply(service.start(self.book, START | {"mode": "blind"}), "abstain")
        self.assertIn("Close with your decision.", at["next"])
        self.assertIn("unreviewed", at["next"])
        self.assertNotIn("revise", at["next"].lower())
        data = {"ticket": at["ticket"], "decision": "Go ahead without a second opinion."}
        self.assertEqual(service.close(self.book, at["id"], data)["outcome"], "unreviewed")

    def test_last_round_can_only_close(self) -> None:
        at = service.start(self.book, START | {"max_rounds": 1})
        self.assertIn("Round limit", self.reply(at, "abstain")["next"])

    def test_problem_hides_system_details(self) -> None:
        hidden = "private-detail"
        for error in (
            OSError(2, "missing", hidden),
            sqlite3.OperationalError(hidden),
            KeyError(hidden),
            RecursionError(hidden),
        ):
            with self.subTest(kind=type(error).__name__):
                self.assertNotIn(hidden, service.problem(error))
        self.assertEqual(service.problem(Invalid("Known text.")), "Known text.")

    def test_blocked_terms_come_from_lines(self) -> None:
        with mock.patch.dict(os.environ, {"PAREJA_BLOCKED_TERMS": "Cedar\r\n\n  Blue Oak \n"}):
            self.assertEqual(service.blocked_terms(), ("Cedar", "Blue Oak"))


if __name__ == "__main__":
    unittest.main()
