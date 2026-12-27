"""The stdio server, driven through its byte streams."""

import errno
import io
import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from pareja import __version__, service
from pareja.core import MAX_BYTES
from pareja.mcp import INSTRUCTIONS, MAX_CALLS, TTL_MS, WINDOW, Server, serve
from pareja.store import Journal

START = {"brief": "Return the larger of two integers.", "draft": "return max(a, b)"}
MARKER = "private-marker"
VERSION = "io.modelcontextprotocol/protocolVersion"
CAPABILITIES = "io.modelcontextprotocol/clientCapabilities"
CLIENT = "io.modelcontextprotocol/clientInfo"
LOG_LEVEL = "io.modelcontextprotocol/logLevel"
META = {VERSION: "2026-07-28", CAPABILITIES: {}}
IDENTITY = {"name": "pareja-mcp", "version": __version__}
# Every modern result carries these fields. No legacy result does.
STAMP = {
    "resultType": "complete",
    "_meta": {"io.modelcontextprotocol/serverInfo": IDENTITY},
}
TOOLS = ["review_start", "review_prompt", "review_show", "review_revise", "review_close"]


def request(method: str, params: object = None, number: object = 1) -> dict:
    message = {"jsonrpc": "2.0", "id": number, "method": method}
    return message if params is None else message | {"params": params}


def modern(method: str, params: dict | None = None, number: object = 1) -> dict:
    return request(method, (params or {}) | {"_meta": META}, number)


def notification(method: str, params: dict) -> dict:
    return {"jsonrpc": "2.0", "method": method, "params": params}


HELLO = request("initialize", {"protocolVersion": "2025-11-25"}, "hello")
PING = request("ping", number="ping")
PONG = {"jsonrpc": "2.0", "id": "ping", "result": {}}


class McpCase(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.book = Journal(Path(folder.name) / "state")

    def raw(self, data: bytes, **options: object) -> list[dict]:
        out = io.BytesIO()
        serve(self.book, stdin=io.BytesIO(data), stdout=out, **options)
        body = out.getvalue()
        self.assertTrue(body.isascii())
        self.assertTrue(not body or body.endswith(b"\n"))
        return [json.loads(line) for line in body.splitlines()]

    def talk(self, *messages: dict, **options: object) -> list[dict]:
        return self.raw(b"".join(json.dumps(m).encode() + b"\n" for m in messages), **options)

    def refuses(self, reply: dict, code: int, number: object = 1) -> dict:
        self.assertEqual(set(reply), {"jsonrpc", "id", "error"})
        self.assertEqual((reply["error"]["code"], reply["id"]), (code, number))
        return reply["error"]

    def tool(self, name: str, arguments: dict, *, new: bool = False, **options: object) -> dict:
        params = {"name": name, "arguments": arguments}
        if new:
            return self.talk(modern("tools/call", params), **options)[0]["result"]
        return self.talk(HELLO, request("tools/call", params), **options)[1]["result"]

    def value(self, result: dict) -> dict:
        self.assertIs(result["isError"], False)
        self.assertEqual([item["type"] for item in result["content"]], ["text"])
        return json.loads(result["content"][0]["text"])

    def tools(self, **options: object) -> list[dict]:
        return self.talk(modern("tools/list"), **options)[0]["result"]["tools"]


class FramingTest(McpCase):
    def test_blank_lines_crlf_and_missing_final_newline(self) -> None:
        line = json.dumps(PING).encode()
        self.assertEqual(self.raw(b"\n\r\n  \n" + line + b"\r\n" + line), [PONG, PONG])
        self.assertEqual(self.raw(b""), [])

    def test_limit_excludes_the_line_ending(self) -> None:
        line = json.dumps(PING).encode().ljust(MAX_BYTES)
        for ending in (b"\n", b"\r\n", b""):
            with self.subTest(ending=ending):
                self.assertEqual(self.raw(line + ending), [PONG])

    def test_long_line_gets_one_error_and_service_continues(self) -> None:
        ping = json.dumps(PING).encode() + b"\n"
        for extra in (1, 2, 3, MAX_BYTES, 3 * MAX_BYTES):
            for ending in (b"\n", b"\r\n"):
                with self.subTest(extra=extra, ending=ending):
                    data = b"x" * (MAX_BYTES + extra) + ending + ping
                    error, pong = self.raw(data)
                    self.assertIn("128 KiB", self.refuses(error, -32600, None)["message"])
                    self.assertEqual(pong, PONG)
        self.assertEqual(len(self.raw(b"x" * (MAX_BYTES + 1))), 1)

    def test_broken_json(self) -> None:
        lines = (
            b"{",
            b"[1,",
            b'"\xff"',
            b'{"jsonrpc":"2.0","id":1,"id":1,"method":"ping"}',
            b'{"jsonrpc":"2.0","id":1,"method":"ping","params":{"x":NaN}}',
            b"[" * 50_000,
        )
        for line in lines:
            with self.subTest(line=line[:60]):
                (reply,) = self.raw(line + b"\n")
                self.refuses(reply, -32700, None)

    def test_batches_and_other_json_values(self) -> None:
        batch = json.dumps([PING, PING]).encode()
        for line in (batch, b"[]", b"42", b"null", b'"text"'):
            with self.subTest(line=line[:20]):
                (reply,) = self.raw(line + b"\n")
                error = self.refuses(reply, -32600, None)
                self.assertIn("Batches are not supported", error["message"])

    def test_closed_output_ends_quietly(self) -> None:
        class Failing(io.BytesIO):
            def __init__(self, error: OSError) -> None:
                super().__init__()
                self.error = error

            def write(self, _: bytes) -> int:
                raise self.error

        data = json.dumps(PING).encode()
        for error in (BrokenPipeError(), OSError(errno.EINVAL, "closed")):
            with self.subTest(kind=type(error).__name__):
                serve(self.book, stdin=io.BytesIO(data), stdout=Failing(error))
        with self.assertRaises(OSError):
            full = OSError(errno.ENOSPC, "full")
            serve(self.book, stdin=io.BytesIO(data), stdout=Failing(full))

    @unittest.skipUnless(os.name == "posix", "needs POSIX pipes")
    def test_closed_real_stdout_does_not_fail_again_on_exit(self) -> None:
        reader, writer = os.pipe()
        os.close(reader)
        stdin = io.TextIOWrapper(io.BytesIO(json.dumps(PING).encode()))
        with (
            os.fdopen(writer, "w") as stdout,  # Leaving this block flushes, as exit does.
            mock.patch.object(sys, "stdin", stdin),
            mock.patch.object(sys, "stdout", stdout),
        ):
            serve(self.book)

    def test_stray_print_stays_out_of_the_protocol(self) -> None:
        def noisy(*_: object) -> dict:
            print("stray")
            return {"fine": True}

        call = modern("tools/call", {"name": "review_show", "arguments": {"id": "a" * 24}})
        stdin = io.TextIOWrapper(io.BytesIO(json.dumps(call).encode()))
        stdout = io.TextIOWrapper(io.BytesIO(), encoding="utf-8")
        stderr = io.StringIO()
        with (
            mock.patch.object(sys, "stdin", stdin),
            mock.patch.object(sys, "stdout", stdout),
            mock.patch.object(sys, "stderr", stderr),
            mock.patch("pareja.service.show", side_effect=noisy),
        ):
            serve(self.book)
            self.assertIs(sys.stdout, stdout)
        stdout.flush()
        (line,) = stdout.buffer.getvalue().splitlines()
        self.assertEqual(json.loads(line)["result"]["structuredContent"], {"fine": True})
        self.assertEqual(stderr.getvalue(), "stray\n")


class RpcTest(McpCase):
    def test_invalid_requests(self) -> None:
        base = {"jsonrpc": "2.0", "method": "ping"}
        cases = [(base | {"id": bad}, None) for bad in (None, True, 1.5, [], {})]
        cases += [
            ({"jsonrpc": "2.0"}, None),
            ({"jsonrpc": "2.0", "method": 7}, None),
            ({"jsonrpc": "2.0", "id": 4}, 4),
            ({"jsonrpc": "2.0", "id": 4, "method": 7}, 4),
            ({"jsonrpc": "1.0", "id": 4, "method": "ping"}, 4),
            ({"jsonrpc": 2.0, "id": 4, "method": "ping"}, 4),
            ({"id": 4, "method": "ping"}, 4),
        ]
        for message, number in cases:
            with self.subTest(message=message):
                (reply,) = self.talk(message)
                self.refuses(reply, -32600, number)

    def test_ids_come_back_unchanged(self) -> None:
        for number in (0, -3, 2**70, "", "a ñ"):
            with self.subTest(number=number):
                self.assertEqual(self.talk(request("ping", number=number))[0]["id"], number)

    def test_params_and_methods(self) -> None:
        for params in ([], "text", 3, False):
            with self.subTest(params=params):
                self.refuses(self.talk(request("ping", params))[0], -32602)
        self.refuses(self.talk(PING | {"params": None})[0], -32602, "ping")
        self.refuses(self.talk(request("resources/list"))[0], -32601)
        self.refuses(self.talk(modern("resources/list"))[0], -32601)

    def test_notifications_and_client_responses_are_silent(self) -> None:
        call = {"name": "review_start", "arguments": START}
        replies = self.talk(
            HELLO,
            notification("notifications/initialized", {}),
            notification("tools/call", call),
            notification("tools/call", call | {"_meta": META}),
            notification("unknown", {}),
            {"jsonrpc": "2.0", "id": 1, "result": {}},
            {"jsonrpc": "2.0", "id": 1, "error": {"code": 1, "message": "No."}},
            PING,
        )
        self.assertEqual([reply["id"] for reply in replies], ["hello", "ping"])
        self.assertFalse(self.book.home.exists())

    def test_a_notification_cannot_shake_hands(self) -> None:
        hello = notification("initialize", {"protocolVersion": "2025-11-25"})
        (reply,) = self.talk(hello, request("tools/list"))
        self.refuses(reply, -32602)

    def test_errors_never_repeat_input_or_system_details(self) -> None:
        call = {"name": "review_start", "arguments": START}
        messages = (
            request(MARKER),
            request("tools/call", {"name": MARKER}),
            request("tools/call", {"name": "review_show", "arguments": {"id": MARKER}}),
            request("tools/call", call | {"arguments": START | {MARKER: 1}}),
            request("tools/call", call | {"arguments": START | {"mode": MARKER}}),
            request("tools/list", {"_meta": META | {VERSION: MARKER + "!"}}),
            request("initialize", {"protocolVersion": [MARKER]}),
        )
        for message in messages:
            with self.subTest(message=message):
                reply = self.talk(HELLO, message)[1]
                self.assertTrue("error" in reply or reply["result"]["isError"])
                self.assertNotIn(MARKER, json.dumps(reply))
        self.assertNotIn(MARKER, json.dumps(self.raw(b'{"' + MARKER.encode())))

    def test_unexpected_failure_is_an_internal_error(self) -> None:
        failure = KeyError(MARKER)
        with mock.patch.object(Server, "_list", side_effect=failure):
            (reply, pong) = self.talk(modern("tools/list"), PING)
        self.assertEqual(self.refuses(reply, -32603)["message"], service.problem(failure))
        self.assertNotIn(MARKER, json.dumps(reply))
        self.assertEqual(pong, PONG)


class LegacyTest(McpCase):
    def test_handshake_echoes_or_falls_back(self) -> None:
        for asked, answered in (
            ("2025-11-25", "2025-11-25"),
            ("2025-06-18", "2025-06-18"),
            ("2024-11-05", "2025-11-25"),
            ("2026-07-28", "2025-11-25"),
        ):
            with self.subTest(asked=asked):
                hello = request("initialize", {"protocolVersion": asked})
                first, listed = self.talk(hello, request("tools/list", number=2))
                self.assertEqual(
                    first["result"],
                    {
                        "protocolVersion": answered,
                        "capabilities": {"tools": {}},
                        "serverInfo": IDENTITY,
                        "instructions": INSTRUCTIONS,
                    },
                )
                self.assertEqual(set(listed["result"]), {"tools"})

    def test_handshake_can_repeat_but_needs_a_version(self) -> None:
        replies = self.talk(HELLO, HELLO, request("tools/list"))
        self.assertTrue(all("result" in reply for reply in replies))
        for params in (None, {}, {"protocolVersion": 1}):
            with self.subTest(params=params):
                failed, listed = self.talk(request("initialize", params), request("tools/list"))
                self.refuses(failed, -32602)
                self.refuses(listed, -32602)

    def test_tools_need_a_handshake_or_metadata(self) -> None:
        call = {"name": "review_start", "arguments": START}
        for method, params in (("tools/list", None), ("tools/call", call)):
            with self.subTest(method=method):
                message = self.refuses(self.talk(request(method, params))[0], -32602)["message"]
                self.assertIn("initialize", message)
                self.assertIn(VERSION, message)
        self.assertFalse(self.book.home.exists())

    def test_ping_needs_nothing(self) -> None:
        self.assertEqual(self.talk(PING, HELLO, PING)[::2], [PONG, PONG])


class ModernTest(McpCase):
    def test_discover(self) -> None:
        self.assertEqual(
            self.talk(modern("server/discover"))[0]["result"],
            {
                "supportedVersions": ["2026-07-28"],
                "capabilities": {"tools": {}},
                "instructions": INSTRUCTIONS,
                "ttlMs": TTL_MS,
                "cacheScope": "private",
                **STAMP,
            },
        )

    def test_every_result_is_complete_and_names_the_server(self) -> None:
        start = {"name": "review_start", "arguments": START}
        failing = {"name": "review_show", "arguments": {}}
        for method, params in (
            ("server/discover", {}),
            ("tools/list", {}),
            ("tools/call", start),
            ("tools/call", failing),
        ):
            with self.subTest(method=method, params=params):
                result = self.talk(modern(method, params))[0]["result"]
                self.assertEqual({key: result.get(key) for key in STAMP}, STAMP)
                if method == "tools/call":
                    self.assertIs(result["isError"], params is failing)

    def test_legacy_results_and_errors_are_not_stamped(self) -> None:
        start = {"name": "review_start", "arguments": START}
        failing = {"name": "review_show", "arguments": {}}
        replies = self.talk(
            HELLO,
            PING,
            request("tools/list"),
            request("tools/call", start),
            request("tools/call", failing),
        )
        for reply in replies:
            self.assertFalse(set(STAMP) & set(reply["result"]))
        (error,) = self.talk(modern("tools/call", {"name": "unknown"}))
        self.refuses(error, -32602)
        self.assertNotIn("resultType", json.dumps(error))

    def test_ping_was_removed(self) -> None:
        refused, pong = self.talk(modern("ping"), PING)
        self.refuses(refused, -32601)
        self.assertEqual(pong, PONG)

    def test_discover_is_modern_only(self) -> None:
        for reply in self.talk(request("server/discover"), HELLO, request("server/discover"))[::2]:
            self.assertIn(VERSION, self.refuses(reply, -32602)["message"])

    def test_list_carries_cache_hints(self) -> None:
        result = self.talk(modern("tools/list"))[0]["result"]
        self.assertEqual(set(result), {"tools", "ttlMs", "cacheScope", *STAMP})
        self.assertEqual((result["ttlMs"], result["cacheScope"]), (TTL_MS, "private"))

    def test_requests_leave_legacy_state_alone(self) -> None:
        opened = modern("initialize", {"protocolVersion": "2025-11-25"})
        replies = self.talk(modern("tools/list"), opened, request("tools/list"))
        self.assertIn("result", replies[0])
        self.refuses(replies[1], -32602)
        self.refuses(replies[2], -32602)

    def test_unsupported_versions_say_what_works(self) -> None:
        for version in ("2025-11-25", "2099-01-01", "x" * 32):
            with self.subTest(version=version):
                # The version is checked before the method, so an unknown one gets this too.
                for method in ("tools/list", "ping", "resources/list"):
                    message = request(method, {"_meta": META | {VERSION: version}})
                    error = self.refuses(self.talk(HELLO, message)[1], -32022)
                    self.assertEqual(
                        error["data"], {"supported": ["2026-07-28"], "requested": version}
                    )

    def test_both_protocol_keys_come_before_the_version(self) -> None:
        for meta in (
            {VERSION: "2026-07-28"},
            {VERSION: "2099-01-01"},
            {CAPABILITIES: {}},
            {CAPABILITIES: {}, CLIENT: {"name": "test", "version": "1"}},
        ):
            for method in ("tools/list", "server/discover", "ping", "resources/list"):
                with self.subTest(method=method, meta=meta):
                    reply = self.talk(HELLO, request(method, {"_meta": meta}))[1]
                    message = self.refuses(reply, -32602)["message"]
                    self.assertIn(VERSION, message)
                    self.assertIn(CAPABILITIES, message)

    def test_other_metadata_stays_legacy(self) -> None:
        params = {"_meta": {"progressToken": 1}}
        result = self.talk(HELLO, request("tools/list", params))[1]["result"]
        self.assertEqual(set(result), {"tools"})

    def test_malformed_metadata(self) -> None:
        cases = [META | {VERSION: bad} for bad in (None, 7, "", "x" * 33, "2026 07", "a\n")]
        cases += [META | {CAPABILITIES: bad} for bad in (None, [], "tools")]
        cases += [{VERSION: "2099-01-01", CAPABILITIES: []}]
        cases += [META | {CLIENT: bad} for bad in (None, [], "client", {}, {"name": "test"})]
        cases += [META | {CLIENT: {"name": "test", "version": 1}}]
        cases += [[], None, "text"]
        for method in ("tools/list", "server/discover"):
            for meta in cases:
                with self.subTest(method=method, meta=meta):
                    reply = self.talk(HELLO, request(method, {"_meta": meta}))[1]
                    self.refuses(reply, -32602)

    def test_client_info_is_optional(self) -> None:
        meta = META | {CLIENT: {"name": "test", "version": "1"}}
        self.assertIn("result", self.talk(request("tools/list", {"_meta": meta}))[0])

    def test_valid_optional_metadata(self) -> None:
        levels = ["alert", "critical", "debug", "emergency", "error", "info", "notice", "warning"]
        known = ("roots", "experimental", "extensions", "sampling", "elicitation")
        cases = [{LOG_LEVEL: level} for level in levels]
        cases += [{"progressToken": token} for token in ("", "a", 0, -1)]
        cases += [{CAPABILITIES: {name: {}}} for name in known]
        cases += [{CAPABILITIES: {name: {"nested": 1} for name in known}}]
        cases += [{CAPABILITIES: {"later": value}} for value in (True, None, [])]
        for extra in cases:
            with self.subTest(extra=extra):
                (reply,) = self.talk(request("tools/list", {"_meta": META | extra}))
                self.assertEqual(set(reply["result"]), {"tools", "ttlMs", "cacheScope", *STAMP})

    def test_malformed_optional_metadata(self) -> None:
        cases = [
            ({LOG_LEVEL: bad}, LOG_LEVEL)
            for bad in (None, True, 1, "", "INFO", MARKER, [MARKER], {MARKER: 1})
        ]
        cases += [
            ({"progressToken": bad}, "progressToken")
            for bad in (None, True, False, 1.5, [MARKER], {MARKER: 1})
        ]
        cases += [
            ({CAPABILITIES: {name: bad}}, name)
            for name in ("roots", "experimental", "extensions", "sampling", "elicitation")
            for bad in (None, True, 1, MARKER, [MARKER])
        ]
        for extra, key in cases:
            with self.subTest(extra=extra):
                (reply,) = self.talk(request("tools/list", {"_meta": META | extra}))
                self.assertIn(key, self.refuses(reply, -32602)["message"])
                self.assertNotIn(MARKER, json.dumps(reply))

    def test_optional_metadata_is_not_checked_for_legacy(self) -> None:
        meta = {LOG_LEVEL: [MARKER], "progressToken": True}
        result = self.talk(HELLO, request("tools/list", {"_meta": meta}))[1]["result"]
        self.assertEqual(set(result), {"tools"})

    def test_unsupported_version_comes_before_optional_metadata(self) -> None:
        for extra in (
            {LOG_LEVEL: "later"},
            {"progressToken": None},
            {CAPABILITIES: {"roots": True}},
        ):
            with self.subTest(extra=extra):
                meta = META | extra | {VERSION: "2099-01-01"}
                self.refuses(self.talk(request("tools/list", {"_meta": meta}))[0], -32022)


class ToolTest(McpCase):
    def test_exact_names(self) -> None:
        self.assertEqual([tool["name"] for tool in self.tools()], TOOLS)
        names = [tool["name"] for tool in self.tools(model="local-model")]
        self.assertEqual(names, [*TOOLS, "review_ask"])

    def test_cursor_is_refused(self) -> None:
        replies = self.talk(
            HELLO,
            request("tools/list", {"cursor": "next"}),
            modern("tools/list", {"cursor": "next"}),
        )
        for reply in replies[1:]:
            self.refuses(reply, -32602)

    def test_schemas_are_closed_and_offer_no_control_of_the_host(self) -> None:
        def objects(schema: dict) -> list[dict]:
            found = [schema] if schema["type"] == "object" else []
            nested = [*schema.get("properties", {}).values()]
            nested += [schema["items"]] if "items" in schema else []
            return found + [item for child in nested for item in objects(child)]

        for tool in self.tools(model="local-model"):
            with self.subTest(tool=tool["name"]):
                self.assertEqual(set(tool), {"name", "description", "inputSchema", "annotations"})
                self.assertEqual(
                    tool["annotations"],
                    {
                        "readOnlyHint": tool["name"] in ("review_prompt", "review_show"),
                        "destructiveHint": False,
                        "openWorldHint": False,
                    },
                )
                for schema in objects(tool["inputSchema"]):
                    names = set(schema["properties"])
                    self.assertLessEqual(set(schema["required"]), names)
                    self.assertIs(schema["additionalProperties"], False)
                    self.assertFalse(names & {"model", "host", "command", "path", "timeout"})

    def test_schema_details(self) -> None:
        schemas = {tool["name"]: tool["inputSchema"] for tool in self.tools(model="local-model")}
        self.assertEqual(schemas["review_start"]["required"], ["brief", "draft"])
        self.assertEqual(schemas["review_revise"]["required"], ["id", "ticket", "draft"])
        self.assertEqual(schemas["review_close"]["required"], ["id", "ticket", "decision"])
        self.assertEqual(schemas["review_ask"]["required"], ["id", "ticket"])
        for name, actions in (
            ("review_revise", ["accept", "reject"]),
            ("review_close", ["accept", "reject", "defer"]),
        ):
            answer = schemas[name]["properties"]["answers"]["items"]["properties"]
            self.assertEqual(answer["action"]["enum"], actions)
        status = schemas["review_close"]["properties"]["expected_status"]
        self.assertEqual(status["enum"], ["reviewed", "awaiting_review"])
        self.assertNotIn("expected_status", schemas["review_revise"]["properties"])
        at = service.start(self.book, START)
        options = schemas["review_start"]["properties"]
        for name in ("mode", "max_rounds"):
            self.assertEqual(options[name]["default"], at[name])
        for name in ("id", "ticket"):
            pattern = schemas["review_close"]["properties"][name]["pattern"]
            self.assertTrue(re.search(pattern, at[name]))

    def test_text_limits_match_the_domain(self) -> None:
        limits = {tool["name"]: tool["inputSchema"]["properties"] for tool in self.tools()}
        for field in ("brief", "draft"):
            size = limits["review_start"][field]["maxLength"]
            for extra in (0, 1):
                with self.subTest(field=field, extra=extra):
                    result = self.tool("review_start", START | {field: "a" * (size + extra)})
                    self.assertIs(result["isError"], bool(extra))
        at = service.start(self.book, START)
        self.record(at, "changes", "Name the inputs.")
        close = limits["review_close"]
        decision = close["decision"]["maxLength"]
        reason = close["answers"]["items"]["properties"]["reason"]["maxLength"]
        for more, longer in ((1, 0), (0, 1), (0, 0)):  # Only the last one closes.
            with self.subTest(more=more, longer=longer):
                answer = {"action": "accept", "reason": "a" * (reason + longer)}
                arguments = {
                    "id": at["id"],
                    "ticket": at["ticket"],
                    "decision": "a" * (decision + more),
                    "answers": [answer],
                }
                result = self.tool("review_close", arguments)
                self.assertIs(result["isError"], bool(more or longer))

    def record(self, at: dict, verdict: str, *concerns: str) -> dict:
        """Store a reply the way the CLI does."""
        data = {
            "ticket": at["ticket"],
            "verdict": verdict,
            "summary": "Checked both branches.",
            "concerns": list(concerns),
        }
        return service.record(self.book, at["id"], data)

    def test_flow_from_start_to_close(self) -> None:
        for new in (False, True):
            with self.subTest(modern=new):
                self.flow(new)

    def flow(self, new: bool) -> None:
        def call(name: str, arguments: dict) -> dict:
            result = self.tool(name, arguments, new=new)
            value = self.value(result)
            self.assertEqual(result.get("structuredContent"), value if new else None)
            self.assertEqual("structuredContent" in result, new)
            return value

        at = call("review_start", START | {"mode": "blind"})
        sid = {"id": at["id"]}
        blind = call("review_prompt", sid)
        self.assertEqual(blind, {"prompt": self.book.prompt(at["id"])})
        self.assertIn(START["brief"], blind["prompt"])
        self.assertNotIn(START["draft"], blind["prompt"])

        self.record(at, "alternative")
        view = call("review_show", sid)
        self.assertEqual(view["draft"], START["draft"])
        self.assertEqual(view["untrusted_review"]["source"], "manual")
        self.assertEqual(view["untrusted_review"]["notice"], service.NOTICE)

        draft = "def larger(a, b): return max(a, b)"
        at = call("review_revise", sid | {"ticket": at["ticket"], "draft": draft})
        self.assertEqual((at["round"], at["phase"]), (2, "critique"))
        self.assertIn(draft, call("review_prompt", sid)["prompt"])

        self.record(at, "changes", "Name the inputs.")
        answers = [{"action": "defer", "reason": "The names are clear enough for now."}]
        done = call(
            "review_close",
            sid | {"ticket": at["ticket"], "decision": "Keep it.", "answers": answers},
        )
        self.assertEqual((done["status"], done["outcome"]), ("closed", "lead_decision"))

    def test_text_keeps_unicode_readable(self) -> None:
        at = service.start(self.book, START | {"draft": "año → year"})
        result = self.tool("review_show", {"id": at["id"]})
        self.assertIn("año → year", result["content"][0]["text"])

    def test_unusable_calls_are_protocol_errors(self) -> None:
        for params in (
            {},
            {"name": 5},
            {"name": ["review_show"]},
            {"name": "review_record", "arguments": {}},
            {"name": "review_ask", "arguments": {"id": "a" * 24, "ticket": "b" * 24}},
            {"name": "review_show", "arguments": []},
            {"name": "review_show", "arguments": None},
        ):
            with self.subTest(params=params):
                self.refuses(self.talk(HELLO, request("tools/call", params))[1], -32602)
                self.refuses(self.talk(modern("tools/call", params))[0], -32602)

    def test_missing_arguments_mean_an_empty_object(self) -> None:
        result = self.talk(modern("tools/call", {"name": "review_show"}))[0]["result"]
        self.assertIs(result["isError"], True)
        self.assertIn("JSON object with id.", result["content"][0]["text"])

    def test_every_tool_checks_field_names(self) -> None:
        for tool in self.tools(model="local-model"):
            names = tool["inputSchema"]["required"]
            for arguments in ({}, dict.fromkeys([*names, "path"], "a" * 24)):
                with self.subTest(tool=tool["name"], arguments=arguments):
                    result = self.tool(tool["name"], arguments, model="local-model")
                    self.assertIs(result["isError"], True)
                    text = result["content"][0]["text"]
                    self.assertIn("No other fields are accepted.", text)
        self.assertFalse(self.book.home.exists())

    def test_domain_failures_are_results(self) -> None:
        at = service.start(self.book, START)
        arguments = {"id": at["id"], "ticket": "0" * 24, "decision": "Ship it."}
        for new in (False, True):
            with self.subTest(modern=new):
                result = self.tool("review_close", arguments, new=new)
                expected = {"content", "isError"} | (set(STAMP) if new else set())
                self.assertEqual(set(result), expected)
                self.assertIs(result["isError"], True)
                self.assertIn("Stale or mismatched ticket.", result["content"][0]["text"])

    def test_close_can_depend_on_the_status_you_read(self) -> None:
        at = service.start(self.book, START)
        arguments = {"id": at["id"], "ticket": at["ticket"], "decision": "Keep it."}
        self.record(at, "approve")  # Arrives after the agent saw awaiting_review.
        late = self.tool("review_close", arguments | {"expected_status": "awaiting_review"})
        self.assertIs(late["isError"], True)
        self.assertEqual(self.book.get(at["id"])["status"], "reviewed")
        for bad in ("closed", MARKER, None, 1):
            with self.subTest(bad=bad):
                result = self.tool("review_close", arguments | {"expected_status": bad})
                self.assertIs(result["isError"], True)
                self.assertNotIn(MARKER, json.dumps(result))
        done = self.value(self.tool("review_close", arguments | {"expected_status": "reviewed"}))
        self.assertEqual((done["status"], done["outcome"]), ("closed", "agreed"))

    def test_null_answers_never_reach_the_journal(self) -> None:
        arguments = {"id": "a" * 24, "ticket": "b" * 24, "answers": None}
        for name, method, text in (
            ("review_revise", "revise", "draft"),
            ("review_close", "close", "decision"),
        ):
            for new in (False, True):
                with (
                    self.subTest(tool=name, modern=new),
                    mock.patch.object(Journal, method) as change,
                ):
                    result = self.tool(name, arguments | {text: "Keep it."}, new=new)
                    self.assertIs(result["isError"], True)
                    self.assertIn("answers must be an array.", result["content"][0]["text"])
                    change.assert_not_called()

    def test_show_refuses_text_blocked_after_it_was_saved(self) -> None:
        at = service.start(self.book, START | {"draft": f"Ask {MARKER} first."})
        self.book = Journal(self.book.home, blocked_terms=(MARKER,))
        for new in (False, True):
            with self.subTest(modern=new):
                result = self.tool("review_show", {"id": at["id"]}, new=new)
                self.assertIs(result["isError"], True)
                self.assertNotIn(MARKER, json.dumps(result))

    def test_system_failures_hide_details(self) -> None:
        for failure in (OSError(2, "missing", MARKER), KeyError(MARKER)):
            with (
                self.subTest(kind=type(failure).__name__),
                mock.patch("pareja.service.show", side_effect=failure),
            ):
                result = self.tool("review_show", {"id": "a" * 24})
                self.assertIs(result["isError"], True)
                self.assertEqual(result["content"][0]["text"], service.problem(failure))

    def test_handlers_leave_arguments_alone(self) -> None:
        at = service.start(self.book, START)
        arguments = {"id": at["id"], "ticket": at["ticket"], "decision": "Stop here."}
        before = dict(arguments)
        server = Server(self.book)
        reply = server.handle(
            modern("tools/call", {"name": "review_close", "arguments": arguments})
        )
        self.assertIs(reply["result"]["isError"], False)
        self.assertEqual(arguments, before)

    def test_ask_uses_the_startup_model_only(self) -> None:
        at = service.start(self.book, START)
        prompt = self.book.prompt(at["id"])
        arguments = {"id": at["id"], "ticket": at["ticket"]}
        reply = {
            "ticket": at["ticket"],
            "verdict": "approve",
            "summary": "Correct for both orders.",
            "concerns": [],
        }
        with mock.patch("pareja.ollama.review", return_value=json.dumps(reply)) as review:
            chosen = self.tool(
                "review_ask", arguments | {"model": "other"}, model="local-model", timeout=7
            )
            self.assertIs(chosen["isError"], True)
            review.assert_not_called()
            result = self.tool("review_ask", arguments, model="local-model", timeout=7)
        review.assert_called_once_with(prompt, "local-model", 7)
        value = self.value(result)
        self.assertEqual((value["status"], value["verdict"]), ("reviewed", "approve"))
        self.assertEqual(value["untrusted_review"]["source"], "ollama")


class RateLimitTest(McpCase):
    def setUp(self) -> None:
        super().setUp()
        self.now = 1000.0
        self.server = Server(self.book, clock=lambda: self.now)
        self.server.handle(HELLO)
        show = mock.patch("pareja.service.show", return_value={"fine": True})
        self.show = show.start()
        self.addCleanup(show.stop)

    def call(self, *, new: bool = False) -> dict:
        params = {"name": "review_show", "arguments": {"id": "a" * 24}}
        message = (modern if new else request)("tools/call", params)
        return self.server.handle(message)["result"]

    def fill(self) -> None:
        for number in range(MAX_CALLS):
            self.assertIs(self.call(new=bool(number % 2))["isError"], False)
        self.assertEqual(self.show.call_count, MAX_CALLS)

    def test_a_full_window_refuses_calls_in_both_protocols(self) -> None:
        self.fill()
        for new in (False, True):
            with self.subTest(modern=new):
                result = self.call(new=new)
                self.assertIs(result["isError"], True)
                self.assertIn(f"Wait {WINDOW} s", result["content"][0]["text"])
                self.assertEqual("resultType" in result, new)
        self.assertEqual(self.show.call_count, MAX_CALLS)

    def test_refused_calls_do_not_extend_the_wait(self) -> None:
        self.fill()
        self.now += WINDOW - 0.5
        for _ in range(3):
            self.assertIn("Wait 1 s", self.call()["content"][0]["text"])
        self.now += 0.5
        self.assertIs(self.call()["isError"], False)

    def test_the_window_slides(self) -> None:
        self.call()
        self.now += WINDOW / 2
        for _ in range(MAX_CALLS - 1):
            self.call()
        self.assertIs(self.call()["isError"], True)
        self.now += WINDOW / 2  # Only the first call has left the window.
        self.assertIs(self.call()["isError"], False)
        self.assertIs(self.call()["isError"], True)

    def test_only_calls_to_known_tools_count(self) -> None:
        for _ in range(MAX_CALLS + 1):
            self.server.handle(modern("tools/list"))
            self.server.handle(modern("tools/call", {"name": "unknown"}))
        self.assertIs(self.call()["isError"], False)


if __name__ == "__main__":
    unittest.main()
