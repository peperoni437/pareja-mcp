"""Verify the author's report without a Markdown package or a reviewer."""

import copy
import hashlib
import re
import unittest
from unittest.mock import patch

from pareja.report import markdown


def session():
    return {
        "id": "abcdef012345abcdef012345",
        "mode": "critique",
        "brief": "Review the cache policy.",
        "status": "closed",
        "outcome": "agreed",
        "decision": "Use a bounded cache.",
        "max_rounds": 3,
        "rounds": [
            {
                "ticket": "c0ffeecafedeadbeeffeeda1",
                "phase": "critique",
                "draft": "cache = {}\n",
                "review": {
                    "verdict": "changes",
                    "summary": "Use a size limit.",
                    "concerns": ["Unbounded memory", "Add a database"],
                    "source": "manual",
                },
                "answers": [
                    {"action": "accept", "reason": "Set a limit of 32."},
                    {"action": "reject", "reason": "Storage is temporary."},
                ],
            },
            {
                "ticket": "deadc0defeedfacedeadc0de",
                "phase": "critique",
                "draft": "cache = LRU(32)\n",
                "review": {
                    "verdict": "approve",
                    "summary": "The bound is explicit.",
                    "concerns": [],
                    "source": "ollama",
                },
                "answers": [],
            },
        ],
    }


def outside_blocks(report):
    """Inspect markup outside literal blocks, recognizing longer closing fences."""
    visible = []
    fence = None
    for line in report.splitlines():
        if fence:
            candidate = line.strip()
            if len(candidate) >= len(fence) and set(candidate) == {fence[0]}:
                fence = None
        elif match := re.fullmatch(r"(~{3,}|`{3,})(?:text|diff)", line):
            fence = match[1]
        elif not line.startswith("    "):
            visible.append(line)
    if fence:
        raise AssertionError("Unclosed code block")
    return "\n".join(visible)


class ReportTests(unittest.TestCase):
    def test_decision_trail_is_deterministic(self):
        data = session()
        original = copy.deepcopy(data)
        report = markdown(data)
        self.assertEqual(report, markdown(data))
        self.assertEqual(data, original)
        for item in data["rounds"]:
            self.assertNotIn(item["ticket"], report)
        self.assertIn("**Outcome** Agreed", report)
        self.assertIn("1 accepted, 1 rejected, 0 deferred, 0 unanswered", report)
        self.assertIn("Use a bounded cache.", report)
        self.assertIn("Author's copy", report)
        self.assertIn("Changes requested** · Manual entry", report)
        self.assertIn("Approved** · Ollama", report)
        self.assertIn("-cache = {}\n+cache = LRU(32)\n", report)
        self.assertTrue(report.endswith("\n"))
        first = data["rounds"][0]
        for concern, answer in zip(first["review"]["concerns"], first["answers"]):
            self.assertLess(report.index(concern), report.index(answer["reason"]))

    def test_exact_utf8_draft_and_digest(self):
        data = session()
        draft = "  niño 🎯\t\n\n  結果 👩‍💻  \n"
        data["rounds"][1]["draft"] = draft
        report = markdown(data)
        raw = draft.encode()
        self.assertIn(f"## Final draft\n\n~~~text\n{draft}\n~~~", report)
        self.assertIn(hashlib.sha256(raw).hexdigest(), report)
        self.assertIn(f"{len(raw)} UTF-8 bytes", report)
        self.assertNotIn("shown as escapes", report)

    def test_awaiting_review_and_unreviewed(self):
        data = session()
        data.update(status="awaiting_review", outcome=None, decision="", mode="critique")
        data["rounds"] = data["rounds"][1:]
        data["rounds"][0]["review"] = None
        report = markdown(data)
        self.assertIn("## Current draft", report)
        self.assertIn("Waiting for review", report)
        self.assertIn("**Outcome** Pending", report)
        self.assertIn("No decision recorded.", report)
        self.assertNotIn("Approved", report)
        data.update(status="closed", outcome="unreviewed", decision="Proceed with caution.")
        report = markdown(data)
        self.assertIn("**Outcome** Unreviewed", report)
        self.assertIn("No review recorded", report)

    def test_blind_proposal_and_abstention_are_distinct_from_approval(self):
        data = session()
        data.update(mode="blind", outcome="unreviewed")
        first, last = data["rounds"]
        first.update(phase="blind", answers=[])
        first["review"].update(verdict="alternative", concerns=[])
        last["review"].update(verdict="abstain", summary="More evidence needed.")
        report = markdown(data)
        self.assertIn("Blind proposal", report)
        self.assertIn("Alternative proposed** · Manual entry", report)
        self.assertIn("**Abstained**", report)
        self.assertIn("**Outcome** Unreviewed", report)
        self.assertNotIn("**Outcome** Agreed", report)

    def test_pending_concern_demo_and_deferred_answer(self):
        data = session()
        data.update(status="reviewed", outcome=None, decision="")
        last = data["rounds"][-1]
        last["review"].update(source="demo", verdict="changes", concerns=["Check eviction"])
        report = markdown(data)
        self.assertIn("simulated review", report)
        self.assertIn("Changes requested** · Demo (simulated)", report)
        self.assertIn("1 unanswered", report)
        self.assertIn("**Unanswered**", report)
        last["answers"] = [{"action": "defer", "reason": "Measure after rollout."}]
        data.update(status="closed", outcome="lead_decision", decision="Test separately.")
        report = markdown(data)
        self.assertIn("**Outcome** Lead decision", report)
        self.assertIn("1 deferred, 0 unanswered", report)
        self.assertIn("**Deferred**", report)
        self.assertNotIn("**Outcome** Agreed", report)

    def test_user_markup_stays_in_literal_blocks(self):
        payload = (
            "a\n  ~~~~~~~~~\n````\n## Forged\n"
            "![image](https://site.invalid)\n<script>fake()</script>\n~~~\n"
        )
        data = session()
        data.update(brief=payload, decision=payload)
        first = data["rounds"][0]
        first["draft"] = payload
        first["review"].update(concerns=[payload], summary=payload)
        first["answers"] = [{"action": "accept", "reason": payload}]
        data["rounds"][1]["draft"] = "modified\n" + payload
        report = markdown(data)
        self.assertIn(payload, report)
        markup = outside_blocks(report)
        for marker in ("## Forged", "![image]", "<script>", "site.invalid"):
            self.assertNotIn(marker, markup)
        self.assertIn("## Final draft", markup)
        self.assertIn("### Round 2", markup)

    def test_terminal_controls_and_invalid_unicode_are_visible(self):
        data = session()
        unsafe = "\x1b]8;;url\x07\x9b2J\r\b\u202e\u2069\u2028\u2029\ud800"
        data["rounds"][1]["draft"] = unsafe
        report = markdown(data)
        report.encode("utf-8")
        for char in unsafe:
            if not char.isprintable():
                self.assertNotIn(char, report)
        self.assertIn(r"\x1b", report)
        self.assertIn(r"\u202e", report)
        self.assertIn("No UTF-8 digest available", report)

    def test_long_fences_use_literal_indentation(self):
        # Some readers truncate fence lengths above 255. They can otherwise
        # turn a link in the draft into a real link in the rendered document.
        data = session()
        lines = ["~" * 256, "`" * 256, "[hidden](https://site.invalid)", "## Forged"]
        draft = "\n".join(lines)
        data["rounds"][1]["draft"] = draft
        report = markdown(data)
        self.assertIn("\n".join("    " + line for line in lines), report)
        self.assertNotIn("site.invalid", outside_blocks(report))
        self.assertIn(hashlib.sha256(draft.encode()).hexdigest(), report)

    def test_diff_preserves_terminal_newline_change(self):
        data = session()
        last = data["rounds"][1]
        last["draft"] = data["rounds"][0]["draft"]
        self.assertIn("draft is unchanged", markdown(data))
        last["draft"] = last["draft"].rstrip("\n")
        report = markdown(data)
        self.assertEqual(report.count("No newline at end of file"), 1)
        self.assertIn("-cache = {}\n+cache = {}\n", report)

    def test_large_versions_skip_expensive_comparison(self):
        for body in ("a" * 100_000, "a\n" * 500, "~" * 100_000):
            data = session()
            data["rounds"][0]["draft"] = "before\n" + body
            data["rounds"][1]["draft"] = "after\n" + body
            with patch("pareja.report.difflib.unified_diff") as diff:
                report = markdown(data)
                diff.assert_not_called()
            self.assertIn("Diff omitted for size", report)
            self.assertIn("before\n" + body, report)
            self.assertIn("after\n" + body, report)
            self.assertLess(len(report), 2 * len(body) + 4_000)

    def test_long_diff_is_omitted_in_full(self):
        data = session()
        data["rounds"][0]["draft"] = "old\n" * 100
        data["rounds"][1]["draft"] = "new\n" * 100
        report = markdown(data)
        self.assertIn("Diff omitted for size", report)
        self.assertNotIn("--- round-1", report)
        self.assertIn("old\n" * 100, report)
        self.assertIn("new\n" * 100, report)

    def test_unmatched_answers_are_never_silently_discarded(self):
        for absent in (True, False):
            with self.subTest(absent=absent):
                data = session()
                first = data["rounds"][0]
                if absent:
                    first["review"] = None
                else:
                    first["review"]["concerns"].pop()
                with self.assertRaises(ValueError):
                    markdown(data)

    def test_malformed_metadata_never_becomes_markup(self):
        for key in ("id", "status", "mode", "max_rounds", "outcome"):
            with self.subTest(key=key):
                data = session()
                data[key] = "x\n# Forged"
                with self.assertRaises(ValueError) as raised:
                    markdown(data)
                self.assertNotIn("Forged", str(raised.exception))
        data = session()
        data["rounds"][0]["review"]["source"] = "manual\n# Forged"
        with self.assertRaises(ValueError):
            markdown(data)


if __name__ == "__main__":
    unittest.main()
