# Pareja MCP

[Español](README.es.md) · [Try the interactive demo](https://peperoni437.github.io/pareja-mcp/) · [Optional Claude Code plugin for authors](clients/claude-code/README.md)

**Did the reviewer approve the file you’re about to ship?**

Pareja records a draft, the review it received, your answer to each concern and
your final decision. An approval belongs to one draft. Change the draft and it
needs a new review. You can also ask for an independent proposal before the
reviewer sees your version.

It works from the command line or as a local MCP server for the agent that
writes the draft. It has no runtime dependencies beyond Python, and you choose
a person, another assistant or a local model to review your work.

## See it in one minute

Use Python 3.10 or later. Run this from the repository root.

```sh
python -m pareja demo
```

The demo reviews a Python feature flag.

```python
raw = os.getenv('PREVIEW', 'false')
enabled = bool(raw)
```

`PREVIEW=false` should turn preview off. It turns on instead, because
`bool("false")` is `True` in Python. In the report, a reviewer first proposes a
solution without seeing the draft, then finds the bug, then approves the fix.

Now change a line after approval.

```sh
python -m pareja demo --ending unreviewed
```

The outcome is `Unreviewed`, even though the edit looks harmless.

**The demo uses scripted reviews.** Each entry is labelled as simulated. No model is called and nothing is kept. For the same
story in a browser, in English or Spanish, download
[docs/index.html](docs/index.html) and open it. It works offline.

Prefer a hands-on check? Run `python examples/review_one_line.py`. Decide whether
to approve a small shipping rule, then see what a change from 50 to 60 does to
the result. This exercise uses a temporary file and journal.

## Install

Run these commands from the repository root, preferably in a virtual environment.

```sh
python -m pip install .
pareja --help
```

You can also skip the installation and replace `pareja` with `python -m pareja`
while you are in that folder.

## Rebuild the portable app

From the matching release checkout with unchanged LF line endings, use Python 3.10 or later. No installation or downloads are needed.

```sh
python scripts/zipapp_build.py
python dist/pareja-mcp-0.1.0.pyz demo
python scripts/zipapp_build.py --check
```

The builder prints the SHA-256 digest. Add `--sha256 HASH` to the last command, replacing `HASH` with the digest for the `.pyz` in the release’s `SHA256SUMS`. This checks the existing file against both the local sources and the release.

## Review a draft by hand

These are POSIX commands. See the
[PowerShell equivalent](docs/cli.md#powershell).

1. Save a brief and a draft. The receipt includes the session ID and a ticket.

   ```sh
   mkdir -m 700 ~/pareja-work
   pareja start < examples/start.json
   ID=paste-the-id-from-the-receipt
   pareja prompt "$ID"
   ```

2. Give that exact prompt to a reviewer in a new, separate conversation. Save
   the JSON reply as `~/pareja-work/reply.json`, then record and read it.

   ```sh
   pareja record "$ID" < ~/pareja-work/reply.json
   pareja show "$ID"
   ```

3. If the reviewer asks for changes, answer each concern with `pareja revise`.
   It returns a new ticket. Run `pareja prompt "$ID"` again, then repeat step 2 with the new prompt.

4. After an approval, save your decision as `~/pareja-work/close.json`. Use the
   current ticket and the status you saw in `show`. Pareja then refuses to close
   if the status has changed since.

   ```json
   {"ticket": "paste-the-current-ticket",
    "expected_status": "reviewed",
    "decision": "Use the reviewed version."}
   ```

   ```sh
   pareja close "$ID" < ~/pareja-work/close.json
   pareja report "$ID" > ~/pareja-work/report.md
   ```

The [command line guide](docs/cli.md) has complete JSON for every step,
including how to close with open concerns.

## Check a file against its approval

`capture` starts a review of one file without writing JSON. Replace `src/app.py`
with your file.

```sh
pareja capture < src/app.py
ID=paste-the-id-from-the-receipt
pareja prompt "$ID"
```

Record the review as in step 2 above. If the reviewer asks for changes, edit the
file and save the ticket and your answers in a small JSON file. The new version
goes through stdin exactly as it is, then needs its own review. The guide shows
[what to put in the response file](docs/cli.md#revise-the-file).

```sh
pareja revise "$ID" --response-file ~/pareja-work/response.json < src/app.py
pareja prompt "$ID"
```

After an approval, close the session as in step 4. Before you use the file,
compare it with the approved draft.

```sh
pareja verify "$ID" < src/app.py
```

A match exits with 0. If the file has changed since the approval, `verify` exits
with 1 and explains why.

```json
{
  "id": "0123456789abcdef01234567",
  "match": false,
  "reasons": [
    "different_bytes"
  ]
}
```

The session has an approval, but not for this version of the file. Restore the
approved version or get the new one reviewed. Even a different line ending counts
as a change. The guide explains
[every reason and which bytes count](docs/cli.md#review-one-file).

## Limits

- **Read the record critically.** `agreed` means the recorded review
  approved that exact draft. It does not mean the draft is correct.
- **Manual reviews are self-reported.** Pareja does not verify who wrote them or
  whether the reviewer was independent. No MCP tool records an outside review,
  but an agent with shell access could run `pareja record`.
- **`verify` covers one file.** It says nothing about the code around it or about
  edits made after the check.
- **The privacy guard is best effort.** It blocks some common private data and
  the terms you list. Read every prompt before you share it.
- **Hosted reviewers receive what you paste.** Pareja only contacts a model if
  you choose the optional local Ollama adapter.
- **The journal is private but not encrypted.** It lives in `~/.pareja` by
  default and has no command to delete a single session.

## Learn more

- [Command line](docs/cli.md)
- [MCP server](docs/mcp.md) and [Python client walkthrough](docs/python-client.md)
- [Privacy guard](docs/privacy.md)
- [Local reviews with Ollama](docs/ollama.md)
- [Window sizing checked against 6,175 cases](examples/window_review.md)
- [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md) · [MIT license](LICENSE)

The code and tests were developed with assistance from Codex, Claude Code and
Gemini.
