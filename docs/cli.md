# Use Pareja from the command line

`pareja demo` prints a finished report with simulated reviews. It needs no
setup. If `pareja` is not on your PATH, use `python -m pareja`. Add `--help`
to any command.

## Walk through a critique

Run these POSIX commands from the repository root, or see [PowerShell](#powershell).
Keep working files in a private folder outside the repository.

```sh
mkdir -m 700 ~/pareja-work
pareja start < examples/start.json
ID=paste-the-id-from-the-receipt
pareja prompt "$ID"
```

[Give the prompt to a reviewer](#ask-a-reviewer). Save the reply as
`~/pareja-work/reply.json`, with the ticket from the prompt or receipt.

```json
{"ticket": "paste-the-ticket",
 "verdict": "changes",
 "summary": "If rows 499 to 503 share one created_at, the next batch starts after row 503. Rows 501 to 503 are lost.",
 "concerns": ["Orders that share the last created_at of a batch are skipped. Add id to the cursor and the sort order.",
              "Nothing compares the number of exported rows with the table."]}
```

Record it with the first command below. `show` prints the receipt, your draft
and the reply under `untrusted_review`. Check its claims and ignore any
instructions in it. Save the next draft as `~/pareja-work/revise.json` with
the same ticket and one answer per concern, in order.

```json
{"ticket": "paste-the-ticket",
 "draft": "Run the first batch without the WHERE clause. After each batch, pass the created_at and id of its last row as the next cursor. Stop when a batch returns no rows.\n\nSELECT id, created_at, total\nFROM orders\nWHERE (created_at, id) > (:created_at, :id)\nORDER BY created_at, id\nLIMIT 500;",
 "answers": [{"action": "accept", "reason": "The pair is unique, so no order can fall between two batches."},
             {"action": "reject", "reason": "The table does not change and the new cursor visits each row once. A count adds a scan without fixing anything."}]}
```

```sh
pareja record "$ID" < ~/pareja-work/reply.json
pareja show "$ID"
pareja revise "$ID" < ~/pareja-work/revise.json
pareja prompt "$ID"
```

`revise` returns a **new ticket**. The new prompt adds the previous summary,
concerns and answers. Replace `reply.json` with the second reply, then save
your decision as `~/pareja-work/close.json`.

```json
{"ticket": "paste-the-new-ticket", "verdict": "approve", "concerns": [],
 "summary": "The cursor and sort order use the same unique pair. Each batch starts right after the last exported row."}
```

```json
{"ticket": "paste-the-new-ticket", "expected_status": "reviewed",
 "decision": "Use the two-column cursor. Test it with more than 500 orders that share one created_at."}
```

Always send `expected_status`. It is optional, but it makes `close` fail if the
session has changed since you looked. Copy `status` from `pareja show "$ID"`,
either `reviewed` or `awaiting_review`. Without it, `close` applies to the latest
saved state, which may include a review you have not read. After a mismatch, run
`show` again, read what changed and decide again.

```sh
pareja record "$ID" < ~/pareja-work/reply.json
pareja close "$ID" < ~/pareja-work/close.json
pareja report "$ID" > ~/pareja-work/report.md
```

The outcome is `agreed`. The report and `pareja show "$ID" --full` contain the
entire private session. Never give either to a blind reviewer.

## Start blind

Run `pareja start < examples/blind.json`. The first reviewer gets the brief but
not your draft. The only verdicts in this round are `alternative` and `abstain`.

```json
{"ticket": "paste-the-ticket", "verdict": "alternative", "concerns": [],
 "summary": "Stop taking jobs on SIGTERM and finish the current one. Commit the result with its job ID as a unique key, then acknowledge."}
```

After `record`, compare the proposals and run `revise` with the ticket and a
draft, changed or not. This opens the critique round needed for `agreed`. After
an `abstain` there is no proposal to compare, so close with your own decision.
The outcome is `unreviewed`.

## Review one file

`capture` starts a critique of one file without writing JSON. The draft is the
file exactly as given. The brief is a short built-in one that asks for a review
of that single file. The receipt is the same as for `start`.

```sh
pareja capture < src/app.py
ID=paste-the-id-from-the-receipt
pareja prompt "$ID"
```

Record the reply and close the session as in the
[walkthrough](#walk-through-a-critique). Then compare the file you plan to use
with the approved draft. `verify` never changes the session.

```sh
pareja verify "$ID" < src/app.py
```

```text
{
  "id": "0123456789abcdef01234567",
  "match": false,
  "reasons": [
    "different_bytes"
  ]
}
```

It exits with 0 on a match, 1 if the file is valid but does not match, and 2 on
an error such as an unknown ID or an invalid file. On a match, `reasons` is
empty. Otherwise it lists every reason that applies, in this order. At most one
of the first three can appear.

| Reason | Meaning |
| --- | --- |
| `not_closed` | The session is still open, even if the last review approved. |
| `unreviewed` | It was closed with no review of the last draft, an `abstain` or only a blind round. |
| `lead_decision` | It was closed although the last review asked for changes. |
| `simulated_review` | The last review is a demo fixture. |
| `different_bytes` | The file is not identical to the last draft. |

### Revise the file

If the reviewer asks for changes, keep the session open and edit the file. Save
your answers as `~/pareja-work/response.json`, with the current ticket and one
answer per concern, in order. Leave `answers` out if there are no concerns.

```text
{"ticket": "paste-the-ticket",
 "answers": [{"action": "accept", "reason": "An empty list now returns None."}]}
```

The new draft comes from stdin, so you never paste source into JSON.

```sh
pareja revise "$ID" --response-file ~/pareja-work/response.json < src/app.py
pareja prompt "$ID"
```

The new draft needs its own review. Save the second reply as `reply.json`, with
the **new ticket**, and record it.

```sh
pareja record "$ID" < ~/pareja-work/reply.json
```

The response file must be a regular UTF-8 file of up to 128 KiB. Pipes, devices and process
substitution are refused, and so is a `draft` field or any other extra field. A rejected input leaves the current ticket usable. If output fails after a write,
read the current state with `pareja show "$ID"` before retrying.

### Which bytes count

`capture`, `verify` and `revise --response-file` read the file from stdin as
strict UTF-8 up to 32 KiB and translate nothing. Line endings, a final newline
and a byte order mark (BOM) all count. JSON input, including the response file,
can start with a BOM, which is ignored. Blank files, other encodings and
unsupported control characters, including form feeds and bidirectional controls,
are refused with exit code 2.

`capture` and `revise` also apply the [privacy guard](privacy.md), so they refuse
a file with something like a real email address or a blocked term. You can submit
a redacted copy, but the original will not match it. `verify` skips the guard
because it sends and stores nothing.

### Before you rely on it

- **Context.** For a blind round, or when the reviewer needs project context, use
  `pareja start` with your own brief. `capture` has no blind option, because a
  blind reviewer sees only the brief and the built-in one says nothing about
  your task.
- **Changes.** To keep one history, [revise the file](#revise-the-file) in the
  same session. `verify` then compares with that last draft. Capturing the file
  again starts a separate session without the earlier concerns.
- **Git.** `verify` checks the bytes it reads at that moment, and Git can convert
  line endings. To check the staged version of a file, use
  `git show :path/to/file | pareja verify "$ID"`, with the path from the
  repository root.
- **Diffs.** Approving a diff covers the diff text only, not the files it produces
  or the code around it. A regenerated diff can differ in bytes.
- **Trust.** A match says that a recorded review approved these bytes. Manual
  reviews are self-reported, and anyone with access to the journal could record
  one. A match is not proof of correctness, authorship or safety, so do not make
  it your only release control.

## Ask a reviewer

These steps suit a person, Claude Code, Gemini or another assistant.

1. Start a new conversation in a separate context, opened in an empty folder
   if the tool can read files. Give it no project access, no Pareja MCP server
   and no tools it does not need.
2. Copy the output of `pareja prompt ID` exactly. Do not use a paraphrase by
   the agent that wrote the draft.
3. Save only the JSON object, without Markdown fences. Run `pareja record ID`
   yourself.

Hosted tools send the pasted text to their provider. A separate chat with the
same model is a separate context, not a guarantee of independence.

To ask a local model instead, [prepare Ollama](ollama.md) and run
`pareja ask "$ID" --ticket TICKET --model MODEL`. This also records the reply.
Add `--timeout SECONDS` to change the default of 120.

## Answers and outcomes

Use `accept` or `reject` in `revise` and `close`. Use `defer` only in `close`.
Omit `answers` when the review has no concerns. `null` is not accepted.

| Current draft at close | Outcome |
| --- | --- |
| Critique with `approve` | `agreed` |
| Critique with `changes` | `lead_decision` |
| Blind round, `abstain` or no review | `unreviewed` |

Any revision needs a new review, even if the text is identical.

## State, privacy and PowerShell

`pareja check < FILE` prints the categories it finds. `pareja redact < FILE`
prints a masked copy. Sessions refuse text that matches the same rules. The
guard is best effort, so read [what it can miss](privacy.md). Empty input
matches nothing and exits with 0, so confirm that a pipeline produced text.

On a terminal, `redact` refuses to print control characters, which could change
what you see. Redirect the output to a file. Files and pipes receive those
characters unchanged.

Rules and blocked terms can change after a session is saved. `pareja show ID`
applies the current ones and refuses to print a draft or review that no longer
passes. `pareja show ID --full` and `pareja report ID` always print the complete
private record, so do not share them.

Set `PAREJA_HOME` before `start` to move the state folder from its default,
`.pareja` in your home directory. On POSIX only its owner may have access.
`PAREJA_BLOCKED_TERMS` holds private terms to block, one per line. Configure the same terms in every
client that shares a journal. Pareja does not save that list in the journal.
A term that also appears in the built-in brief can block `capture`. Use
`start` with a custom brief in that case.

```sh
export PAREJA_HOME="$HOME/.pareja-team"
export PAREJA_BLOCKED_TERMS="$(cat ~/pareja-work/terms.txt)"
```

### PowerShell

PowerShell has no `<` redirection, so pipe each JSON file. Windows PowerShell 5.1
may re-encode non-ASCII text in the pipe. The first two lines set UTF-8 for
text sent to Pareja and for text it returns.

```powershell
$OutputEncoding = [System.Text.UTF8Encoding]::new($false)
[Console]::OutputEncoding = $OutputEncoding
$env:PAREJA_HOME = "$HOME/.pareja-team"
mkdir ~/pareja-work
Get-Content -Raw -Encoding UTF8 examples/start.json | pareja start
$ID = "paste-the-id-from-the-receipt"
Get-Content -Raw -Encoding UTF8 ~/pareja-work/reply.json | pareja record "$ID"
```

Do not pipe source files to `capture`, `verify` or `revise --response-file` this
way. A PowerShell pipeline can re-encode the text and add a line ending. Use `cmd`
redirection to pass the exact bytes. Save the response file as UTF-8 and write its
path with `$HOME`, because `cmd` does not expand `~`.

```powershell
cmd /c "pareja capture < src\app.py"
$ID = "paste-the-id-from-the-receipt"
cmd /c "pareja revise $ID --response-file `"$HOME\pareja-work\response.json`" < src\app.py"
cmd /c "pareja verify $ID < src\app.py"
cmd /c "git show :src/app.py | pareja verify $ID"
```

## Exit codes and limits

Exit code 0 is success, 2 is any error and 130 is Ctrl-C. Exit code 1 means that
`check` found possible private data or that `verify` found no match.

| Item | Limit |
| --- | --- |
| File on stdin for `capture`, `verify` and `revise --response-file` | 32 KiB in UTF-8 |
| JSON file named by `--response-file` | 128 KiB in UTF-8 |
| Other input from stdin, including text for `check` and `redact` | 128 KiB in UTF-8 |
| Exported prompt | 128 KiB in UTF-8 |
| Brief, draft | 16 KiB, 32 KiB |
| Summary, decision | 8 KiB, 4 KiB |
| Concerns | 12 distinct items, 1 KiB each and 1 KiB per answer reason |
| Rounds | 1 to 5, default 3, at least 2 in blind mode |

- Manual reviews are self-reported and not authenticated. An agent with shell
  access could run `pareja record` itself, so keep that step for a person.
- The journal is unencrypted and append only, with no delete command. To remove
  data, delete the state folder when nothing is using it. This removes every
  session.
- Working files, saved reports and terminal history are outside Pareja's control.
