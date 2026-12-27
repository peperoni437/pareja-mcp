"""An offline example. All reviewer messages are fixed fixtures."""

import tempfile
from pathlib import Path

from .core import KeyValues
from .store import Journal

BRIEF = (
    "Turn on preview only when PREVIEW contains the word true, "
    "ignoring case and surrounding whitespace. Everything else stays off."
)
V1 = """raw = os.getenv('PREVIEW', 'false')
enabled = bool(raw)"""
V2 = V1.replace("bool(raw)", 'raw.strip().lower() == "true"')
V3 = V2.replace(".lower()", ".casefold()")


def demo(ending: str = "agreed") -> KeyValues:
    if ending not in ("agreed", "lead_decision", "unreviewed"):
        raise ValueError("Invalid demo ending.")
    with tempfile.TemporaryDirectory() as root:
        book = Journal(Path(root) / "demo")
        s = book.start(BRIEF, V1, mode="blind", max_rounds=4)
        sid = s["id"]

        def ticket() -> str:
            return s["rounds"][-1]["ticket"]

        def record(verdict: str, summary: str, *concerns: str) -> KeyValues:
            return book.record(
                sid,
                {
                    "ticket": ticket(),
                    "verdict": verdict,
                    "summary": summary,
                    "concerns": list(concerns),
                },
                source="demo",
            )

        s = record("alternative", 'Default to off. Trim, lowercase and compare with "true".')
        s = book.revise(sid, ticket(), V1)
        s = record(
            "changes",
            "The environment supplies strings, even for boolean flags.",
            'bool("false") is True because the string is not empty. Even an unset flag turns preview on.',
        )
        if ending == "lead_decision":
            return book.close(
                sid,
                ticket(),
                "Keep this draft only as a regression example. Do not deploy it.",
                answers=[
                    {
                        "action": "defer",
                        "reason": "Reproduce the unexpected behavior first.",
                    }
                ],
            )
        s = book.revise(
            sid,
            ticket(),
            V2,
            answers=[
                {
                    "action": "accept",
                    "reason": "Compare the normalized string to the one allowed value.",
                }
            ],
        )
        s = record(
            "approve",
            'The normalized comparison returns False for "false" and True for " TRUE ".',
        )
        if ending == "unreviewed":
            s = book.revise(sid, ticket(), V3)
            return book.close(
                sid,
                ticket(),
                "Changed lower() to casefold() after review. Ask again before shipping.",
            )
        return book.close(
            sid,
            ticket(),
            "Use the reviewed comparison. Keep tests for missing, false and padded true values.",
        )
