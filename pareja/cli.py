"""The author's command line. Content arrives on stdin and results leave on stdout."""

from __future__ import annotations

import argparse
import errno
import io
import json
import os
import re
import stat
import sys
from collections.abc import Callable, Sequence
from contextlib import suppress
from typing import Any, NoReturn

from . import __version__, filecheck, service
from .core import MAX_BYTES, MAX_DRAFT, Invalid, KeyValues, parse
from .demo import demo
from .guard import findings, redact
from .report import markdown
from .store import Journal

Handler = Callable[[argparse.Namespace], int | None]

_WORKFLOW = """\
workflow
  pareja demo                       see a finished review, nothing is kept
  pareja start < start.json         save a draft and get an id and a ticket
  pareja prompt ID > prompt.txt     export the only text a reviewer needs
  pareja record ID < reply.json     store the reviewer's JSON reply
  pareja revise ID < revise.json    answer the concerns and get a new ticket
  pareja prompt ID > prompt2.txt    export the new draft for its own review
  pareja record ID < reply2.json    store the reply with the new ticket
  pareja close ID < close.json      record your final decision
  pareja report ID > report.md      write the full history for yourself

Content goes through stdin, so it stays out of shell history and process lists.
Run pareja start --help for a JSON example. The other JSON commands have one too.

To review one file without writing JSON, use pareja capture instead of start.
To send its next version the same way, use pareja revise with --response-file.
After you close the session, pareja verify compares a file with the recorded approval.

environment
  PAREJA_HOME             private state folder, ~/.pareja by default
  PAREJA_BLOCKED_TERMS    private terms to block, one per line

exit codes
  0 success, 1 check found a match or verify did not, 2 error, 130 interrupted
"""

# The set that core.checked refuses, plus a lone carriage return, which can hide text.
_CONTROL = re.compile(
    r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f"
    r"\U0000202a-\U0000202e\U00002066-\U00002069]|\r(?!\n)"
)

_TICKET = "0123456789abcdef01234567"
_EXAMPLES: dict[str, KeyValues] = {
    "start": {
        "brief": "Return the mean of a list of numbers.",
        "draft": "return sum(xs) / len(xs)",
        "mode": "critique",
        "max_rounds": 3,
    },
    "record": {
        "ticket": _TICKET,
        "verdict": "changes",
        "summary": "The formula is right for lists with at least one number.",
        "concerns": ["An empty list divides by zero."],
    },
    "revise": {
        "ticket": _TICKET,
        "draft": "return sum(xs) / len(xs) if xs else None",
        "answers": [{"action": "accept", "reason": "Return None for an empty list."}],
    },
    "close": {
        "ticket": _TICKET,
        "expected_status": "reviewed",
        "decision": "Use this version and document the empty case.",
        "answers": [{"action": "defer", "reason": "No caller passes an empty list yet."}],
    },
}


class _Parser(argparse.ArgumentParser):
    """An argument parser that never repeats what the user typed."""

    def __init__(self, **options: Any) -> None:
        super().__init__(
            allow_abbrev=False,
            formatter_class=argparse.RawDescriptionHelpFormatter,
            **options,
        )

    def error(self, message: str) -> NoReturn:
        # argparse quotes bad values, and one of them could be a pasted secret.
        # Only argument names, which come from this file, are safe to keep.
        missing = "the following arguments are required: "
        if message.startswith(missing):
            text = f"Missing {message.removeprefix(missing)}."
        elif message.startswith("argument "):
            name = message.removeprefix("argument ").partition(":")[0]
            text = f"Check the value of {name}."
        else:
            text = "Unknown option or extra argument."
        self.print_usage(sys.stderr)
        self.exit(2, f"pareja: {text}\nRun {self.prog} --help for usage.\n")

    def exit(self, status: int = 0, message: str | None = None) -> NoReturn:
        _emit("")  # Help and version text may still be buffered for a closed pipe.
        super().exit(status, message)


def main(argv: Sequence[str] | None = None) -> int:
    """Run one command and return its exit code."""
    hint = ""
    try:
        _use_utf8()
        args = _parser().parse_args(argv)
        hint = args.hint
        return args.run(args) or 0
    except BrokenPipeError:
        # Not zero, so a check with a lost result never looks clean.
        _abandon_stdout()
        return 2
    except KeyboardInterrupt:
        return 130
    except Exception as error:  # noqa: BLE001 - never echo internals across this boundary
        _note(f"pareja: {service.problem(error)}")
        if hint and type(error) in (Invalid, RuntimeError):
            _note(hint)
        return 2


def _use_utf8() -> None:
    """Avoid Windows code pages, and newline translation that would alter redacted text."""
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace", newline="\n")


def _read_bytes(limit: int = MAX_BYTES) -> bytes:
    if sys.stdin.isatty():
        _note(
            "Paste the input and finish with Ctrl-D (Ctrl-Z then Enter on Windows), "
            "or redirect a file."
        )
    try:
        raw = sys.stdin.buffer.read(limit + 1)
    except OSError:
        raise Invalid("Cannot read standard input. Redirect a file or pipe text.") from None
    if len(raw) > limit:
        raise Invalid(f"Input exceeds {limit // 1024} KiB. Shorten it and try again.")
    return raw


def _read() -> str:
    try:
        return _read_bytes().decode("utf-8-sig")
    except UnicodeDecodeError:
        raise Invalid("Input is not valid UTF-8. Save it as UTF-8 and try again.") from None


def _read_response(path: str) -> str:
    """Read the response file the user named, without ever waiting on a FIFO or device."""

    def opener(name: str, flags: int) -> int:
        # The file could be replaced by a FIFO after the first check.
        return os.open(name, flags | getattr(os, "O_NONBLOCK", 0))

    raw = None
    with suppress(OSError, ValueError):
        if stat.S_ISREG(os.stat(path).st_mode):
            with open(path, "rb", opener=opener) as file:
                if stat.S_ISREG(os.fstat(file.fileno()).st_mode):
                    raw = file.read(MAX_BYTES + 1)
    if raw is None:
        raise Invalid("Cannot read the response file. Check that it is a regular, readable file.")
    if len(raw) > MAX_BYTES:
        raise Invalid(f"The response file exceeds {MAX_BYTES // 1024} KiB. Shorten it.")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise Invalid("The response file is not valid UTF-8. Save it as UTF-8.") from None


def _emit(text: str) -> None:
    """Write and flush now, while a failure can still be handled."""
    try:
        sys.stdout.write(text)
        sys.stdout.flush()
    except BrokenPipeError:
        raise
    except OSError as error:
        if error.errno == errno.EINVAL:  # Windows reports some closed pipes this way.
            raise BrokenPipeError from None
        _abandon_stdout()
        raise Invalid("Cannot write the output. Check its destination.") from None


def _emit_json(data: KeyValues) -> None:
    _emit(json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def _abandon_stdout() -> None:
    """Send leftovers to the null device so the flush at shutdown stays silent."""
    with suppress(OSError, ValueError):
        target = sys.stdout.fileno()
        os.dup2(os.open(os.devnull, os.O_WRONLY), target)


def _note(text: str) -> None:
    """Talk to the person. A lost note must not change the result."""
    if sys.stderr:
        with suppress(OSError):
            print(text, file=sys.stderr)


def _demo(args: argparse.Namespace) -> None:
    _emit(markdown(demo(args.ending)))


def _start(_: argparse.Namespace) -> None:
    _emit_json(service.start(service.journal(), parse(_read())))


def _capture(_: argparse.Namespace) -> None:
    _emit_json(filecheck.capture(service.journal(), _read_bytes(MAX_DRAFT)))


def _verify(args: argparse.Namespace) -> int:
    result = filecheck.verify(service.journal(), args.id, _read_bytes(MAX_DRAFT))
    _emit_json(result)
    return 0 if result["match"] else 1


def _advance(operation: Callable[[Journal, str, Any], KeyValues]) -> Handler:
    """Build the handler shared by record, revise and close."""
    return lambda args: _emit_json(operation(service.journal(), args.id, parse(_read())))


def _revise(args: argparse.Namespace) -> None:
    if args.response_file is None:
        _advance(service.revise)(args)
        return
    response = parse(_read_response(args.response_file))
    _emit_json(filecheck.revise(service.journal(), args.id, _read_bytes(MAX_DRAFT), response))


def _prompt(args: argparse.Namespace) -> None:
    prompt = service.journal().prompt(args.id)
    _emit(prompt + ("\n" if len(prompt.encode("utf-8")) < MAX_BYTES else ""))


def _show(args: argparse.Namespace) -> None:
    book = service.journal()
    _emit_json(book.get(args.id) if args.full else service.show(book, args.id))


def _report(args: argparse.Namespace) -> None:
    _emit(markdown(service.journal().get(args.id)))


def _ask(args: argparse.Namespace) -> None:
    _emit_json(
        service.ask(service.journal(), args.id, args.ticket, model=args.model, timeout=args.timeout)
    )


def _check(_: argparse.Namespace) -> int:
    hits = findings(_read(), service.blocked_terms())
    _emit("".join(f"{hit}\n" for hit in hits))
    if hits:
        _note("Possible private data found. Edit the text or try pareja redact.")
        return 1
    _note("No match found. That is not proof of safety, so read the text before sharing.")
    return 0


def _redact(_: argparse.Namespace) -> None:
    text = redact(_read(), service.blocked_terms())
    # Text from elsewhere could drive the terminal. A file or a pipe gets it unchanged.
    if sys.stdout.isatty() and _CONTROL.search(text):
        raise Invalid("The result has terminal control characters. Redirect it to a file.")
    _emit(text)
    _note("Read the result before sharing it. Redaction can miss private data.")


def _serve(args: argparse.Namespace) -> None:
    from .mcp import serve

    model = args.ollama_model
    if model is not None:
        from .ollama import validate_model

        model = validate_model(model)
    serve(service.journal(), model=model, timeout=args.timeout)


def _epilog(name: str, note: str) -> str:
    target = name if name == "start" else f"{name} ID"
    example = json.dumps(_EXAMPLES[name], ensure_ascii=False, indent=2)
    return (
        f"{note}\n\nusage with a file\n  pareja {target} < {name}.json\n\n"
        f"example JSON\n{example}\n\n"
        "Content goes through stdin, so it stays out of shell history and process lists."
    )


def _parser() -> _Parser:
    parser = _Parser(
        prog="pareja",
        description="Record a second opinion on a specific version of a proposal.",
        epilog=_WORKFLOW,
    )
    parser.add_argument("--version", action="version", version=f"pareja {__version__}")
    parser.set_defaults(run=lambda _: _emit(parser.format_help()), hint="")
    commands = parser.add_subparsers(title="commands", metavar="COMMAND")

    def add(
        name: str,
        run: Handler,
        about: str,
        *,
        needs_id: bool = True,
        epilog: str | None = None,
        hint: str = "",
    ) -> _Parser:
        command = commands.add_parser(name, help=about, description=about, epilog=epilog)
        command.set_defaults(run=run, hint=hint)
        if needs_id:
            command.add_argument("id", metavar="ID", help="session id printed by pareja start")
        return command

    def seconds(command: _Parser, default: int, limit: int) -> None:
        command.add_argument(
            "--timeout",
            type=int,
            choices=range(1, limit + 1),
            default=default,
            metavar="SECONDS",
            help=f"whole seconds from 1 to {limit}, default {default}",
        )

    find_id = "Use the 24-character id printed by pareja start."
    command = add("demo", _demo, "Print a sample report made offline.", needs_id=False)
    command.add_argument(
        "--ending",
        choices=("agreed", "lead_decision", "unreviewed"),
        default="agreed",
        help="how the sample session ends, default agreed",
    )
    add(
        "start",
        _start,
        "Save a brief and a draft, then wait for a review.",
        needs_id=False,
        epilog=_epilog(
            "start",
            "Mode critique is the default and shows the draft to the reviewer.\n"
            "Mode blind asks for an independent proposal first and needs at least two rounds.\n"
            "Both mode and max_rounds (1 to 5, default 3) are optional.",
        ),
        hint="Run pareja start --help for the JSON shape.",
    )
    add(
        "prompt",
        _prompt,
        "Print the exact text to give to a reviewer.",
        hint="Run pareja show ID for the next step.",
    )
    for name, run, about, note in (
        (
            "record",
            _advance(service.record),
            "Store the reviewer's JSON reply.",
            (
                "Paste only the JSON object, without Markdown fences or commentary.\n"
                "A critique round takes approve, changes or abstain. A blind round takes\n"
                "alternative or abstain. Only changes takes concerns."
            ),
        ),
        (
            "revise",
            _revise,
            "Answer the concerns and open a round for a new draft.",
            (
                "Send one answer per concern in the same order, with accept or reject.\n"
                "Leave answers out when the review has no concerns.\n\n"
                "usage with a file as the new draft\n"
                "  pareja revise ID --response-file response.json < FILE\n\n"
                "The draft is FILE exactly as it is, under the same rules as pareja capture.\n"
                "In response.json put only ticket and answers, as in the example but without draft."
            ),
        ),
        (
            "close",
            _advance(service.close),
            "Record the final decision.",
            (
                "Send one answer per concern in the same order, with accept, reject or defer.\n"
                "Leave answers out when the round has no concerns.\n"
                "Every revise issues a new ticket, so use the one from the latest round.\n\n"
                "expected_status is optional but strongly recommended. Copy the status you saw in\n"
                "pareja show ID, reviewed or awaiting_review. Close then fails if it has changed.\n"
                "Without it, close applies to the latest saved state."
            ),
        ),
    ):
        command = add(
            name,
            run,
            about,
            epilog=_epilog(name, note),
            hint=f"Run pareja {name} --help for the JSON shape "
            "or pareja show ID for the current ticket and status.",
        )
        if name == "revise":
            command.add_argument(
                "--response-file",
                metavar="FILE",
                help="JSON file with the ticket and answers, so stdin can be the draft itself",
            )
    command = add("show", _show, "Print the current round and its next step.", hint=find_id)
    command.add_argument("--full", action="store_true", help="print the complete private session")
    add("report", _report, "Print the full history as Markdown.", hint=find_id)

    add(
        "capture",
        _capture,
        "Start a review of one file, exactly as it is.",
        needs_id=False,
        epilog="usage with a file\n  pareja capture < FILE\n\n"
        "The file must be UTF-8 text of at most 32 KiB. A byte order mark and line endings\n"
        "are kept. Text that matches the privacy guard is refused.\n\n"
        "The reviewer sees the file and a general brief. To write your own brief, use\n"
        "pareja start.",
        hint="Run pareja capture --help for the input rules.",
    )
    add(
        "verify",
        _verify,
        "Compare a file with the approval recorded in a session.",
        epilog="usage with a file\n  pareja verify ID < FILE\n\n"
        "reasons for no match\n"
        "  not_closed         the session is still open\n"
        "  unreviewed         it closed with no review of the draft, or an abstention\n"
        "  lead_decision      it closed although the last review asked for changes\n"
        "  simulated_review   the last review came from the demo\n"
        "  different_bytes    the file differs from the last draft\n\n"
        "exit codes\n"
        "  0 match, 1 no match, 2 error\n\n"
        "A match compares bytes with a recorded approval. Manual reviews are self-reported.\n"
        "A match is not proof that the file is correct or safe.",
        hint="Run pareja verify --help for usage or pareja show ID for the saved session.",
    )

    command = add(
        "ask",
        _ask,
        "Ask a local Ollama model for this review.",
        epilog="Contacts only Ollama on this machine, and only when you run this command.",
        hint="Check the ticket with pareja show ID and the model with ollama list. "
        "For a manual review use pareja prompt ID.",
    )
    command.add_argument("--ticket", required=True, help="ticket of the current round")
    command.add_argument("--model", required=True, help="name of an installed local model")
    seconds(command, default=120, limit=600)

    add(
        "check",
        _check,
        "List the kinds of private data found in text from stdin.",
        needs_id=False,
        epilog="Prints category names only. Exits with 1 when something matches.\n\n"
        "example\n  pareja check < prompt.txt",
    )
    add(
        "redact",
        _redact,
        "Mask private data in text from stdin.",
        needs_id=False,
        epilog="Refuses to print terminal control characters on a screen. Files and pipes keep\n"
        "them.\n\nexample\n  pareja redact < notes.txt > redacted.txt",
    )
    command = add(
        "serve",
        _serve,
        "Run the MCP server on stdin and stdout.",
        needs_id=False,
        epilog="An MCP client normally starts this command.",
        hint="If you passed --ollama-model, check the name with ollama list.",
    )
    command.add_argument(
        "--ollama-model", metavar="MODEL", help="allow reviews by this local model, off by default"
    )
    seconds(command, default=45, limit=120)
    return parser
