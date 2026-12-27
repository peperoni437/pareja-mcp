"""Local, best-effort checks on plain text. No logging, I/O or external services."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Iterator, Sequence

__all__ = ["findings", "redact"]

_CATEGORIES = ("email", "secret", "iban", "spanish_id", "spanish_phone", "blocked_term")
_Span = tuple[int, int, str]


def _fold(text: str) -> tuple[str, Sequence[int]]:
    """Keep offsets into *original* text, even when a character expands or vanishes."""
    if not isinstance(text, str):
        raise TypeError("expected text")
    if text.isascii():
        return text.lower(), range(len(text))
    chars: list[str] = []
    offsets: list[int] = []
    for i, char in enumerate(text):
        if unicodedata.category(char) == "Cf":  # e.g. zero-width spaces
            continue
        # Per-character decomposition also handles compatibility forms such as Ａ.
        folded = unicodedata.normalize("NFKD", char).casefold()
        if folded.isdecimal() and len(folded) == 1:
            folded = str(unicodedata.decimal(folded))
        chars.append(folded)
        offsets.extend([i] * len(folded))
    return "".join(chars), offsets


# The leading assertion matters. Retrying an unbounded local part at every
# position in a long identifier with no @ would take quadratic time.
_LOCAL = r"[\w\u0300-\u036f.+%'-]"
_MAIL = re.compile(rf"(?<!{_LOCAL}){_LOCAL}+@(?P<host>[\w\u0300-\u036f.-]+)")
_EXAMPLES = ("example.com", "example.org", "example.net", "invalid")
_GIT_PATH = re.compile(r":[\w.-]+/")
_URL_LOGIN = re.compile(r"://[^/@:\s]*:$")


def _emails(text: str) -> Iterator[_Span]:
    for match in _MAIL.finditer(text):
        host = match["host"].rstrip(".")
        # Skip package coordinates like project@1.2.3 and local host names.
        suffix = host.rsplit(".", 1)[-1]
        if "." not in host or len(suffix) < 2 or not any(c.isalpha() for c in suffix):
            continue
        if any(host == name or host.endswith("." + name) for name in _EXAMPLES):
            continue
        start = match.start()
        end = match.start("host") + len(host)
        if text.startswith("'", start):
            start += 1
        if start >= match.start("host") - 1:
            continue
        prefix = text[max(0, start - 256) : start]
        if _URL_LOGIN.search(prefix):
            continue  # URL credentials are handled separately, preserve the host.
        if text.startswith("git@", start) and (
            _GIT_PATH.match(text, end) or prefix.endswith("ssh://")
        ):
            continue  # common Git clone references
        yield start, end, "email"


_TOKEN = re.compile(
    r"(?<![a-z0-9])(?:"
    r"sk-[\w-]{16,}|(?:gh[pousr]_|github_pat_|glpat-|sk_live_|xox[baprs]-)[\w-]{20,}"
    r"|aiza[\w-]{30,}|(?:akia|asia)[a-z0-9]{16}\b"
    r"|eyj[\w-]{5,}\.[\w-]{5,}\.[\w-]{5,}"
    r")"
)
_AUTH = re.compile(
    r"\b(?:bearer|authorization[ \t]*:[ \t]*basic)[ \t]+([\w+~/-][\w.+~/-]{6,}[\w+~/-]=*)"
)
_USERINFO = re.compile(r"\b[a-z][a-z0-9+.-]{0,20}://([^/\s:@]*:[^/\s@]+|[^/\s:@]+:)@")
_ASSIGNMENT = re.compile(
    r"\b(?:[\w-]{1,40}[_-])?(?:(?:api|secret|private)[_-]?key|"
    r"(?:access|refresh|api|auth)[_-]?token|password|client[_-]?secret)"
    r"""["']?[ \t]*[:=][ \t]*(?:"([^"\r\n]{8,})"|'([^'\r\n]{8,})'|([\w+/=-]{16,})(?![\w.(]))"""
)
_PEM = re.compile(r"-----(begin|end) (?:[a-z0-9-]{1,30} )?private key(?: block)?-----")
_PLACEHOLDER = re.compile(r"\[redacted:(?:secret|mixed)\]|\$\{[a-z_]\w*\}|\$[a-z_]\w*")


def _secrets(text: str) -> Iterator[_Span]:
    for pattern in (_TOKEN, _AUTH, _USERINFO, _ASSIGNMENT):
        for match in pattern.finditer(text):
            group = match.lastindex or 0
            if pattern in (_ASSIGNMENT, _USERINFO) and _PLACEHOLDER.fullmatch(match[group]):
                continue
            if pattern is _ASSIGNMENT and group == 3 and not any(c.isdigit() for c in match[3]):
                continue  # avoid treating code identifiers as bare credentials
            if pattern is _AUTH and match[1] in {"authentication", "credentials"}:
                continue
            yield match.start(group), match.end(group), "secret"
    # Mask the payload as well as the header. An unterminated key consumes
    # the rest of the input. A single pass avoids rescanning malformed blocks.
    depth = 0
    for match in _PEM.finditer(text):
        if match[1] == "begin":
            if not depth:
                start = match.start()
            depth += 1
        elif depth:
            depth -= 1
            if not depth:
                yield start, match.end(), "secret"
    if depth:
        yield start, len(text), "secret"


# A country-specific length keeps the next word out of a spaced IBAN.
# Match by shape, even if a check digit was copied incorrectly.
_IBAN_LENGTH = {
    country: size
    for size, countries in {
        15: "no",
        16: "be",
        18: "dk fi fo gl nl",
        19: "mk si",
        20: "at ba ee kz lt lu xk",
        21: "ch hr li lv",
        22: "bg bh cr de gb ge ie me rs va",
        23: "ae gi il iq tl",
        24: "ad cz es md pk ro sa se sk tn vg",
        25: "pt st",
        26: "is tr",
        27: "bi fr gr it mc mr sm",
        28: "al az by cy do gt hu lb pl sv",
        29: "br eg ps qa ua",
        30: "jo kw mu",
        31: "mt sc",
        32: "lc",
    }.items()
    for country in countries.split()
}
_IBAN_START = re.compile(r"(?<!\w)([a-z]{2})[0-9]{2}")


def _ibans(text: str) -> Iterator[_Span]:
    for match in _IBAN_START.finditer(text):
        country = match[1]
        if country not in _IBAN_LENGTH:
            continue
        digits_only = country in {"be", "de", "es", "no", "pt"}
        end = match.end()
        for pos in range(4, _IBAN_LENGTH[country]):
            if (digits_only or pos % 4 == 0) and text.startswith((" ", "-"), end):
                end += 1
            if end == len(text):
                break
            c = text[end]
            if not ("0" <= c <= "9" or (not digits_only and "a" <= c <= "z")):
                break
            end += 1
        else:
            if end == len(text) or not text[end].isalnum():
                yield match.start(), end, "iban"


_SPANISH_ID = re.compile(
    r"(?<!\w)(?:[xyz][ -]?[0-9]|[0-9]{2})(?:[. ]?[0-9]{3}){2}[ -]?[a-hj-np-tv-z](?!\w)"
)
_SPANISH_PHONE = re.compile(
    r"(?<!\w)(?<!\d[.,])(?:(?:\+|00)34[ .-]?)?"
    r"(?:(?:\([6789]\d{2}\)|[6789]\d{2})(?:(?:[ .-]?\d{3}){2}|(?:[ .-]?\d{2}){3})"
    r"|(?:\([6789]\d\)|[6789]\d)[ .-]\d{3}(?:[ .-]?\d{2}){2})(?!\w|[.,]\d)"
)


def _matches(text: str, blocked_terms: Iterable[str]) -> Iterator[_Span]:
    yield from _emails(text)
    yield from _secrets(text)
    yield from _ibans(text)
    for pattern, kind in ((_SPANISH_ID, "spanish_id"), (_SPANISH_PHONE, "spanish_phone")):
        for match in pattern.finditer(text):
            yield match.start(), match.end(), kind
    if isinstance(blocked_terms, str):
        blocked_terms = (blocked_terms,)
    for raw in blocked_terms:
        term = _fold(raw)[0].strip()
        if not term:
            continue
        stop = 0
        while (start := text.find(term, stop)) >= 0:
            stop = start + len(term)
            # Cover self-overlap too (e.g. "aba" in "ababa"). Jump to the
            # rightmost overlapping copy to avoid rescanning long runs.
            while (tail := text.rfind(term, stop - len(term) + 1, stop + len(term) - 1)) >= 0:
                stop = tail + len(term)
            yield start, stop, "blocked_term"


def findings(text: str, blocked_terms: Iterable[str] = ()) -> list[str]:
    """Return unique categories in stable order. Never return the matched values."""
    folded, _ = _fold(text)
    hits = {kind for _, _, kind in _matches(folded, blocked_terms)}
    return [kind for kind in _CATEGORIES if kind in hits]


def redact(text: str, blocked_terms: Iterable[str] = ()) -> str:
    """Mask matches for manual review while preserving all unrelated text."""
    folded, offsets = _fold(text)
    spans = sorted(
        (offsets[a], offsets[b - 1] + 1, k) for a, b, k in _matches(folded, blocked_terms)
    )
    merged: list[_Span] = []
    for start, end, kind in spans:
        if merged and start < merged[-1][1]:
            prev, stop, label = merged.pop()
            start, end = prev, max(stop, end)
            if kind != label:
                kind = "mixed"
        merged.append((start, end, kind))
    pieces: list[str] = []
    cursor = 0
    for start, end, kind in merged:
        pieces.extend((text[cursor:start], f"[REDACTED:{kind}]"))
        cursor = end
    pieces.append(text[cursor:])
    return "".join(pieces)
