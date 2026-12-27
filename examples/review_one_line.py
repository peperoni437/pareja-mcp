"""Run from the Pareja checkout with python examples/review_one_line.py.

This exercise uses the real CLI and a disposable journal. Only an explicit
choice records an approval. It needs no model, account or third-party package.
"""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ORIGINAL = b"""# Free delivery starts at 50 euros, including exactly 50.
def free_delivery(total_euros):
    return total_euros >= 50
"""
EDITED = ORIGINAL.replace(b">= 50", b">= 60")


def exercise(root):
    sample = root / "shipping.py"
    sample.write_bytes(ORIGINAL)
    env = {"PAREJA_HOME": str(root / "journal"), "HOME": str(root), "PYTHONUTF8": "1"}
    if os.name == "nt":
        env.update(SystemRoot=os.environ["SystemRoot"], USERPROFILE=str(root))

    def run(*args, **source):
        proc = subprocess.run(
            [sys.executable, "-B", "-m", "pareja", *args],
            env=env,
            capture_output=True,
            timeout=15,
            check=False,
            **source,
        )
        if proc.returncode != 0 and not (args[0] == "verify" and proc.returncode == 1):
            raise SystemExit(proc.stderr.decode("utf-8").strip() or "Pareja could not run.")
        result = json.loads(proc.stdout)
        if args[0] == "verify":
            verdict = "match" if result["match"] else ", ".join(result["reasons"])
            print(f"  verify -> {verdict} (exit {proc.returncode})")
        return result

    def send_file(*args):
        with sample.open("rb") as stream:
            return run(*args, stdin=stream)

    state = send_file("capture")
    sid = state["id"]
    print("Review this temporary example file, shipping.py.\n")
    print(sample.read_bytes().decode("utf-8"))
    try:
        answer = input("Type approve if the code follows the rule, or press Enter to skip.\n> ")
    except EOFError:
        answer = ""
    print()

    if answer.strip() == "approve":
        reply = {
            "ticket": state["ticket"],
            "verdict": "approve",
            "summary": "I approved the displayed example for this local exercise.",
            "concerns": [],
        }
        state = run("record", sid, input=json.dumps(reply).encode())
    else:
        print("No approval recorded.")

    print("\nBefore closing")
    send_file("verify", sid)
    decision = {
        "ticket": state["ticket"],
        "expected_status": state["status"],
        "decision": "Finish the local exercise.",
    }
    closed = run("close", sid, input=json.dumps(decision).encode())
    print("\nClosed with outcome", closed["outcome"])
    send_file("verify", sid)

    sample.write_bytes(EDITED)
    print("\nOne line changed, file size unchanged")
    print("-", ORIGINAL.splitlines()[-1].decode())
    print("+", EDITED.splitlines()[-1].decode())
    send_file("verify", sid)

    sample.write_bytes(ORIGINAL)
    print("\nOriginal bytes restored")
    restored = send_file("verify", sid)
    if restored["match"]:
        print("The approval covers the 50-euro version only.")
    else:
        print("Restoring a file cannot supply a missing approval.")


if __name__ == "__main__":
    if not Path("pareja/filecheck.py").is_file():
        raise SystemExit(
            "Run this example from the root of a Pareja checkout with capture and verify."
        )
    with tempfile.TemporaryDirectory(prefix="pareja-example-") as folder:
        exercise(Path(folder))
    print("\nTemporary file and journal removed.")
