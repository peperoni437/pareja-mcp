# Pareja for Claude Code · Sesión de autor

[Download ZIP / Descargar ZIP](https://peperoni437.github.io/pareja-mcp/downloads/author/pareja-author-0.1.0.zip) · [Session guide / Guía de uso](bundle/README.md) · [Interactive demo / Demo interactiva](https://peperoni437.github.io/pareja-mcp/)

**English.** Give the author five local review tools for a single Claude Code session. Use the same ZIP in your terminal to record a real review and check the approved bytes. You need Python 3.10+ with SQLite on macOS or Linux. The CLI works offline. The optional Claude Code step requires a configured client and can consume quota.

**Español.** El autor dispone de cinco herramientas locales durante una sesión de Claude Code. Con el mismo ZIP puedes registrar una revisión real y comprobar los bytes aprobados desde la terminal. Necesitas Python 3.10+ con SQLite en macOS o Linux. La terminal funciona sin conexión. El paso opcional de Claude Code requiere un cliente configurado y puede consumir cuota.

## 1. Check the download / Comprueba la descarga

Open a terminal beside the ZIP. Stop if the check fails. Keep the ZIP intact.

Abre una terminal en la carpeta del ZIP. Si falla la comprobación, detente. Conserva el ZIP sin descomprimir.

```sh
ZIP="$PWD/pareja-author-0.1.0.zip"
python3 -I -S -B - "$ZIP" <<'PY'
import hashlib, pathlib, sys
expected = "b1917e5dea6875956f5ff7670eb29e2a1abfd9b08542d505b3c99e295ddd08f2"
if hashlib.sha256(pathlib.Path(sys.argv[1]).read_bytes()).hexdigest() != expected:
    raise SystemExit("Unexpected ZIP / ZIP distinto del publicado")
print("SHA-256 OK")
PY
```

## 2. Try a review / Prueba una revisión

Follow the [bilingual walkthrough](bundle/README.md). It starts with a scripted demo. For an actual session, `init` makes a separate private folder. The ZIP refuses to use your usual journal. Load it only for the author with `--plugin-dir`. Give the reviewer just the exported prompt in a separate context without the plugin, files or journal. Even during a blind round, the author can read the draft.

Sigue la [guía bilingüe](bundle/README.md). Empieza con una demo simulada. Para la sesión real, `init` crea una carpeta privada independiente. El ZIP rechaza el diario habitual. Cárgalo con `--plugin-dir` solo para el autor. Entrega al revisor únicamente el mensaje exportado, en otro contexto sin acceso al plugin, los archivos ni el diario. El autor puede leer el borrador incluso a ciegas.

- The journal is temporary and unencrypted. Claude can send tool contents to its provider. The ZIP disables Ollama. A manual entry cannot prove who reviewed a draft.
- El diario es temporal y se guarda sin cifrar. Claude puede enviar al proveedor el contenido de las herramientas. El ZIP desactiva Ollama. Una entrada manual no acredita quién revisó el borrador.

If the journal is refused, check that `PAREJA_HOME` still holds the exact path printed by `init`. Use the system temporary folder outside the repository. Copying, linking or syncing a journal can break the isolation checks.

Si el ZIP rechaza el diario, comprueba que `PAREJA_HOME` conserva la ruta exacta de `init`. Usa la carpeta temporal del sistema fuera del repositorio. Copiar, enlazar o sincronizar el diario puede invalidar las comprobaciones de aislamiento.

[Tools / Herramientas](../../docs/mcp.md#tools) · [Review steps / Pasos de revisión](../../docs/cli.md) · [Privacy / Privacidad](../../SECURITY.md)

## 3. Rebuild and test / Reproduce el ZIP y ejecuta las pruebas

Run these commands from the **repository root**. Keep the original LF line endings. The builder reads the 12 Python modules and MIT license from Pareja 0.1.0 and adds the four files under [bundle](bundle/). It checks the source and icon hashes and writes a ZIP with fixed metadata. To compare a download directly, add `--output "$ZIP"` to the second command, with the absolute path from step 1.

Ejecuta estos comandos desde la **raíz del repositorio**. Conserva los saltos de línea LF. El programa usa los 12 módulos y la licencia MIT de Pareja 0.1.0, más los cuatro archivos de [bundle](bundle/). Verifica las huellas del código y del icono y fija los metadatos del ZIP. Para cotejar directamente tu descarga, añade `--output "$ZIP"` al segundo comando con la ruta absoluta del paso 1.

```sh
python3 -I -S -B clients/claude-code/build_plugin.py
python3 -I -S -B clients/claude-code/build_plugin.py --check
python3 -I -S -B clients/claude-code/test_plugin.py
```

Output / Resultado · `clients/claude-code/dist/pareja-author-0.1.0.zip`

If the repository moves past these sources, give both scripts the path to a separate [v0.1.0 checkout](https://github.com/peperoni437/pareja-mcp/tree/v0.1.0) as their first argument. For the optional manifest checks, add `--validate` to the test command. This requires a local Claude Code CLI with the directory profile. The tests use temporary folders and synthetic reviews. They start no model session.

Si el código principal cambia, pasa a ambos programas la ruta a otra copia de [v0.1.0](https://github.com/peperoni437/pareja-mcp/tree/v0.1.0) como primer argumento. Para validar también el manifiesto, añade `--validate` al comando de pruebas. Requiere Claude Code con el perfil de validación `directory`. Las pruebas usan carpetas temporales y opiniones simuladas, sin iniciar conversaciones con un modelo.
