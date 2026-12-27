"""Exercise the standard library HTTP parser over synthetic, in-memory sockets."""

import io
import json
import os
import socket
import unittest
from unittest.mock import patch

from pareja import ollama

_LOCAL = {"model_info": {"general.architecture": "test"}}
_TEXT = '{"summary":"Check the empty input case. ✓"}'
_OK = {
    "done": True,
    "done_reason": "stop",
    "message": {"role": "assistant", "content": _TEXT, "thinking": "discard this"},
}
_PROMPT = "Review this fictional change. Return JSON.\n¿Listo?"


def _wire(payload, *, status=200, content_type="application/json", size=None, extra=""):
    body = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
    length = len(body) if size is None else size
    header = (
        f"HTTP/1.1 {status} Test\r\n"
        f"Content-Type: {content_type}\r\nContent-Length: {length}\r\n"
        f"Connection: close\r\n{extra}\r\n"
    )
    return header.encode() + body


class _Socket:
    def __init__(self, response):
        self.response = response
        self.request = bytearray()
        self.closed = False

    def setsockopt(self, *args):
        pass

    def sendall(self, data):
        self.request.extend(data)

    def makefile(self, mode):
        return io.BytesIO(self.response)

    def close(self):
        self.closed = True

    def unpack(self):
        header, body = bytes(self.request).split(b"\r\n\r\n", 1)
        return header.decode("ascii"), json.loads(body)


class OllamaTests(unittest.TestCase):
    def setUp(self):
        stub = patch("socket.create_connection", side_effect=AssertionError("unexpected network"))
        self.connect = stub.start()
        self.addCleanup(stub.stop)

    def queue(self, *responses):
        sockets = [_Socket(r if isinstance(r, bytes) else _wire(r)) for r in responses]
        self.connect.reset_mock()
        self.connect.side_effect = sockets
        return sockets

    def test_only_local_metadata_then_chat(self):
        show, chat = self.queue(_LOCAL, _wire(_OK, content_type="application/json; charset=utf-8"))
        env = {
            "HTTP_PROXY": "http://example.invalid",
            "OLLAMA_HOST": "https://example.invalid",
            "OLLAMA_API_KEY": "fictional",
        }
        with patch.dict(os.environ, env):
            self.assertEqual(ollama.review(_PROMPT, "team/model:4b"), _TEXT)
        self.assertEqual(self.connect.call_count, 2)
        for call in self.connect.call_args_list:
            self.assertEqual(call.args[0], ("127.0.0.1", 11434))
            self.assertTrue(0 < call.args[1] <= 120)
        headers, metadata = show.unpack()
        self.assertTrue(headers.startswith("POST /api/show "))
        self.assertEqual(metadata, {"model": "team/model:4b:local"})
        headers, request = chat.unpack()
        self.assertTrue(headers.startswith("POST /api/chat "))
        self.assertIn("Host: 127.0.0.1:11434", headers)
        self.assertNotIn("Authorization", headers)
        self.assertNotIn("fictional", headers)
        self.assertEqual(request["model"], metadata["model"])
        self.assertEqual(request["messages"], [{"role": "user", "content": _PROMPT}])
        self.assertEqual(request["format"], "json")
        self.assertIs(request["stream"], False)
        self.assertIs(request["truncate"], False)
        self.assertIs(request["shift"], False)
        self.assertEqual(request["options"]["num_predict"], 4096)
        self.assertNotIn("tools", request)
        self.assertTrue(show.closed and chat.closed)

    def test_explicit_local_source_is_idempotent(self):
        show, _ = self.queue(_LOCAL, _OK)
        ollama.review(_PROMPT, "model:3.1-q4_K_M:local")
        self.assertEqual(show.unpack()[1]["model"], "model:3.1-q4_K_M:local")

    def test_bad_arguments_never_connect(self):
        for model in (
            "",
            None,
            3,
            "a" * 129,
            "x:Cloud",
            "x:3b-cloud",
            "x:3b:CLOUD:local",
            "x:3b-cloud:local",
            "x:local:local",
            "x:cloud:local",
            "x:12:34",
            "foo:bar\n",
            "../x",
            "/x",
            "https://example.invalid/x",
            "host:80/x",
        ):
            with self.subTest(model=model), self.assertRaises(RuntimeError):
                ollama.review(_PROMPT, model)
        for timeout in (True, 1.5, 0, -1, 601, None):
            with self.subTest(timeout=timeout), self.assertRaises(RuntimeError):
                ollama.review(_PROMPT, "x", timeout)
        for prompt in ("", " ", None, 42, "é" * 65537, "\ud800", "\x00" * 65536):
            with self.assertRaises(RuntimeError):
                ollama.review(prompt, "x")
        self.connect.assert_not_called()

    def test_preflight_refuses_aliases_and_uncertain_metadata(self):
        for metadata in (
            {**_LOCAL, "remote_host": "https://example.invalid"},
            {**_LOCAL, "remote_model": "cloud"},
            {},
            {"model_info": {}},
            {"model_info": True},
            {"model_info": None},
            {"error": _PROMPT},
            [],
        ):
            with self.subTest(metadata=metadata):
                (show,) = self.queue(metadata)
                with self.assertRaises(RuntimeError) as error:
                    ollama.review(_PROMPT, "model")
                self.assertNotIn(_PROMPT, str(error.exception))
                self.assertNotIn(b"fictional", show.request)
                self.assertTrue(show.closed)
                self.assertEqual(self.connect.call_count, 1)

    def test_no_redirect_retry_or_leaked_server_message(self):
        for status in (301, 302, 307, 308, 401, 404, 429, 500):
            with self.subTest(status=status):
                redirect = "Location: https://example.invalid\r\n"
                wire = _wire({"error": _PROMPT}, status=status, extra=redirect)
                _, chat = self.queue(_LOCAL, wire)
                with self.assertRaises(RuntimeError) as error:
                    ollama.review(_PROMPT, "model")
                self.assertNotIn("fictional", str(error.exception))
                self.assertTrue(chat.closed)
                self.assertEqual(self.connect.call_count, 2)

    def test_invalid_framing_size_encoding_and_json(self):
        for wire in (
            _wire(_OK, content_type="text/html"),
            _wire(_OK, size=1_000_000),
            _wire(b"", size=2**24),
            _wire(b"\xff"),
            _wire(b"["),
            _wire(b"[" * 20000 + b"]" * 20000),
            _wire(b'{"done":false,"done":true}'),
            _wire(b'{"done":true,"score":NaN}'),
            _wire({"error": "fictional", **_OK}),
            b"fictional\r\n\r\n",
        ):
            self.queue(_LOCAL, wire)
            with self.assertRaises(RuntimeError) as error:
                ollama.review(_PROMPT, "x")
            self.assertNotIn("fictional", str(error.exception))

    def test_limit_even_without_content_length(self):
        header = b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nConnection: close\r\n\r\n"
        self.queue(_LOCAL, header + b" " * (ollama._MAX_RESPONSE + 1))
        with self.assertRaisesRegex(RuntimeError, "too large"):
            ollama.review(_PROMPT, "x")

    def test_complete_chunked_http_body(self):
        body = json.dumps(_OK).encode()
        header = (
            b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
            b"Transfer-Encoding: chunked\r\n\r\n"
        )
        chunks = b"".join(b"%x\r\n%s\r\n" % (len(chunk), chunk) for chunk in (body[:8], body[8:]))
        self.queue(_LOCAL, header + chunks + b"0\r\n\r\n")
        self.assertEqual(ollama.review(_PROMPT, "x"), _TEXT)

    def test_exact_utf8_limits_are_accepted(self):
        text = "é" * (ollama._MAX_CONTENT // 2)
        self.queue(_LOCAL, {**_OK, "message": {"role": "assistant", "content": text}})
        self.assertEqual(ollama.review("é" * (ollama._MAX_PROMPT // 2), "x"), text)

    def test_reject_incomplete_non_text_or_remote_review(self):
        for update in (
            {"done": False},
            {"done": 1},
            {"done_reason": "length"},
            {"message": "no envelope"},
            {"remote_model": "unexpected"},
            {"message": {"role": "user", "content": "echo"}},
            {"message": {**_OK["message"], "tool_calls": [{"name": "unexpected"}]}},
            *(
                {"message": {"role": "assistant", "content": value}}
                for value in (None, {}, "", "  ", "\ud800", "é" * 32769)
            ),
        ):
            self.queue(_LOCAL, {**_OK, **update})
            with self.assertRaises(RuntimeError):
                ollama.review(_PROMPT, "x")

    def test_network_errors_have_fixed_messages(self):
        for exc in (TimeoutError(_PROMPT), ConnectionError(_PROMPT)):
            self.connect.side_effect = exc
            with self.assertRaises(RuntimeError) as error:
                ollama.review(_PROMPT, "x")
            self.assertNotIn("fictional", str(error.exception))

    def test_shared_deadline_stops_before_chat(self):
        self.queue(_LOCAL)
        with patch.object(ollama, "time") as clock:
            clock.monotonic.side_effect = [0, 0, 0, 0.8, 0.9, 1.1]
            with self.assertRaisesRegex(RuntimeError, "timed out"):
                ollama.review(_PROMPT, "x", timeout=1)
        self.assertEqual(self.connect.call_count, 1)

    def test_stalled_response_is_interrupted_without_opening_a_port(self):
        # A long socket timeout makes this exercise the separate deadline timer.
        client, peer = socket.socketpair()
        with client, peer:
            client.settimeout(5)
            peer.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n")

            def connect_without_tcp(connection):
                connection.sock = client

            with (
                patch.object(ollama.http.client.HTTPConnection, "connect", connect_without_tcp),
                self.assertRaisesRegex(RuntimeError, "timed out"),
            ):
                ollama.review(_PROMPT, "x", timeout=1)
            self.assertEqual(client.fileno(), -1)
