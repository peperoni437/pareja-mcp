"""A small SQLite journal. Read, validate and append under the same writer lock."""

from __future__ import annotations

import json
import os
import sqlite3
import stat
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from . import core
from .core import Invalid, KeyValues

_SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
  session TEXT NOT NULL,
  seq INTEGER NOT NULL,
  kind TEXT NOT NULL CHECK (kind IN ('start','review','revise','close')),
  payload TEXT NOT NULL,
  PRIMARY KEY (session, seq)
) WITHOUT ROWID;
CREATE TRIGGER IF NOT EXISTS prevent_update BEFORE UPDATE ON events
BEGIN SELECT RAISE(ABORT, 'append only'); END;
CREATE TRIGGER IF NOT EXISTS prevent_delete BEFORE DELETE ON events
BEGIN SELECT RAISE(ABORT, 'append only'); END;
"""


def _private_db(home: Path) -> Path:
    home.mkdir(mode=0o700, parents=True, exist_ok=True)
    file = home / "reviews.sqlite3"
    _check(home, True)
    try:
        fd = os.open(file, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        pass
    else:
        os.close(fd)
    _check(file, False)
    return file


def _check(path: Path, folder: bool) -> None:
    meta = path.lstat()
    want = stat.S_ISDIR if folder else stat.S_ISREG
    if not want(meta.st_mode) or (not folder and meta.st_nlink != 1):
        raise Invalid("Choose a private state directory without links.")
    if os.name == "posix" and (meta.st_uid != os.getuid() or meta.st_mode & 0o077):
        raise Invalid("Use an owner-only state directory (0700) and database (0600).")


class Journal:
    """One local journal per trusted user. Never send its path to a reviewer."""

    def __init__(self, home: Path | str | None = None, *, blocked_terms: tuple[str, ...] = ()):
        self.home = (
            Path(
                home if home is not None else (os.getenv("PAREJA_HOME") or Path.home() / ".pareja")
            )
            .expanduser()
            .absolute()
        )
        if isinstance(blocked_terms, str):
            raise Invalid("Provide a sequence of terms, not one string.")
        self.terms = tuple(blocked_terms)
        if not all(isinstance(t, str) for t in self.terms):
            raise Invalid("Blocked terms must be strings.")

    @contextmanager
    def _db(self, write: bool = False, *, create: bool = False) -> Iterator[sqlite3.Connection]:
        try:
            if create:
                file = _private_db(self.home)
            else:
                file = self.home / "reviews.sqlite3"
                if not file.exists():
                    raise Invalid("Session not found. Check the ID and state directory.")
                _check(self.home, True)
                _check(file, False)
            db = sqlite3.connect(
                file.as_uri() + "?mode=rw", uri=True, timeout=5.0, isolation_level=None
            )
            try:
                db.execute("PRAGMA trusted_schema = OFF")
                if create:
                    db.executescript(_SCHEMA)
                db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
                yield db
                db.commit()
            finally:
                db.close()  # Rolls back an unfinished transaction, even on KeyboardInterrupt.
        except (sqlite3.Error, OSError) as exc:
            if isinstance(exc, sqlite3.OperationalError) and (
                "locked" in str(exc) or "busy" in str(exc)
            ):
                raise Invalid("Journal busy. Read the session before retrying.") from None
            raise Invalid(
                "Cannot access the journal. Check storage, file permissions and database integrity."
            ) from None

    @staticmethod
    def _load(db: sqlite3.Connection, sid: str) -> tuple[KeyValues, int]:
        # Validate structure on replay. A stricter new guard must not make
        # old decisions unreadable. Outbound prompts are checked separately.
        rows = db.execute(
            "SELECT seq,kind,payload FROM events WHERE session=? ORDER BY seq", (sid,)
        )
        result = None
        count = 0
        for seq, kind, payload in rows:
            if seq != count:
                raise Invalid("Incomplete session journal.")
            try:
                if not isinstance(payload, str):
                    raise Invalid("Invalid event payload.")
                event = core.parse(payload)
                if result is None:
                    if kind != "start":
                        raise Invalid("Missing first event.")
                    result = core.new_session(sid, event, None)
                else:
                    core.apply(result, kind, event, None)
            except Invalid:
                raise Invalid(
                    "Invalid journal event. Check the saved session and restore a backup if available."
                ) from None
            count += 1
        if result is None:
            raise Invalid("Session not found. Check the ID and state directory.")
        return result, count

    @staticmethod
    def _append(db: sqlite3.Connection, sid: str, seq: int, kind: str, event: KeyValues) -> None:
        payload = json.dumps(event, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
        if len(payload.encode("utf-8")) > core.MAX_BYTES:
            raise Invalid("Event exceeds 128 KiB.")
        db.execute("INSERT INTO events VALUES(?,?,?,?)", (sid, seq, kind, payload))

    def start(
        self, brief: str, draft: str, *, mode: str = "critique", max_rounds: int = 3
    ) -> KeyValues:
        sid = core.token()
        event = {
            "ticket": core.token(),
            "brief": brief,
            "draft": draft,
            "mode": mode,
            "max_rounds": max_rounds,
        }
        session = core.new_session(sid, event, self.terms)
        core.prompt(session, self.terms)
        with self._db(True, create=True) as db:
            self._append(db, sid, 0, "start", event)
        return session

    def get(self, sid: str) -> KeyValues:
        core.identifier(sid)
        with self._db() as db:
            return self._load(db, sid)[0]

    def _change(
        self,
        sid: str,
        kind: str,
        event: KeyValues,
        *,
        expected_status: str | None = None,
    ) -> KeyValues:
        core.identifier(sid)
        with self._db(True) as db:
            state, n = self._load(db, sid)
            if expected_status is not None and expected_status != state["status"]:
                raise Invalid("Review status changed. Read the current session before closing.")
            core.apply(state, kind, event, self.terms)
            if kind == "revise":
                core.prompt(state, self.terms)
            self._append(db, sid, n, kind, event)
            return state

    def prompt(self, sid: str) -> str:
        return core.prompt(self.get(sid), self.terms)

    def record(self, sid: str, reply: KeyValues, *, source: str = "manual") -> KeyValues:
        """Record a supplied reply. Only ask() can label a local model response."""
        core.choice(source, "manual", "demo")
        return self._record(sid, reply, source)

    def _record(self, sid: str, reply: KeyValues, source: str) -> KeyValues:
        core.keys(reply, "ticket", "summary", "verdict", "concerns")
        parsed = dict(reply)
        ticket = parsed.pop("ticket")
        return self._change(
            sid, "review", {"ticket": ticket, "review": dict(parsed, source=source)}
        )

    def revise(
        self,
        sid: str,
        ticket: str,
        draft: str,
        *,
        answers: list[KeyValues] | None = None,
    ) -> KeyValues:
        return self._change(
            sid,
            "revise",
            {
                "ticket": ticket,
                "next_ticket": core.token(),
                "draft": draft,
                "answers": [] if answers is None else answers,
            },
        )

    def close(
        self,
        sid: str,
        ticket: str,
        decision: str,
        *,
        answers: list[KeyValues] | None = None,
        expected_status: str | None = None,
    ) -> KeyValues:
        return self._change(
            sid,
            "close",
            {
                "ticket": ticket,
                "decision": decision,
                "answers": [] if answers is None else answers,
            },
            expected_status=expected_status,
        )

    def ask(self, sid: str, ticket: str, *, model: str, timeout: int = 120) -> KeyValues:
        """Contact only the explicitly selected local Ollama. Network I/O is outside the lock."""
        from .ollama import review

        state = self.get(sid)
        if core.identifier(ticket) != state["rounds"][-1]["ticket"]:
            raise Invalid("Stale ticket. Check the current round.")
        result = core.parse(review(core.prompt(state, self.terms), model, timeout))
        if result.get("ticket") != ticket:
            raise Invalid("The local reviewer returned a mismatched ticket.")
        return self._record(sid, result, source="ollama")
