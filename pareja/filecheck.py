"""Review one file as it is, then compare a file with the recorded approval."""

from __future__ import annotations

from . import service
from .core import MAX_DRAFT, Invalid, KeyValues, checked
from .store import Journal

BRIEF = (
    "Review this one file exactly as written. It may be source code, a diff or a specification. "
    "Look for errors, omissions and unclear statements. "
    "No other project context is supplied, so state your assumptions, "
    "and abstain if the file alone is not enough evidence."
)


def _text(raw: bytes) -> str:
    """Decode without dropping a byte order mark or translating line endings."""
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise Invalid("Input is not valid UTF-8. Save it as UTF-8 and try again.") from None
    # No privacy guard here. Verify sends nothing, and today's terms must not block a
    # comparison with an older approval. Capture and revise get the guard from service.
    return checked(text, "file", MAX_DRAFT, None)


def capture(book: Journal, raw: bytes) -> KeyValues:
    """Start a critique session whose draft is the file."""
    return service.start(book, {"brief": BRIEF, "draft": _text(raw)})


def revise(book: Journal, sid: str, raw: bytes, response: KeyValues) -> KeyValues:
    """Open a round whose draft is the file. The response has the ticket and any answers."""
    # A draft in the response would compete with the file, so refuse it here.
    service.fields(response, ("ticket",), ("answers",))
    return service.revise(book, sid, response | {"draft": _text(raw)})


def verify(book: Journal, sid: str, raw: bytes) -> KeyValues:
    """Compare the file with the last round and list every reason it is not a match."""
    text = _text(raw)
    session = book.get(sid)
    current = session["rounds"][-1]
    reasons: list[str] = []
    if session["status"] != "closed":
        reasons.append("not_closed")
    elif session["outcome"] != "agreed":
        reasons.append(session["outcome"])
    if current["review"] and current["review"]["source"] == "demo":
        reasons.append("simulated_review")
    # Strict UTF-8 decoding is one to one, so equal strings mean equal bytes.
    if text != current["draft"]:
        reasons.append("different_bytes")
    return {"id": sid, "match": not reasons, "reasons": reasons}
