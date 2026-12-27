"""The command line, driven through main with private state and fake stdin."""

import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from pareja import __version__, cli, service
from pareja.core import MAX_BYTES
from pareja.store import Journal

ROOT = Path(__file__).resolve().parent.parent
START = {"brief": "Return the larger of two integers.", "draft": "return max(a, b)"}
MARK = "zq-private-marker"
UNKNOWN_ID = "0" * 24


class Terminal(io.TextIOWrapper):
    def isatty(self) -> bool:
        return True


class Screen(io.StringIO):
    def isatty(self) -> bool:
        return True


class CliTest(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        home = str(Path(folder.name) / "state")
        env = mock.patch.dict(os.environ, {"PAREJA_HOME": home})
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("PAREJA_BLOCKED_TERMS", None)

    def run_cli(
        self,
        *argv: str,
        stdin: object = b"",
        stream: type = io.TextIOWrapper,
        sink: type = io.StringIO,
    ):
        raw = stdin if isinstance(stdin, bytes) else json.dumps(stdin).encode("utf-8")
        source = stream(io.BytesIO(raw), encoding="utf-8")
        out, err = sink(), io.StringIO()
        with mock.patch.object(sys, "stdin", source), redirect_stdout(out), redirect_stderr(err):
            try:
                code = cli.main(argv)
            except SystemExit as stop:
                code = stop.code
        return code, out.getvalue(), err.getvalue()

    def ok(self, *argv: str, stdin: object = b"") -> str:
        code, out, err = self.run_cli(*argv, stdin=stdin)
        self.assertEqual((code, err), (0, ""))
        return out

    def ok_json(self, *argv: str, stdin: object = b"") -> dict:
        out = self.ok(*argv, stdin=stdin)
        self.assertTrue(out.endswith("}\n"))
        return json.loads(out)

    def fails(self, *argv: str, stdin: object = b"") -> str:
        code, out, err = self.run_cli(*argv, stdin=stdin)
        self.assertEqual((code, out), (2, ""))
        self.assertIn("pareja: ", err)
        self.assertNotIn("Traceback", err)
        self.assertNotIn(MARK, err)
        return err

    def reply(self, at: dict, verdict: str, *concerns: str) -> dict:
        return {
            "ticket": at["ticket"],
            "verdict": verdict,
            "summary": "Checked both branches.",
            "concerns": list(concerns),
        }

    def test_full_critique_flow(self) -> None:
        at = self.ok_json("start", stdin=START)
        sid = at["id"]
        prompt = self.ok("prompt", sid)
        self.assertEqual(prompt, Journal().prompt(sid) + "\n")
        self.assertIn(START["draft"], prompt)

        at = self.ok_json("record", sid, stdin=self.reply(at, "changes", "Name the función."))
        self.assertEqual((at["status"], at["concern_count"]), ("reviewed", 1))
        shown = self.ok("show", sid)
        self.assertIn("función", shown)
        view = json.loads(shown)
        self.assertEqual(view["draft"], START["draft"])
        self.assertEqual(view["untrusted_review"]["notice"], service.NOTICE)
        self.assertNotIn("brief", view)
        self.assertEqual(self.ok_json("show", sid, "--full"), Journal().get(sid))

        answers = [{"action": "accept", "reason": "Named it."}]
        revision = {"ticket": at["ticket"], "draft": "larger = max", "answers": answers}
        at = self.ok_json("revise", sid, stdin=revision)
        self.assertEqual((at["round"], at["status"]), (2, "awaiting_review"))
        at = self.ok_json("record", sid, stdin=self.reply(at, "approve"))
        decision = {"ticket": at["ticket"], "decision": "Use the named version."}
        at = self.ok_json("close", sid, stdin=decision)
        self.assertEqual((at["status"], at["outcome"]), ("closed", "agreed"))

        report = self.ok("report", sid)
        self.assertTrue(report.startswith("# Pareja review\n"))
        self.assertIn("- **Outcome** Agreed\n", report)
        self.assertIn("Use the named version.", report)

    def test_blind_prompt_excludes_the_draft(self) -> None:
        at = self.ok_json("start", stdin=START | {"mode": "blind"})
        prompt = self.ok("prompt", at["id"])
        self.assertIn(START["brief"], prompt)
        self.assertNotIn(START["draft"], prompt)

    def test_demo_endings(self) -> None:
        self.assertIn("- **Outcome** Agreed\n", self.ok("demo"))
        for ending, label in (
            ("agreed", "Agreed"),
            ("lead_decision", "Lead decision"),
            ("unreviewed", "Unreviewed"),
        ):
            with self.subTest(ending=ending):
                self.assertIn(f"- **Outcome** {label}\n", self.ok("demo", "--ending", ending))

    def test_bare_command_and_version(self) -> None:
        text = self.ok()
        self.assertIn("pareja start < start.json", text)
        self.assertIn("shell history", text)
        self.assertEqual(self.ok("--version"), f"pareja {__version__}\n")

    def test_workflow_reviews_the_new_round_before_close(self) -> None:
        steps = re.findall(r"^  pareja (\w+) ", self.ok("--help"), re.MULTILINE)
        expected = "demo start prompt record revise prompt record close report"
        self.assertEqual(steps, expected.split())

    def test_every_command_has_help(self) -> None:
        for name in [
            "demo",
            "start",
            "prompt",
            "record",
            "revise",
            "close",
            "show",
            "report",
            "ask",
            "check",
            "redact",
            "serve",
            "capture",
            "verify",
        ]:
            with self.subTest(command=name):
                self.assertIn(f"pareja {name}", self.ok(name, "--help"))

    def example(self, name: str, **changes: str) -> dict:
        text = self.ok(name, "--help")
        return json.loads(text[text.index("{") : text.rindex("}") + 1]) | changes

    def test_help_examples_work_in_order(self) -> None:
        at = self.ok_json("start", stdin=self.example("start"))
        sid = at["id"]
        for name in ("record", "revise", "record", "close"):
            data = self.example(name, ticket=at["ticket"])
            at = self.ok_json(name, sid, stdin=data)
        self.assertEqual(at["outcome"], "lead_decision")

    def test_close_help_recommends_the_observed_status(self) -> None:
        self.assertEqual(self.example("close")["expected_status"], "reviewed")
        text = self.ok("close", "--help")
        self.assertIn("optional but strongly recommended", text)
        self.assertIn("new ticket", text)

    def test_close_stops_when_a_review_arrived_meanwhile(self) -> None:
        at = self.ok_json("start", stdin=START)
        sid = at["id"]
        decision = {
            "ticket": at["ticket"],
            "expected_status": at["status"],
            "decision": "Close without a review.",
        }
        self.ok("record", sid, stdin=self.reply(at, "approve"))
        err = self.fails("close", sid, stdin=decision)
        self.assertIn("Review status changed.", err)
        self.assertIn("pareja show ID", err)
        seen = self.ok_json("show", sid)["status"]
        self.assertEqual(seen, "reviewed")
        done = self.ok_json("close", sid, stdin=decision | {"expected_status": seen})
        self.assertEqual((done["status"], done["outcome"]), ("closed", "agreed"))

    def test_plain_show_follows_the_current_guard(self) -> None:
        at = self.ok_json("start", stdin=START | {"draft": f"return max(a, b)  # {MARK}"})
        self.assertIn(MARK, self.ok("show", at["id"]))
        with mock.patch.dict(os.environ, {"PAREJA_BLOCKED_TERMS": MARK}):
            err = self.fails("show", at["id"])
            self.assertIn("blocked_term", err)
            self.assertIn("--full", err)
            self.assertIn(MARK, self.ok("show", at["id"], "--full"))
            self.assertIn(MARK, self.ok("report", at["id"]))

    def test_documented_walkthrough_works(self) -> None:
        guide = (ROOT / "docs" / "cli.md").read_text(encoding="utf-8")
        blocks = re.findall(r"```json\n(.*?)```", guide, re.DOTALL)
        first, revision, second, decision, alternative = map(json.loads, blocks)

        at = self.ok_json("start", stdin=(ROOT / "examples" / "start.json").read_bytes())
        for name, data in (
            ("record", first),
            ("revise", revision),
            ("record", second),
            ("close", decision),
        ):
            at = self.ok_json(name, at["id"], stdin=data | {"ticket": at["ticket"]})
        self.assertEqual(at["outcome"], "agreed")

        at = self.ok_json("start", stdin=(ROOT / "examples" / "blind.json").read_bytes())
        at = self.ok_json("record", at["id"], stdin=alternative | {"ticket": at["ticket"]})
        self.assertEqual((at["phase"], at["verdict"]), ("blind", "alternative"))

    def test_invalid_input_is_safe_and_actionable(self) -> None:
        duplicate = f'{{"brief": "{MARK}", "brief": "{MARK}"}}'.encode()
        for raw, expected in (
            (b"", "Expected one UTF-8 JSON object."),
            (MARK.encode(), "Expected one UTF-8 JSON object."),
            (b"[]", "Expected a JSON object."),
            (duplicate, "Duplicate JSON key."),
            (b"\xff\xfe" + MARK.encode(), "Input is not valid UTF-8."),
            (b"x" * (MAX_BYTES + 1), "Input exceeds 128 KiB."),
            (json.dumps(START | {MARK: 1}).encode(), "No other fields are accepted."),
            (json.dumps(START | {"mode": MARK}).encode(), "Choose one of: blind, critique"),
        ):
            with self.subTest(expected=expected):
                err = self.fails("start", stdin=raw)
                self.assertIn(expected, err)
                self.assertIn("pareja start --help", err)

    def test_session_errors(self) -> None:
        for name in ("prompt", "show", "report"):
            with self.subTest(command=name):
                self.assertIn("Session not found.", self.fails(name, UNKNOWN_ID))
                self.assertIn("Invalid session ID", self.fails(name, MARK))
        at = self.ok_json("start", stdin=START)
        stale = self.reply(at, "approve") | {"ticket": UNKNOWN_ID}
        err = self.fails("record", at["id"], stdin=stale)
        self.assertIn("Stale or mismatched ticket.", err)
        self.assertIn("pareja show ID", err)
        self.ok("record", at["id"], stdin=self.reply(at, "approve"))
        self.assertIn("not waiting for a review", self.fails("prompt", at["id"]))
        early = {"ticket": at["ticket"], "decision": "Done.", "answers": [{}]}
        self.assertIn("Supply 0 answers", self.fails("close", at["id"], stdin=early))
        self.assertIn("Send a JSON object", self.fails("revise", at["id"], stdin={}))

    def test_byte_order_mark_is_accepted(self) -> None:
        self.ok("start", stdin=b"\xef\xbb\xbf" + json.dumps(START).encode())

    def test_terminal_input_gets_a_note(self) -> None:
        code, out, err = self.run_cli("start", stdin=json.dumps(START).encode(), stream=Terminal)
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["round"], 1)
        self.assertIn("Ctrl-D", err)

    def test_usage_errors_do_not_echo_values(self) -> None:
        for argv in (
            (MARK,),
            ("start", f"--{MARK}"),
            ("start", f"--{MARK}={MARK}"),
            ("show", UNKNOWN_ID, MARK),
            ("show", UNKNOWN_ID, f"--full={MARK}"),
            ("demo", "--ending", MARK),
            ("demo", "--end", "agreed"),
            ("serve", "--timeout", MARK),
            ("serve", "--timeout", "0"),
            ("serve", "--timeout", "121"),
            ("ask", UNKNOWN_ID, "--ticket", MARK, "--model", MARK, "--timeout", MARK),
        ):
            with self.subTest(argv=argv):
                err = self.fails(*argv)
                self.assertIn("usage: pareja", err)
                self.assertIn("--help", err)
        self.assertIn("Check the value of --ending.", self.fails("demo", "--ending", MARK))
        self.assertIn("Missing ID, --ticket, --model.", self.fails("ask"))

    def test_check_names_categories_only(self) -> None:
        code, out, err = self.run_cli("check", stdin=b"Write to dev@lab.test today.")
        self.assertEqual((code, out), (1, "email\n"))
        self.assertNotIn("dev@lab.test", err)
        self.assertIn("pareja redact", err)

    def test_clean_check_promises_nothing(self) -> None:
        for raw in (b"Nothing here.", b"x" * MAX_BYTES):
            code, out, err = self.run_cli("check", stdin=raw)
            self.assertEqual((code, out), (0, ""))
            self.assertIn("not proof of safety", err)

    def test_redact_preserves_everything_else(self) -> None:
        mark = b"\xef\xbb\xbf"
        raw = mark + "Write to dev@lab.test\r\n\tMañana, no final newline".encode()
        code, out, err = self.run_cli("redact", stdin=raw)
        self.assertEqual(code, 0)
        self.assertEqual(out, "Write to [REDACTED:email]\r\n\tMañana, no final newline")
        self.assertIn("before sharing", err)
        self.assertNotIn("dev@lab.test", err)

    def test_redact_keeps_control_characters_off_the_terminal(self) -> None:
        bidi = ("\U0000202e", "\U00002066")
        for text in ("\x1b[2J", "\x9b2J", "\x07", *bidi, "over\rwrite", "end\r"):
            raw = f"{MARK} dev@lab.test {text}".encode()
            with self.subTest(text=text):
                code, out, err = self.run_cli("redact", stdin=raw, sink=Screen)
                self.assertEqual((code, out), (2, ""))
                self.assertIn("Redirect it to a file.", err)
                self.assertNotIn(MARK, err)
                code, out, _ = self.run_cli("redact", stdin=raw)
                self.assertEqual((code, out), (0, f"{MARK} [REDACTED:email] {text}"))

    def test_redact_prints_ordinary_text_on_a_terminal(self) -> None:
        raw = "Write to dev@lab.test\r\n\tMañana\n".encode()
        code, out, err = self.run_cli("redact", stdin=raw, sink=Screen)
        self.assertEqual((code, out), (0, "Write to [REDACTED:email]\r\n\tMañana\n"))
        self.assertIn("before sharing", err)

    def test_blocked_terms_come_from_the_environment(self) -> None:
        with mock.patch.dict(os.environ, {"PAREJA_BLOCKED_TERMS": f"Blue Oak\n{MARK}"}):
            raw = f"About {MARK.upper()}.".encode()
            self.assertEqual(self.run_cli("check", stdin=raw)[:2], (1, "blocked_term\n"))
            self.assertEqual(
                self.run_cli("redact", stdin=raw)[:2], (0, "About [REDACTED:blocked_term].")
            )
            err = self.fails("start", stdin=START | {"draft": f"Use {MARK}."})
            self.assertIn("Blocked draft (blocked_term)", err)

    def test_ask_records_a_local_review(self) -> None:
        at = self.ok_json("start", stdin=START)
        prompt = self.ok("prompt", at["id"]).removesuffix("\n")
        answer = json.dumps(self.reply(at, "approve"))
        argv = ("ask", at["id"], "--ticket", at["ticket"], "--model", "tiny")
        with mock.patch("pareja.ollama.review", return_value=answer) as review:
            view = self.ok_json(*argv)
        review.assert_called_once_with(prompt, "tiny", 120)
        self.assertEqual(view["verdict"], "approve")
        self.assertEqual(view["untrusted_review"]["source"], "ollama")

    def test_failed_ask_leaves_the_round_open(self) -> None:
        at = self.ok_json("start", stdin=START)
        argv = ("ask", at["id"], "--ticket", at["ticket"], "--model", "tiny", "--timeout", "5")
        failure = RuntimeError("Could not reach local Ollama.")
        with mock.patch("pareja.ollama.review", side_effect=failure) as review:
            err = self.fails(*argv)
        self.assertEqual(review.call_args.args[2], 5)
        self.assertIn("Could not reach local Ollama.", err)
        self.assertIn("pareja prompt ID", err)
        self.assertEqual(self.ok_json("show", at["id"])["status"], "awaiting_review")

    def test_serve_passes_its_options(self) -> None:
        for argv, checks, options in (
            ((), [], {"model": None, "timeout": 45}),
            (
                ("--ollama-model", "tiny", "--timeout", "7"),
                [mock.call("tiny")],
                {"model": "tiny:local", "timeout": 7},
            ),
        ):
            with (
                self.subTest(argv=argv),
                mock.patch("pareja.mcp.serve") as serve,
                mock.patch("pareja.ollama.validate_model", return_value="tiny:local") as validate,
            ):
                self.assertEqual(self.ok("serve", *argv), "")
                self.assertEqual(validate.mock_calls, checks)
                serve.assert_called_once_with(mock.ANY, **options)
                self.assertIsInstance(serve.call_args.args[0], Journal)

    def test_serve_refuses_a_bad_model_before_it_starts(self) -> None:
        failure = RuntimeError("Only local Ollama model names and tags are supported.")
        for name in (MARK, ""):
            with (
                self.subTest(name=name),
                mock.patch("pareja.mcp.serve") as serve,
                mock.patch("pareja.ollama.validate_model", side_effect=failure) as validate,
            ):
                err = self.fails("serve", "--ollama-model", name)
                self.assertIn("Only local Ollama model names", err)
                self.assertIn("ollama list", err)
                validate.assert_called_once_with(name)
                serve.assert_not_called()

    def test_unexpected_errors_and_interrupts(self) -> None:
        with mock.patch.object(service, "show", side_effect=KeyError(MARK)):
            self.assertIn("Unexpected internal error.", self.fails("show", UNKNOWN_ID))
        with mock.patch.object(service, "show", side_effect=OSError(2, MARK, MARK)):
            self.assertIn("PAREJA_HOME", self.fails("show", UNKNOWN_ID))
        with mock.patch.object(service, "show", side_effect=KeyboardInterrupt):
            self.assertEqual(self.run_cli("show", UNKNOWN_ID), (130, "", ""))

    def test_module_entry_point(self) -> None:
        done = subprocess.run(
            [sys.executable, "-m", "pareja", "--version"],
            cwd=ROOT,
            check=False,
            capture_output=True,
            timeout=60,
        )
        self.assertEqual((done.returncode, done.stderr), (0, b""))
        self.assertEqual(done.stdout, f"pareja {__version__}\n".encode())

    def test_closed_pipe_ends_quietly(self) -> None:
        for option in ("demo", "--help"):
            reader, writer = os.pipe()
            os.close(reader)
            try:
                done = subprocess.run(
                    [sys.executable, "-m", "pareja", option],
                    cwd=ROOT,
                    check=False,
                    stdin=subprocess.DEVNULL,
                    stdout=writer,
                    stderr=subprocess.PIPE,
                    timeout=60,
                )
            finally:
                os.close(writer)
            with self.subTest(option=option):
                self.assertEqual((done.returncode, done.stderr), (2, b""))


if __name__ == "__main__":
    unittest.main()
