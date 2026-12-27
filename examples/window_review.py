"""Offline, equal-weight slice of Mesa IA. Run python -m examples.window_review."""

import argparse
import inspect
import tempfile
from itertools import chain, product
from pathlib import Path

from pareja.report import markdown
from pareja.store import Journal


def one_pass(width, floors):
    """Freeze every window larger than the original equal share."""
    return [w if w * len(floors) > width else 0 for w in floors]


def refit(width, floors):
    """After each freeze, compare the largest remaining minimum with its new share."""
    fixed = [0] * len(floors)
    for i in sorted(range(len(floors)), key=floors.__getitem__, reverse=True):
        if floors[i] * fixed.count(0) <= width - sum(fixed):
            break
        fixed[i] = floors[i]
    return fixed


def layout(width, minima, policy):
    floors = [max(1, m) for m in minima]
    if sum(floors) > width:
        return None
    fixed = policy(width, floors)
    share, spare = divmod(width - sum(fixed), fixed.count(0))
    free = iter(share + (i < spare) for i in range(fixed.count(0)))
    return tuple(value or next(free) for value in fixed)


def reference(width, minima):
    """Slow, independent rule. Give each spare point to the leftmost narrowest tile."""
    sizes = [max(1, m) for m in minima]
    if sum(sizes) > width:
        return None
    for _ in range(width - sum(sizes)):
        sizes[sizes.index(min(sizes))] += 1
    return tuple(sizes)


def check(policy, requested):
    """Test the requested desk, then every triple of minima 0–6 at widths 1–18."""
    grid = product(range(1, 19), product(range(7), repeat=3))
    failures, example = 0, ""
    for n, (width, minima) in enumerate(chain([requested], grid), 1):
        actual = layout(width, minima, policy)
        expected = reference(width, minima)
        if actual != expected:
            failures += 1
            if not example:
                example = f"At {width} pt with minima {minima}, got {actual} instead of {expected}."
    return f"{failures} of {n} checks failed.", [example] if example else []


def run(book, requested):
    def source(policy):
        return inspect.getsource(policy) + "\n" + inspect.getsource(layout)

    brief = (
        "Split all usable points as evenly as possible. Respect each minimum "
        "and give every column at least one point. Break ties left to right. "
        "Return None when the windows cannot fit. "
        f"Try {requested[0]} points and minima {requested[1]}, then check a small grid."
    )
    state = book.start(brief, source(one_pass), max_rounds=2)
    sid = state["id"]
    for policy in (one_pass, refit):
        ticket = state["rounds"][-1]["ticket"]
        summary, concerns = check(policy, requested)
        reply = {
            "ticket": ticket,
            "summary": summary,
            "verdict": "changes" if concerns else "approve",
            "concerns": concerns,
        }
        book.record(sid, reply, source="demo")
        if not concerns:
            book.close(sid, ticket, "Use the tested policy for equal-weight columns.")
            return book.get(sid)
        if policy is refit:
            raise SystemExit("The revision still fails. " + concerns[0])
        answer = {"action": "accept", "reason": "Recompute after each fixed width."}
        state = book.revise(sid, ticket, source(refit), answers=[answer])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--width", type=int, default=1300, help="usable logical points")
    parser.add_argument("--minima", type=int, nargs="+", default=[700, 400, 0])
    parser.add_argument("--report", action="store_true", help="print Markdown instead")
    args = parser.parse_args()
    if not 1 <= args.width <= 1_000_000 or not 1 <= len(args.minima) <= 8:
        parser.error("Use a width of 1–1,000,000 and one to eight columns.")
    if any(not 0 <= value <= 1_000_000 for value in args.minima):
        parser.error("Each minimum must be between 0 and 1,000,000 points.")
    desk = args.width, tuple(args.minima)
    with tempfile.TemporaryDirectory() as root:
        session = run(Journal(Path(root) / "demo"), desk)
    if args.report:
        print(markdown(session))
        return
    print("Simulated reviewer, real checks. No model or window access.")
    print(f"Usable width {desk[0]} pt. Minimum widths {desk[1]}.")
    for policy, entry in zip((one_pass, refit), session["rounds"]):
        review = entry["review"]
        widths = layout(*desk, policy)
        print(f"{policy.__name__:10} {widths}  [{review['verdict']}] {review['summary']}")
        for concern in review["concerns"]:
            print("  " + concern)
    print("Recorded outcome", session["outcome"])


if __name__ == "__main__":
    main()
