"""One local entry point for the ZIP CLI and the unpacked Claude Code plugin."""

import os
import stat
import sys
import tempfile
from pathlib import Path

PREFIX = "pareja-author-"
MARKER = ".pareja-author"
USAGE = """Pareja 0.1.0 • author session for macOS and Linux
  init            Create a private temporary directory and print its absolute path.
  demo            See a local, scripted review. No setup required.
  check, redact   Inspect or mask text on stdin. No setup required.
  --version       Show the upstream version.

Set PAREJA_HOME to the exact path printed by init before using these commands:
  start, capture, prompt, record, show, revise, close, verify, report, serve

Run a command with --help for its options. Network adapters are disabled here.
Give a separate reviewer only the prompt, never this server or the journal.
"""


def allowed(path):
    return (
        path.is_absolute()
        and ".pareja" not in {part.casefold() for part in path.parts}
        and all(ch.isprintable() for ch in str(path))
    )


def marker_bytes(info):
    # Prevent an unrelated folder or copied marker from selecting a different journal.
    # This is an intent check, not authentication against another process of this user.
    return f"pareja-author-v1 {info.st_dev} {info.st_ino}\n".encode("ascii")


def create():
    base = Path(os.environ.get("TMPDIR") or "/tmp").resolve(strict=True)
    if not allowed(base):
        raise ValueError
    home = Path(tempfile.mkdtemp(prefix=PREFIX, dir=base))
    marker = home / MARKER
    with os.fdopen(os.open(marker, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb") as file:
        file.write(marker_bytes(home.stat()))
    print(home)


def session_ready():
    raw = os.getenv("PAREJA_HOME", "")
    home = Path(raw)
    if not allowed(home) or not home.name.startswith(PREFIX):
        return False
    if str(home.resolve(strict=True)) != raw or home == Path.home().resolve():
        return False
    folder = home.lstat()
    if not stat.S_ISDIR(folder.st_mode) or folder.st_uid != os.getuid() or folder.st_mode & 0o077:
        return False
    marker = home / MARKER
    info = marker.lstat()
    expected = marker_bytes(folder)
    return (
        stat.S_ISREG(info.st_mode)
        and info.st_uid == os.getuid()
        and not info.st_mode & 0o077
        and info.st_nlink == 1
        and info.st_size == len(expected)
        and marker.read_bytes() == expected
    )


def stop(message):
    print("pareja: " + message, file=sys.stderr)
    return 2


def main(args):
    if sys.version_info < (3, 10):  # noqa: UP036 - users run this ZIP with their own interpreter.
        return stop("Use Python 3.10 or later.")
    if not args or args in (["--help"], ["-h"]):
        print(USAGE, end="")
        return 0
    command = args[0]
    if command in {"init", "serve"} and args[1:] in (["--help"], ["-h"]):
        print(USAGE, end="")
        return 0
    if command == "serve" and len(args) != 1:
        return stop("This bundle serves only the five local author tools. Use serve without flags.")
    if command == "ask":
        return stop("Model adapters are disabled. Use prompt and record with a separate reviewer.")
    stateful = {
        "start",
        "capture",
        "prompt",
        "record",
        "show",
        "revise",
        "close",
        "verify",
        "report",
        "serve",
    }
    if command not in stateful | {"init", "demo", "check", "redact", "--version"}:
        return stop("Unknown command. Run with --help.")
    try:
        if command == "init":
            if len(args) != 1 or os.name != "posix":
                return stop("Run init without arguments on macOS or Linux.")
            create()
            return 0
        if (
            command in stateful
            and args[1:] not in (["--help"], ["-h"])
            and (os.name != "posix" or not session_ready())
        ):
            return stop("Set PAREJA_HOME to the private directory printed by this ZIP's init.")
    except (OSError, ValueError, RuntimeError):
        return stop("Check the private directory. Set PAREJA_HOME to the exact output of init.")

    # Isolated Python deliberately omits the script directory when Claude unpacks this ZIP.
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from pareja.cli import main as cli

    return cli(args)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
