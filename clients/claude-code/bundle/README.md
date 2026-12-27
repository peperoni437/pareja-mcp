# Pareja · Author session / Sesión de autor

**English.** Review one draft with a separate reviewer. Use Python 3.10+ with SQLite on macOS or Linux. Open a new terminal beside the ZIP. Keep the ZIP intact. The optional Claude Code step requires a configured client and can consume quota.

**Español.** Revisa una versión con otra persona. Usa Python 3.10+ con SQLite en macOS o Linux. Abre una terminal nueva junto al ZIP, sin descomprimirlo. El paso opcional de Claude Code requiere un cliente configurado y puede consumir cuota.

## 1. Local trial / Prueba local

```sh
ZIP="$PWD/pareja-author-0.1.0.zip"
pareja_author() { python3 -I -S "$ZIP" "$@"; }
pareja_author demo
PAREJA_HOME=$(pareja_author init)
export PAREJA_HOME
printf '%s\n' "$PAREJA_HOME"
```

The demo is scripted. Each `init` creates a fresh private temporary directory. Stop on any error. Keep this terminal open.

La demo es simulada. Cada `init` crea otra carpeta temporal privada. Detente ante cualquier error. Conserva esta terminal abierta.

## 2. Author only / Solo el autor

**Optional.** From an empty folder, load the plugin for this session. Ask Claude to use `review_start` in `blind` mode with a synthetic task and draft. Copy its session ID, then exit Claude. For an offline alternative, skip Claude and use the CLI example below.

**Opcional.** Desde una carpeta vacía, carga el plugin para esta sesión. Pide a Claude que use `review_start` en modo `blind` con una tarea y un borrador ficticios. Copia el ID de sesión y sal de Claude. Para trabajar sin red, omite Claude y usa el ejemplo de terminal.

```sh
(
  : "${PAREJA_HOME:?Run init first}" "${ZIP:?Set ZIP first}"
  work=$(mktemp -d "${TMPDIR:-/tmp}/pareja-client.XXXXXXXX") || exit 1
  printf '%s\n' "$work"
  cd "$work" || exit 1
  claude --restricted --tools "" --plugin-dir "$ZIP"
)
```

**Offline alternative / Alternativa sin red**

```sh
pareja_author start <<'JSON'
{"mode":"blind","brief":"Return the first item or None for an empty list.","draft":"return xs[0]"}
JSON
```

## 3. Separate review / Revisión independiente

Replace the ID. Read the prompt before sharing it. Give **only that text** to a person with no access to the project, plugin or journal. Save their genuine JSON as `reply.json` in the printed directory. Leave the session open if nobody reviewed it.

Sustituye el ID. Lee la solicitud y entrega **solo ese texto** a alguien sin acceso al proyecto, al plugin ni al diario. Guarda su JSON auténtico como `reply.json` en la carpeta indicada. Si nadie revisó el borrador, deja la sesión abierta.

```sh
ID=paste-your-session-id
pareja_author prompt "$ID"
```

```sh
pareja_author record "$ID" < "${PAREJA_HOME:?Run init first}/reply.json"
pareja_author show "$ID"
```

A blind proposal cannot approve the draft. Use `pareja_author revise --help` for the next round. Only the CLI records replies. Never give a reviewer the author tools. The client can read drafts even in blind mode.

Una propuesta a ciegas no aprueba el borrador. Consulta `pareja_author revise --help` para la ronda siguiente. Solo la CLI registra respuestas. El cliente del autor puede leer el borrador incluso a ciegas. Mantenlo fuera de la revisión.

## Privacy / Privacidad

The ZIP has no network adapter enabled. Claude can send tool data to its provider. The local journal is unencrypted and temporary. It cannot prove who reviewed a draft. Close the clients before removing the printed journal and work directories. Closing the terminal alone leaves files behind.

El ZIP funciona sin red. Claude puede enviar datos al proveedor. El diario temporal local se guarda sin cifrar y no acredita la identidad del revisor. Cierra los clientes antes de borrar las carpetas indicadas del diario y de trabajo. Cerrar la terminal deja los archivos en disco.

[Source / Código de Pareja 0.1.0](https://github.com/peperoni437/pareja-mcp/tree/v0.1.0) · MIT
