# Get a second opinion on your own machine

Use the optional Ollama adapter when you already run a local model. You can
also [review by hand](#review-by-hand) with no server, key or download.

## Prepare Ollama

1. Follow the [Ollama quickstart](https://docs.ollama.com/quickstart) to
   install Ollama and choose a model that fits your hardware. If you have a
   model already, run `ollama list` and copy its name and tag. Downloading
   weights for a new model requires a network connection and disk space.
2. [Disable cloud features](https://docs.ollama.com/faq#how-do-i-disable-ollamas-cloud-features)
   on the **Ollama server**. Set `OLLAMA_NO_CLOUD=1` in its environment, or
   set `"disable_ollama_cloud": true` in its `server.json`. Restart Ollama.
   If you start the server yourself in a POSIX shell, run
   `OLLAMA_NO_CLOUD=1 ollama serve` instead of starting the desktop app.
3. Use a recent Ollama release that recognizes
   [the `:local` source suffix](https://github.com/ollama/ollama/blob/main/internal/modelref/modelref.go).
   The adapter adds this suffix to the model you select. A local model such
   as `gemma4:e2b` becomes `gemma4:e2b:local` on the wire.

Ollama's [local API can also run cloud models](https://docs.ollama.com/cloud).
Use a server you control. A service impersonating Ollama on your machine
could read the prompt. If you need strict isolation, disable network access
for that service or use an offline machine.

## Test the transport

With Pareja installed or from the repository root, try this in Python.
Replace the model name with one from your local installation.

```python
import json
from pareja.ollama import review

reply = review(
    'A cache never expires. Return one concrete risk as JSON with a "risk" key.',
    model="gemma4:e2b",
    timeout=120,
)
print(json.loads(reply)["risk"])
```

This example checks the transport only. Calling `review()` directly sends
the supplied prompt as written, without applying the Pareja session's
privacy checks or recording a decision. Use synthetic data for this test.
The function returns the assistant's text verbatim. Validate the returned
JSON against your expected schema before acting on it.

## What goes over the wire

The adapter connects directly to `127.0.0.1:11434`. It ignores proxy variables
and `OLLAMA_HOST`, sends no credentials, follows no redirects and never pulls
a model. It uses two requests within one time budget.

1. [Show model details](https://docs.ollama.com/api-reference/show-model-details)
   receives the model name alone. Missing model metadata or a remote model
   stops the review before the prompt goes out.
2. [Chat](https://docs.ollama.com/api/chat) receives the prompt in a single
   user message. The adapter requests JSON, disables streaming, requests
   no context truncation or shifting and declares no tools. Responses with
   tool calls, remote metadata or incomplete generation fail the review.

| Limit | Value |
| --- | --- |
| End-to-end timeout | 120 seconds by default, configurable from 1 to 600 |
| Prompt in UTF-8 | 128 KiB |
| Encoded request body | 256 KiB |
| Response body per request | 1 MiB |
| Requested generation budget | 4,096 tokens |
| Assistant text in UTF-8 | 64 KiB |

Model context windows can be much smaller than the transport limit. If a
review fails, try a shorter prompt and verify the tag with `ollama list`.
If the server does not recognize `:local`, update Ollama or use manual
review. Failures raise `RuntimeError` without including server responses or
prompt excerpts. A timeout ends the client request. The server may continue
running briefly.

## Review by hand

1. Copy the review prompt from Pareja. Check the exact text for secrets or
   personal data. Include only the context the reviewer needs.
2. Give the prompt to a human reviewer or paste it into a fresh conversation
   in an offline model runner. For an independent first proposal, keep your
   own draft out of that conversation. Use a local clipboard if your devices
   normally synchronize clipboard history.
3. Ask the reviewer to follow the JSON format in the prompt. Bring back
   the complete object, without Markdown fences or commentary. Treat text
   in the reply as a suggestion and check the evidence yourself.
4. If the answer is truncated or invalid, ask the reviewer to correct it.
   Record any unresolved objection when you make the final decision.

Manual review requires no call from Pareja to Ollama. Choosing a hosted
chat for the copy-and-paste step sends the pasted text to that provider.
