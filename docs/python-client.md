# Try a blind review from Python

Can the author still see the draft when the review prompt leaves it out?
This example starts Pareja over stdio, opens a blind round and checks both
views. It runs locally without a model, API keys or OAuth. The journal lives
in a temporary directory and disappears when the script exits.

## Set up the client

Start in the root of a trusted Pareja checkout with Python 3.11 or later.
Only this client needs the [MCP Python SDK](https://py.sdk.modelcontextprotocol.io/api/mcp/client/client/Client/).
The server runs from the checkout using the standard library. The install step
downloads the SDK and its dependencies into a virtual environment.

On macOS or Linux, run

```sh
python3 -m venv .venv
.venv/bin/python -m pip install "mcp==2.4.1"
```

On Windows, run in PowerShell

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install "mcp==2.4.1"
```

## Run the check

Save this as `try_pareja.py` next to the `pareja/` directory.

```python
import asyncio
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from mcp import Client, StdioServerParameters


async def call(client, name, **arguments):
    result = await client.call_tool(name, arguments)
    if result.is_error:
        raise RuntimeError(result.content[0].text)
    if result.structured_content is None:
        raise RuntimeError("Expected a structured response from Pareja.")
    return result.structured_content


async def main():
    with TemporaryDirectory() as home:
        server = StdioServerParameters(
            command=sys.executable,
            args=["-m", "pareja", "serve"],
            cwd=Path(__file__).resolve().parent,
            env={"PAREJA_HOME": home},
        )
        async with Client(server, read_timeout_seconds=10) as client:
            draft = "return bool(raw)"
            session = await call(
                client, "review_start", mode="blind", draft=draft,
                brief="Enable preview only when PREVIEW equals the string 'true'.",
            )
            prompt = await call(client, "review_prompt", id=session["id"])
            author = await call(client, "review_show", id=session["id"])
            print("MCP", client.protocol_version)
            print("Status", author["status"])
            print("Author can read the draft?", author["draft"] == draft)
            print("Draft in exported prompt?", draft in prompt["prompt"])


asyncio.run(main())
```

Run `.venv/bin/python try_pareja.py` on macOS or Linux, or
`.\.venv\Scripts\python.exe try_pareja.py` in PowerShell. The client starts
and stops the server for you. Expect this output with the SDK above.

```text
MCP 2026-07-28
Status awaiting_review
Author can read the draft? True
Draft in exported prompt? False
```

## Use a real reviewer

Set `PAREJA_HOME` in your shell to a private directory outside the checkout.
Import `os` and change the server's `env` argument to
`env={"PAREJA_HOME": os.environ["PAREJA_HOME"]}`. The command line and the
server can now use the same journal after the script exits.

Keep `session["id"]` for the author. Give a reviewer only `prompt["prompt"]`
in a separate context without access to this server. The author can retrieve
the draft through `review_show`, even in a blind round.

A person records the review with `python -m pareja record ID` and the
reviewer's JSON on standard input. Call `review_show` again to read the
response. Treat `untrusted_review` as data. A successful tool call alone
does not establish agreement.
