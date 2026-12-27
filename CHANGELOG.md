# Changes

## 0.1.0

First public version of Pareja MCP, adapted from a two-assistant review workflow.

- Ask for a blind proposal or a direct critique. Record a ticket per draft and an answer per objection.
- Capture a UTF-8 file from standard input. Revise it with a separate JSON response file. Check it byte for byte against a closed approval, including line endings.
- Keep a local SQLite journal and export a Markdown decision record with revision diffs.
- Use the author-side MCP server over stdio, with an optional loopback Ollama reviewer.
- Explore three simulated outcomes offline, try a one-line file change or compare two window-sizing algorithms against a reference implementation.
