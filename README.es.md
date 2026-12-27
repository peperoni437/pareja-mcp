# Pareja MCP

[English](README.md) · [Guía de terminal](docs/cli.md) · [Servidor MCP](docs/mcp.md) · [Licencia MIT](LICENSE)

[Probar la demo interactiva](https://peperoni437.github.io/pareja-mcp/) · [Plugin opcional de Claude Code para el autor](clients/claude-code/README.md)

**¿El archivo que vas a publicar es el que revisaron?** Pareja guarda cada versión, la segunda opinión que recibió, tu respuesta a las objeciones y la decisión final. Permite comprobar si cambió un solo byte después de la aprobación.

Nació al trabajar con dos asistentes en conversaciones separadas. Puedes pedir una revisión a una persona, a otro asistente o a un modelo local de Ollama. En una primera ronda a ciegas, el revisor recibe la tarea y propone su propia solución antes de ver la tuya.

## Pruébalo en un minuto

Con Python 3.10 o posterior y SQLite, entra en la carpeta del proyecto y ejecuta estos comandos. En sistemas donde Python se llama `python3`, usa ese nombre.

```sh
python -m pareja demo
python -m pareja demo --ending unreviewed
```

El borrador contiene este fallo.

```python
raw = os.getenv('PREVIEW', 'false')
enabled = bool(raw)
```

Con `PREVIEW=false`, Python activa la vista previa porque la cadena `"false"` contiene texto. En la primera ejecución el revisor detecta el error y aprueba la corrección. La segunda cambia una línea después de la aprobación. Las pruebas siguen pasando, pero la última versión queda sin revisar.

Las respuestas de la demostración son simuladas. El diario es temporal y no se llama a ningún modelo. También puedes descargar [la demostración en español e inglés](docs/index.html) y abrirla sin conexión.

## Prueba con un archivo

```sh
python examples/review_one_line.py
```

Verás una regla que ofrece envío gratis a partir de 50 euros. Puedes aprobar el ejemplo escribiendo `approve` o saltarte la aprobación con Intro. La práctica cambia el umbral a 60 y después restaura el valor original. El tamaño del archivo no varía. Fíjate en cuándo vuelve a coincidir y qué ocurre si lo dejaste sin aprobar. La práctica usa una carpeta temporal.

## Instala la herramienta

Para disponer del comando `pareja`, ejecuta lo siguiente desde la raíz del proyecto, preferiblemente en un entorno virtual.

```sh
python -m pip install .
pareja --help
```

También puedes usar `python -m pareja` en la carpeta del proyecto sin instalar paquetes. El servidor MCP y la interfaz de terminal usan la biblioteca estándar de Python.

## Reproduce la aplicación portátil

Desde el código de la misma versión, con los saltos de línea LF originales, usa Python 3.10 o posterior. No hace falta instalar paquetes ni descargar nada.

```sh
python scripts/zipapp_build.py
python dist/pareja-mcp-0.1.0.pyz demo
python scripts/zipapp_build.py --check
```

El programa muestra la huella SHA-256. Para comparar el archivo tanto con las fuentes locales como con la versión publicada, añade `--sha256 HUELLA` al último comando. Sustituye `HUELLA` por el valor del `.pyz` en el archivo `SHA256SUMS` de la publicación.

## Revisa tu propio trabajo

Ejemplo para macOS y Linux. En Windows, consulta la [guía de PowerShell](docs/cli.md#powershell) para conservar los bytes exactos. El archivo debe ser texto UTF-8 de hasta 32 KiB.

1. Prepara una carpeta privada fuera del repositorio. Reemplaza `src/app.py` por tu archivo. Copia el campo `id` del recibo.

   ```sh
   mkdir -m 700 ~/pareja-work
   pareja capture < src/app.py
   ID=pega-aqui-el-id
   pareja prompt "$ID"
   ```

2. Lee el mensaje antes de compartirlo. Pásalo completo al revisor en una conversación separada que no tenga acceso al diario. Guarda **solo el objeto JSON** de la respuesta en `~/pareja-work/reply.json`.

   ```sh
   pareja record "$ID" < ~/pareja-work/reply.json
   pareja show "$ID"
   ```

3. Si hay objeciones, corrige el archivo y guarda en `~/pareja-work/response.json` el ticket actual y una respuesta por objeción, en el mismo orden. La nueva versión se lee tal cual, con sus saltos de línea.

   ```sh
   pareja revise "$ID" --response-file ~/pareja-work/response.json < src/app.py
   pareja prompt "$ID"
   ```

   Se crea un ticket nuevo y la versión corregida necesita su propia revisión, así que repite el paso 2 con el nuevo mensaje. La [guía de terminal](docs/cli.md#revise-the-file) muestra el contenido de `response.json`.

4. Si el veredicto es `approve`, guarda en `~/pareja-work/close.json` tu decisión y el ticket **de la última ronda**. Al incluir el estado observado, el cierre fallará si la sesión cambia mientras decides.

   ```json
   {
     "ticket": "pega-aqui-el-ticket-actual",
     "expected_status": "reviewed",
     "decision": "Publicar la versión revisada."
   }
   ```

   ```sh
   pareja close "$ID" < ~/pareja-work/close.json
   pareja verify "$ID" < src/app.py
   pareja report "$ID" > ~/pareja-work/report.md
   ```

`verify` devuelve 0 si los bytes coinciden con la versión aprobada de una sesión cerrada, 1 si falta esa coincidencia y 2 ante un error de entrada o de lectura. El salto de línea final también cuenta. En una sesión abierta, `not_closed` indica que todavía falta la decisión.

| Resultado al cerrar | Significado |
| --- | --- |
| `agreed` | El revisor aprobó la versión final exacta. |
| `lead_decision` | Tomaste una decisión tras contestar a las objeciones pendientes. |
| `unreviewed` | No hay una crítica de la última versión. Incluye las abstenciones y las propuestas a ciegas sin revisión posterior. |

Para una tarea con contexto propio usa `pareja start < examples/start.json`. Si quieres una primera propuesta independiente, usa `pareja start < examples/blind.json`. Una abstención a ciegas exige cerrar o empezar una sesión nueva.

## Privacidad y límites

- Los registros manuales se basan en lo que introduce el autor. Una coincidencia de bytes no acredita la identidad del revisor, su independencia ni la calidad del código.
- El diario SQLite se guarda sin cifrar en `~/.pareja` o en `PAREJA_HOME`. Usa una carpeta privada y local. Los informes incluyen el historial completo.
- El [filtro de privacidad](docs/privacy.md) puede equivocarse. Configura `PAREJA_BLOCKED_TERMS` con un término por línea en cada cliente. Revisa lo que vayas a enviar. Un servicio externo recibirá el texto que pegues en él.
- El [servidor MCP](docs/mcp.md) es para el autor. No lo conectes al revisor a ciegas. Puedes probar un [cliente Python](docs/python-client.md) o configurar la integración opcional con [Ollama](docs/ollama.md).

El [ejemplo de reparto de ventanas](examples/window_review.md) compara dos soluciones con 6.175 casos. Si has encontrado un caso que falta, consulta [cómo contribuir](CONTRIBUTING.md) o [cómo informar de un problema de seguridad](SECURITY.md).

El código y las pruebas se desarrollaron con ayuda de Codex, Claude Code y Gemini.
