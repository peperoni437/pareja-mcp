"""Local CommonMark report for a session's author. Never use as a blind prompt."""

from __future__ import annotations

import difflib
import hashlib
import re
import unicodedata
from collections import Counter

__all__ = ["markdown"]

_STATUS = {
    "awaiting_review": "Waiting for review",
    "reviewed": "Review received",
    "closed": "Closed",
}
_OUTCOME = {
    None: "Pending",
    "agreed": "Agreed",
    "lead_decision": "Lead decision",
    "unreviewed": "Unreviewed",
}
_MODE = {"blind": "Blind first round", "critique": "Critique"}
_PHASE = {"blind": "Blind proposal", "critique": "Critique"}
_SOURCE = {"manual": "Manual entry", "ollama": "Ollama", "demo": "Demo (simulated)"}
_VERDICT = {
    "approve": "Approved",
    "changes": "Changes requested",
    "alternative": "Alternative proposed",
    "abstain": "Abstained",
}
_ACTION = {"accept": "Accepted", "reject": "Rejected", "defer": "Deferred"}


def _label(labels: dict, key: str | None) -> str:
    if (key is not None and not isinstance(key, str)) or key not in labels:
        raise ValueError("Invalid report label")
    return labels[key]


def _visible(char: str) -> str:
    # Keep ordinary line breaks, tabs and joining characters used in words and emoji.
    if char in "\n\t\u200c\u200d":
        return char
    if unicodedata.category(char) in {"Cc", "Cf", "Cs", "Zl", "Zp"}:
        return char.encode("unicode_escape").decode("ascii")
    return char


def _block(value: str, language: str = "text") -> str:
    """Keep arbitrary input inside a literal block, including embedded fences."""
    text = "".join(map(_visible, value))
    note = "" if text == value else "\n\n*Control or invalid characters are shown as escapes.*"
    fence = "~~~"
    if fence in text:
        # Pick the shorter safe fence, even for long sequences of one character.
        fences = []
        for marker in ("~", "`"):
            longest = max((len(run[0]) for run in re.finditer(marker + "+", text)), default=0)
            fences.append((max(3, longest + 1), marker))
        size, marker = min(fences)
        # Some CommonMark readers truncate fence lengths to a byte. A long
        # closing run can then terminate a larger block and activate links.
        if size > 32:
            literal = "    " + text.replace("\n", "\n    ")
            return literal + note
        fence = marker * size
    return f"{fence}{language}\n{text}\n{fence}{note}"


def _draft(text: str) -> str:
    try:
        raw = text.encode("utf-8")
    except UnicodeEncodeError:
        details = "Invalid Unicode. No UTF-8 digest available."
    else:
        digest = hashlib.sha256(raw).hexdigest()
        details = f"{len(raw):,} UTF-8 bytes · SHA-256 `{digest}`"
    return f"{_block(text)}\n\n{details}"


def _lines(text: str) -> list[str]:
    # Split only on LF. A pasted terminal control or a Unicode separator
    # must not produce a misleading missing-newline marker inside a draft.
    *lines, last = text.split("\n")
    return [s + "\n" for s in lines] + ([last] if last else [])


def _changes(before: str, after: str, number: int) -> str:
    if before == after:
        return "The draft is unchanged."
    # Bound input size as well as line pairs. SequenceMatcher can be quadratic
    # even with short lines. Both drafts remain available without a diff.
    omitted = "Diff omitted for size. Both drafts are included in this report."
    if len(before) + len(after) > 24_000:
        return omitted
    old = _lines(before)
    new = _lines(after)
    if len(old) * len(new) > 160_000 or len(old) + len(new) > 2_000:
        return omitted
    lines = difflib.unified_diff(old, new, f"round-{number - 1}", f"round-{number}", n=2)
    rendered: list[str] = []
    for line in lines:
        if len(rendered) >= 160:
            return omitted
        if line.endswith("\n"):
            rendered.append(line[:-1])
        else:
            rendered.extend([line, r"\ No newline at end of file"])
    return _block("\n".join(rendered), "diff")


def _review(review: dict | None, answers: list[dict]) -> list[str]:
    if review is None:
        if answers:
            raise ValueError("Answers require a review")
        return ["No review recorded for this round."]
    concerns = review["concerns"]
    if len(answers) > len(concerns):
        raise ValueError("More answers than concerns")
    source = _label(_SOURCE, review["source"])
    verdict = _label(_VERDICT, review["verdict"])
    parts = [f"**{verdict}** · {source}", _block(review["summary"])]
    if not concerns:
        parts.append("No concerns recorded.")
    for index, concern in enumerate(concerns):
        parts.extend([f"**Concern {index + 1}**", _block(concern)])
        if index < len(answers):
            answer = answers[index]
            action = _label(_ACTION, answer["action"])
            parts.extend([f"**{action}**", _block(answer["reason"])])
        else:
            parts.append("**Unanswered**")
    return parts


def markdown(session: dict) -> str:
    """Render a trusted session structure with untrusted free-text fields."""
    rounds = session["rounds"]
    limit = session["max_rounds"]
    session_id = session["id"]
    if not rounds or type(limit) is not int or len(rounds) > limit:
        raise ValueError("Invalid round count")
    if not isinstance(session_id, str) or not re.fullmatch(r"[a-fA-F0-9]+", session_id):
        raise ValueError("Invalid session ID")
    status = _label(_STATUS, session["status"])
    closed = session["status"] == "closed"
    outcome = _label(_OUTCOME, session["outcome"] if closed else None)
    mode = _label(_MODE, session["mode"])
    actions = Counter(a["action"] for item in rounds for a in item["answers"])
    total = sum(len(item["review"]["concerns"]) for item in rounds if item["review"])
    counts = ", ".join(f"{actions[key]} {label.lower()}" for key, label in _ACTION.items())
    counts += f", {total - sum(actions.values())} unanswered"
    parts = [
        "# Pareja review",
        "> Author's copy. Includes all drafts and responses. Keep it out of blind reviews.",
        (
            f"- **Session** `{session_id}`\n"
            f"- **Status** {status}\n"
            f"- **Outcome** {outcome}\n"
            f"- **Mode** {mode}\n"
            f"- **Rounds** {len(rounds)} of {limit}\n"
            f"- **Concerns** {counts}"
        ),
    ]
    if any(item["review"] and item["review"]["source"] == "demo" for item in rounds):
        parts.append("**Demo data** · This session includes a simulated review.")
    parts.extend(
        [
            "## Brief",
            _block(session["brief"]),
            "## Decision",
            _block(session["decision"]) if session["decision"] else "No decision recorded.",
            "## Final draft" if closed else "## Current draft",
            _draft(rounds[-1]["draft"]),
            "## Review history",
        ]
    )
    for number, item in enumerate(rounds, 1):
        phase = _label(_PHASE, item["phase"])
        parts.append(f"### Round {number} · {phase}")
        if item["phase"] == "blind":
            parts.append("The blind prompt excludes the lead's draft.")
        if number < len(rounds):
            parts.extend(["**Draft for this round**", _draft(item["draft"])])
        else:
            parts.append("The latest draft appears above the review history.")
        if number > 1:
            previous = rounds[number - 2]["draft"]
            parts.extend(
                [
                    f"**Changes from round {number - 1}**",
                    _changes(previous, item["draft"], number),
                ]
            )
        parts.extend(_review(item["review"], item["answers"]))
    return "\n\n".join(parts) + "\n"
