# Use Pareja from an MCP client

The server lets the agent that writes a draft open a review, read the reply,
revise and close. A person carries the prompt to the reviewer and records the
answer with the [command line](cli.md).

## Connect

For a working example with the [official Python client](python-client.md), use a
separate test environment. The server itself uses only the standard library.

The client starts `pareja serve` and talks to it over stdio. Many clients
accept a JSON configuration of this shape. Check your client's documentation
for its location and exact format.

```json
{
  "mcpServers": {
    "pareja": {
      "command": "pareja",
      "args": ["serve"],
      "env": {"PAREJA_HOME": "~/.pareja"}
    }
  }
}
```

- The server and the command line must use the same state folder. This example
  sets the default folder. If you use another one, set the same `PAREJA_HOME`
  in both places. Some clients do not pass on your shell environment.
- `PAREJA_BLOCKED_TERMS` follows the same rule. Keep a configuration that
  contains private terms outside version control.
- If the client cannot find `pareja`, set `command` to the full path of the
  Python interpreter that has it installed and `args` to
  `["-m", "pareja", "serve"]`.

Connect only the agent that writes the draft. A reviewer with this server and
the session ID could read the draft during a blind round.

## Run a review

1. Ask the agent to open a review, for example with "Use Pareja to review this
   migration plan and give me the session ID". It calls `review_start`.
2. Run `pareja prompt ID` in a terminal and give the exact output to a
   [reviewer in a separate context](cli.md#ask-a-reviewer). A paraphrase by the
   agent is not the same prompt.
3. Save the JSON reply outside the repository and record it yourself.

   ```sh
   pareja record ID < ~/pareja-work/reply.json
   ```

   In PowerShell, [pipe the file](cli.md#powershell).
4. Ask the agent to read the review. It calls `review_show`, then
   `review_revise` or `review_close`. Each revision has a new ticket and needs
   a new review. Ask it to pass the `status` it read as `expected_status` when it
   closes.
5. Run `pareja report ID` to read the full record.

Check the agent's answers and decision in the report. The agent can close a
session, but Pareja derives the [outcome](cli.md#answers-and-outcomes) from the
recorded review.

## Tools

| Tool | Purpose |
| --- | --- |
| `review_start` | Open a session with a brief and a draft. |
| `review_prompt` | Return the prompt for the current round. |
| `review_show` | Return the status, the current draft and the latest review. |
| `review_revise` | Answer the concerns and submit a new draft. |
| `review_close` | Record the decision and any answers. |
| `review_ask` | Ask the local model chosen at startup. Off by default. |

No tool stores an outside review, lists sessions, exports the full report or
reads files. Reviewer text arrives under `untrusted_review`. It can contain
wrong claims or hostile instructions, so the agent must treat it as data.

`expected_status` in `review_close` is optional but strongly recommended. It is
`reviewed` or `awaiting_review`, and closing fails if a review arrived after the
agent last looked. Without it, the tool closes the latest saved state.

```json
{"id": "the-session-id", "ticket": "the-current-ticket",
 "expected_status": "reviewed", "decision": "Use the reviewed draft."}
```

`review_show` applies the current privacy rules and blocked terms to saved text.
If the draft or review no longer passes, the tool returns an error and none of
the text.

## Add a local reviewer

[Prepare Ollama](ollama.md), then replace the value of `args` with this array.
Use the name of a model you have installed.

```json
["serve", "--ollama-model", "gemma4:e2b", "--timeout", "90"]
```

This adds `review_ask`, which also records the reply. The timeout defaults to
45 seconds and accepts 1 to 120. The agent cannot change the model, the timeout
or the state folder. Restart the server to change them. The server checks the
form of the model name at startup and exits if it is not a valid local name. It
does not check that the model is installed.

The server handles one request at a time. `review_ask` blocks it until the
model replies or the timeout passes, and cancellation does not interrupt it.
Choose a value below your client's own tool timeout.

## Protocol

See the [2026 request and response format](https://modelcontextprotocol.io/specification/2026-07-28/basic)
and [tool lifecycle](https://modelcontextprotocol.io/specification/2026-07-28/server/tools).
The server supports the tools listed above over stdio. It implements a subset
of the protocol.

| Item | Support |
| --- | --- |
| Transport | stdio, one JSON-RPC message per line, no batches |
| `2026-07-28` | Version and client capabilities in the metadata of each request |
| `2025-11-25`, `2025-06-18` | `initialize` handshake |
| Input line | 128 KiB for each message the client sends, including JSON escaping |
| Tool calls | 120 in 60 seconds for each server process |

Escaping makes newlines, quotes and some non-ASCII text longer, so an input line
can reach its limit before the draft reaches 32 KiB. If that happens, shorten
the draft. The input limit does not apply to responses, which can be longer.
Above the call limit, a tool error says how long to wait. The other
[limits](cli.md#exit-codes-and-limits) match the command line.

## Limits to keep in mind

- Manual reviews are self-reported and not authenticated. An agent with shell
  access could run `pareja record` itself. Keep that step for a person and do
  not approve that command for the agent.
- The client and its model provider can see everything the agent sends and
  receives through these tools. Pareja cannot control what they keep.
- The guard is best effort and the journal is unencrypted. There is no delete
  command. See [how to remove data](cli.md#exit-codes-and-limits) and
  [what the guard can miss](privacy.md).

## If something fails

- **The session is not found.** Compare `PAREJA_HOME` in the client
  configuration and in your terminal.
- **The state folder is rejected.** On POSIX, run `chmod 700` on the folder.
  Links are not accepted.
- **The ticket is stale.** Call `review_show` and use the current ticket.
- **The status changed before closing.** Call `review_show`, read the new review
  and decide again.
- **`review_show` reports blocked text.** Read the session yourself with
  `pareja show ID --full` or `pareja report ID`. Correct the blocked terms if the
  match is wrong and restart the server. Otherwise continue from the terminal or
  start a new session with a clean draft.
- **The server exits at startup.** Check the `--ollama-model` name with
  `ollama list`.
- **`review_ask` is missing.** Add `--ollama-model` and restart the server.
