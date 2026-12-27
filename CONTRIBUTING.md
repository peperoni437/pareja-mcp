# Working on Pareja

A good bug report is a small example with a clear expectation. Which version did the reviewer see? Which bytes did you compare? Does the CLI do the same thing as the MCP server?

## Run a local checkout

Use Python 3.10 or later with SQLite. The core suite needs no downloads, local models or provider accounts. Run these commands from the repository root.

```sh
python -B -Werror -m unittest
python -B -m pareja demo --ending lead_decision
python -B -m examples.window_review
python -B examples/review_one_line.py
```

The first command discovers the files under `tests/`. To focus on one component, run `python -B -m unittest tests.test_files` or replace the last module name. On macOS and Linux, `python3` may be the name of the interpreter. Examples and tests use temporary journals. For exploratory work set `PAREJA_HOME` to an empty private folder outside the checkout. Use identical settings in the CLI and your MCP client.

## What to preserve

- An opinion applies to one session and one round. New drafts, even identical ones, require a new ticket. Put transition rules in [core.py](pareja/core.py) and journal writes in [store.py](pareja/store.py).
- A blind prompt contains the brief. Keep drafts, state paths and other sessions out of it. Add a test that varies a hidden input and compares both prompts after equalizing tickets.
- Both [public interfaces](pareja/service.py) must agree on validation, state transitions and outcomes. Only the CLI records outside reviews. Exercise both supported MCP handshakes when editing the wire format. There is a [real client recipe](docs/python-client.md).
- Treat reviewer text as data. Use invented examples and reserved test domains. Avoid secrets, credentials, real contact details and copied conversations, including in error messages and screenshots.
- Keep the default path offline. A transport test must work with a test double. If you also test against a real service, document that separately.
- If the change affects the demo, compare all three outcomes with `python -m pareja demo --ending NAME`. Open [the walkthrough](docs/index.html) locally and check English, Spanish and keyboard navigation.

## Send a focused change

Include the original behavior, the intended behavior, a minimal regression test and the commands you actually ran. Describe platform-specific limitations. A short diff that reproduces a real user problem makes review easier. Keep unrelated formatting out of the change. Follow the [security notes](SECURITY.md) for private reports.
