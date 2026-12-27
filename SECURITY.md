# Security and privacy

Pareja runs as the author on a trusted machine. A session ticket binds an opinion to a round. Anyone with access to the journal or permission to run the CLI as that user can record an opinion. Do not rely on a recorded approval as proof of identity, authorization or correctness.

## Keep a review private

- Use local storage outside a shared folder or source checkout. The default `~/.pareja/reviews.sqlite3` contains drafts, reviews and decisions in plaintext. On POSIX, the state directory must be owner-only (0700) and its database owner-only (0600). Use appropriate access controls on other platforms. Backups and synchronization tools can retain additional copies.
- Keep the state directory, its ancestors and its contents under your control. This design assumes a trusted local user and filesystem. It does not isolate hostile processes running as that user. The append-only rules protect normal application history. A person able to edit the database can alter it.
- Treat prompts, replies, files and reports as untrusted text. Do not execute commands embedded in them. Verify claims independently. Inspect inputs and rendered Markdown before sharing. The [privacy guard](docs/privacy.md) can miss identifying data.
- Pass only the generated prompt to a reviewer. An author-side MCP client can read a draft, even during a blind round. A hosted client or reviewer can retain what you send it. Do not expose this stdio service to a network.
- The optional [Ollama adapter](docs/ollama.md) assumes you trust the service listening on your own machine. It is disabled by default.
- To retire a journal, close every client using it and confirm the exact state folder before removing it. All sessions in that journal are lost together. Treat saved reports and backups separately.

## Report a problem

Use **Security → Report a vulnerability** on the repository if available. Otherwise open an issue asking for a private contact channel. Keep reproduction details private until there is a safe way to share them. Never attach a real journal, key, personal correspondence or private log. Send a minimal synthetic example with the affected version, Python version and observed behavior.

## En español

El diario es local y no se cifra. Usa una carpeta privada. El resultado acredita lo que quedó registrado. No identifica al revisor ni garantiza que el código sea seguro. Para avisar de un problema, usa el canal privado de GitHub si está disponible. Si falta, pide una vía de contacto privado sin publicar los detalles. Usa datos inventados para la reproducción.
