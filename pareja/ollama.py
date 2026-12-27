"""A bounded, loopback-only transport for a single Ollama review."""

import http.client
import json
import re
import socket
import threading
import time
from contextlib import suppress
from typing import Any, NoReturn

_NAME = r"[A-Za-z0-9][A-Za-z0-9_.-]*"
_MODEL = re.compile(rf"(?:{_NAME}/)?{_NAME}(?::{_NAME})?")
_MAX_PROMPT = 128 * 1024
_MAX_REQUEST = 256 * 1024
_MAX_RESPONSE = 1024 * 1024
_MAX_CONTENT = 64 * 1024
_INVALID = "Ollama returned an invalid response."
_TIMEOUT = "The local Ollama review timed out."
_BAD_PROMPT = "Provide a non-empty UTF-8 prompt up to 128 KiB."


def validate_model(model: str) -> str:
    if not isinstance(model, str) or not 1 <= len(model) <= 128:
        raise RuntimeError("Provide a local Ollama model name.")
    base = model[:-6] if model.lower().endswith(":local") else model
    if (
        not _MODEL.fullmatch(base)
        or base.lower().endswith(":local")
        or re.search(r"(?:^|[.:/_-])cloud(?:[.:/_-]|$)", base, re.IGNORECASE)
    ):
        raise RuntimeError("Only local Ollama model names and tags are supported.")
    return base + ":local"


def _remaining(deadline: float) -> float:
    seconds = deadline - time.monotonic()
    if seconds <= 0:
        raise RuntimeError(_TIMEOUT)
    return seconds


def _interrupt(sock: socket.socket) -> None:
    # A peer that drips bytes can continually reset a per-operation timeout.
    with suppress(OSError):
        sock.shutdown(socket.SHUT_RDWR)


def _unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise RuntimeError(_INVALID)
        result[key] = value
    return result


def _invalid_constant(_: str) -> NoReturn:
    raise RuntimeError(_INVALID)


def _encode(payload: dict[str, Any]) -> bytes:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    if len(body) > _MAX_REQUEST:
        raise RuntimeError("Ollama request is too large.")
    return body


def _post(path: str, body: bytes, deadline: float) -> dict[str, Any]:
    # HTTPConnection handles neither proxy discovery nor redirect following.
    conn = http.client.HTTPConnection("127.0.0.1", 11434, timeout=_remaining(deadline))
    timer = None
    try:
        conn.connect()
        if conn.sock is None:
            raise RuntimeError("Could not reach the local Ollama server.")
        timer = threading.Timer(_remaining(deadline), _interrupt, (conn.sock,))
        timer.daemon = True
        timer.start()
        headers = {"Content-Type": "application/json", "Connection": "close"}
        conn.request("POST", path, body=body, headers=headers)
        with conn.getresponse() as response:
            _remaining(deadline)
            if response.status == 404:
                raise RuntimeError("Local model unavailable. Check the tag and Ollama version.")
            if response.status != 200:
                raise RuntimeError("The local Ollama server rejected the request.")
            if response.headers.get_content_type() != "application/json":
                raise RuntimeError(_INVALID)
            expected = response.length
            if expected is not None and expected > _MAX_RESPONSE:
                raise RuntimeError("Ollama response is too large.")
            data = response.read(_MAX_RESPONSE + 1)
            _remaining(deadline)
            if len(data) > _MAX_RESPONSE:
                raise RuntimeError("Ollama response is too large.")
            if expected is not None and len(data) != expected:
                raise RuntimeError(_INVALID)
    finally:
        if timer is not None:
            timer.cancel()
        conn.close()
    result = json.loads(
        data.decode("utf-8"), object_pairs_hook=_unique, parse_constant=_invalid_constant
    )
    if not isinstance(result, dict) or "error" in result:
        raise RuntimeError(_INVALID)
    if any(result.get(key, "") != "" for key in ("remote_host", "remote_model")):
        raise RuntimeError("Ollama reported a remote model. Choose a local model.")
    return result


def review(prompt: str, model: str, timeout: int = 120) -> str:
    """Return assistant text. The caller validates the review against its own schema."""
    if type(timeout) is not int or not 1 <= timeout <= 600:
        raise RuntimeError("Timeout must be a whole number from 1 to 600 seconds.")
    if not isinstance(prompt, str) or len(prompt) > _MAX_PROMPT or not prompt.strip():
        raise RuntimeError(_BAD_PROMPT)
    try:
        if len(prompt.encode("utf-8")) > _MAX_PROMPT:
            raise RuntimeError(_BAD_PROMPT)
    except UnicodeEncodeError:
        raise RuntimeError(_BAD_PROMPT) from None
    deadline = time.monotonic() + timeout
    name = validate_model(model)
    try:
        body = _encode(
            {
                "model": name,
                "messages": [{"role": "user", "content": prompt}],
                "format": "json",
                "stream": False,
                "truncate": False,
                "shift": False,
                "options": {"num_predict": 4096},
            }
        )
        # Check aliases before sending the prompt. Never retry without :local.
        info = _post("/api/show", _encode({"model": name}), deadline)
        if not isinstance(info.get("model_info"), dict) or not info["model_info"]:
            raise RuntimeError("Ollama could not confirm local model metadata.")
        reply = _post("/api/chat", body, deadline)
        message = reply.get("message")
        if (
            reply.get("done") is not True
            or reply.get("done_reason", "stop") != "stop"
            or not isinstance(message, dict)
            or message.get("role") != "assistant"
            or message.get("tool_calls")
        ):
            raise RuntimeError("Ollama did not complete a text review.")
        text = message.get("content")
        if not isinstance(text, str) or not text.strip():
            raise RuntimeError("Ollama returned an empty or invalid review.")
        if len(text.encode("utf-8")) > _MAX_CONTENT:
            raise RuntimeError("Ollama review exceeds 64 KiB.")
        _remaining(deadline)
        return text
    except TimeoutError:
        raise RuntimeError(_TIMEOUT) from None
    except (OSError, http.client.HTTPException):
        error = _TIMEOUT if time.monotonic() >= deadline else "Could not reach local Ollama."
        raise RuntimeError(error) from None
    except (ValueError, RecursionError, OverflowError):
        raise RuntimeError(_INVALID) from None
