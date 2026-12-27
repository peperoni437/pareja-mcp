"""Offline regression checks for the optional author ZIP. Uses only synthetic data.

Use Python 3.10+ with SQLite on macOS or Linux. No Claude conversation is started.
Pass --validate for the optional local Claude Code manifest validator.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
BUILDER = HERE / "build_plugin.py"
DEFAULT_SOURCE = HERE.parents[1]
SOURCE = DEFAULT_SOURCE
VALIDATE = False
ZIP_NAME = "pareja-author-0.1.0.zip"
ZIP_DIGEST = "b1917e5dea6875956f5ff7670eb29e2a1abfd9b08542d505b3c99e295ddd08f2"
PYTHON = [sys.executable, "-I", "-S", "-B"]
BAD = "NeverRepeatThisFixtureText"
ID = "0" * 24
A = b"\xef\xbb\xbf# promedio de caf\xc3\xa9\r\nreturn sum(xs) / len(xs)\r\n"
B = A.replace(b" / len(xs)", b" / len(xs) if xs else None")
BRIEF = "Return the arithmetic mean or None when the list is empty."


def wire(data):
    return json.dumps(data, ensure_ascii=False).encode() + b"\n"


def private_env(folder):
    return {
        "HOME": str(folder),
        "USERPROFILE": str(folder),
        "TMPDIR": str(folder),
        "TMP": str(folder),
        "TEMP": str(folder),
        "PYTHONNOUSERSITE": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
        "PATH": str(Path(sys.executable).parent) + ":" + os.defpath,
        "CLAUDE_CONFIG_DIR": str(folder / "empty-profile"),
        "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
        "DISABLE_AUTOUPDATER": "1",
        "DISABLE_TELEMETRY": "1",
        "DISABLE_ERROR_REPORTING": "1",
        "ENABLE_CLAUDEAI_MCP_SERVERS": "false",
    }


class Check(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="pareja test é ")
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.home = self.base / "clean user"
        self.home.mkdir(mode=0o700)
        self.cwd = self.base / "empty worktree"
        self.cwd.mkdir()
        self.env = private_env(self.home)
        # Build in a private directory. Never run a file left in dist by a previous build.
        self.zip = self.base / ZIP_NAME
        self.invoke([*PYTHON, str(BUILDER), str(SOURCE), "--output", str(self.zip)])
        self.assertEqual(hashlib.sha256(self.zip.read_bytes()).hexdigest(), ZIP_DIGEST)
        self.root = self.base / "plugin home á"
        with zipfile.ZipFile(self.zip) as archive:
            modules = sorted(name for name in archive.namelist() if name.startswith("pareja/"))
            self.assertEqual(len(modules), 12)
            self.assertTrue(all(re.fullmatch(r"pareja/[a-z_]+[.]py", name) for name in modules))
            self.upstream = ["LICENSE", *modules]
            files = sorted(
                [
                    *self.upstream,
                    ".claude-plugin/plugin.json",
                    ".claude-plugin/icon.png",
                    "__main__.py",
                    "README.md",
                ]
            )
            self.assertEqual(archive.namelist(), files)
            self.assertIsNone(archive.testzip())
            for name in files:
                path = self.root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(archive.read(name))
        self.manifest = json.loads((self.root / ".claude-plugin/plugin.json").read_bytes())
        self.server = self.manifest["mcpServers"]["pareja"]

    def invoke(self, cmd, *, env=None, original=b"", expected=0, cwd=None):
        proc = subprocess.run(
            cmd,
            cwd=cwd or self.cwd,
            env=self.env if env is None else env,
            input=original,
            check=False,
            capture_output=True,
            timeout=18,
        )
        self.assertEqual(
            proc.returncode, expected, (cmd[0], proc.stderr[-400:], proc.stdout[-250:])
        )
        self.assertNotIn(BAD.encode(), proc.stderr + proc.stdout)
        self.assertNotIn(b"Traceback", proc.stderr)
        if expected == 2:
            self.assertFalse(proc.stdout)
            self.assertTrue(proc.stderr)
        return proc.stdout

    def cli(self, *args, **kw):
        return self.invoke([*PYTHON, str(self.zip), *args], **kw)

    def cli_json(self, *args, body=None, **kw):
        if body is not None:
            kw["original"] = wire(body)
        return json.loads(self.cli(*args, **kw))

    def init(self):
        p = Path(self.cli("init").decode().strip())
        self.assertTrue(p.is_absolute())
        self.assertEqual(p.parent, self.home)
        self.assertTrue(p.name.startswith("pareja-author-"))
        self.assertEqual(p.stat().st_mode & 0o777, 0o700)
        self.assertEqual((p / ".pareja-author").stat().st_mode & 0o777, 0o600)
        self.env["PAREJA_HOME"] = str(p)
        return p

    def server_command(self):
        return [
            self.server["command"],
            *[a.replace("${CLAUDE_PLUGIN_ROOT}", str(self.root)) for a in self.server["args"]],
        ]

    def rpc(self, *calls, version="2025-11-25", invalid=False):
        requests = [
            {
                "method": "initialize",
                "id": 1,
                "params": {
                    "protocolVersion": version,
                    "clientInfo": {"name": "offline-check", "version": "1"},
                    "capabilities": {},
                },
            },
            {"method": "notifications/initialized"},
            {"id": 2, "method": "tools/list", "params": {}},
        ]
        for n, (name, args) in enumerate(calls, start=3):
            requests.append(
                {"id": n, "method": "tools/call", "params": {"name": name, "arguments": args}}
            )
        payload = b"".join(wire(dict(req, jsonrpc="2.0")) for req in requests)
        raw = self.invoke(self.server_command(), original=payload)
        replies = [json.loads(line) for line in raw.splitlines()]
        self.assertEqual([x["id"] for x in replies], list(range(1, 3 + len(calls))))
        self.assertEqual(replies[0]["result"]["protocolVersion"], version)
        listing = replies[1]["result"]["tools"]
        self.assertEqual(
            {tool["name"] for tool in listing},
            {"review_start", "review_show", "review_prompt", "review_revise", "review_close"},
        )
        self.assertEqual(len(listing), 5)
        if invalid:
            self.assertEqual(len(replies), 3)
            self.assertEqual(replies[2]["error"]["code"], -32602)
            return []
        return [entry["result"] for entry in replies[2:]]

    def call(self, name, *, error=False, **args):
        result = self.rpc((name, args))[0]
        self.assertEqual(result.get("isError", False), error)
        text = result["content"][0]["text"]
        self.assertNotIn(BAD, text)
        if not error:
            return json.loads(text)

    def test_exact_package(self):
        self.assertEqual(set(self.manifest["mcpServers"]), {"pareja"})
        self.assertFalse(
            {"hooks", "skills", "agents", "userConfig", "commands"} & set(self.manifest)
        )
        self.assertEqual(self.server["command"], "python3")
        self.assertEqual(
            self.server["args"], ["-I", "-S", "-B", "${CLAUDE_PLUGIN_ROOT}/__main__.py", "serve"]
        )
        self.assertEqual(set(self.server["env"]), {"PAREJA_HOME", "PAREJA_BLOCKED_TERMS"})
        for name in self.upstream:
            self.assertEqual((self.root / name).read_bytes(), (SOURCE / name).read_bytes())
        with zipfile.ZipFile(self.zip) as archive:
            for info in archive.infolist():
                self.assertEqual(info.compress_type, zipfile.ZIP_STORED)
                self.assertEqual(info.date_time, (1980, 1, 1, 0, 0, 0))
                self.assertEqual(info.external_attr >> 16, stat.S_IFREG | 0o644)
        source = self.base / "copy of v0.1.0"
        (source / "pareja").mkdir(parents=True)
        for name in self.upstream:
            shutil.copyfile(SOURCE / name, source / name)
        (source / ".env").write_text(BAD)
        (source / "pareja/not_part_of_build.py").write_text(BAD)
        out = self.base / "rebuilt.zip"
        build = [*PYTHON, str(BUILDER), str(source), "--output", str(out)]
        self.invoke(build)
        self.assertEqual(out.read_bytes(), self.zip.read_bytes())
        self.invoke([*build, "--check"])
        out.write_bytes(out.read_bytes()[:-1])
        self.invoke([*build, "--check"], expected=2)
        (source / "pareja/core.py").write_bytes(b"changed")
        self.invoke(build, expected=2)
        (source / "pareja/core.py").unlink()
        (source / "pareja/core.py").symlink_to(SOURCE / "pareja/core.py")
        self.invoke(build, expected=2)

    def test_without_journal(self):
        self.assertEqual(self.cli("--version").strip(), b"pareja 0.1.0")
        for ending, title in (
            ("agreed", "Agreed"),
            ("unreviewed", "Unreviewed"),
            ("lead_decision", "Lead decision"),
        ):
            report = self.cli("demo", "--ending", ending)
            self.assertIn(f"**Outcome** {title}".encode(), report)
        self.assertIn(b"email", self.cli("check", original=b"person@demo.test", expected=1))
        self.assertEqual(self.cli("redact", original=b"person@demo.test"), b"[REDACTED:email]")
        self.assertTrue(self.cli("revise", "--help"))
        self.assertTrue(self.cli("serve", "--help"))
        self.assertFalse(list(self.home.iterdir()))

    def test_never_select_a_default_or_unrelated_directory(self):
        normal = self.home / ".pareja"
        normal.mkdir(mode=0o700)
        sentinel = normal / "reviews.sqlite3"
        sentinel.write_bytes(b"unrelated database sentinel")
        session = self.init()
        copy = self.home / "pareja-author-copy"
        copy.mkdir(mode=0o700)
        shutil.copy(session / ".pareja-author", copy / ".pareja-author")
        linked = self.home / "pareja-author-link"
        linked.symlink_to(session, target_is_directory=True)
        link_marker = self.home / "pareja-author-linkmarker"
        link_marker.mkdir(mode=0o700)
        (link_marker / ".pareja-author").symlink_to(session / ".pareja-author")
        for raw in (
            None,
            "",
            "~/.pareja",
            "${PAREJA_HOME}",
            "relative/pareja-author-missing",
            str(self.home),
            str(normal),
            str(copy),
            str(linked),
            str(link_marker),
            str(session) + "/../" + session.name,
            str(session / "missing"),
        ):
            env = self.env.copy()
            if raw is None:
                del env["PAREJA_HOME"]
            else:
                env["PAREJA_HOME"] = raw
            self.cli("capture", expected=2, env=env, original=A)
            self.invoke(self.server_command(), expected=2, env=env)
        self.cli("init", expected=2, env=self.env | {"TMPDIR": str(normal)})
        self.assertEqual(sentinel.read_bytes(), b"unrelated database sentinel")
        self.assertEqual(list(normal.iterdir()), [sentinel])
        self.assertEqual(list(self.home.rglob("*.sqlite3")), [sentinel])
        self.assertEqual(list(self.cwd.iterdir()), [])

    def test_no_model_adapter_or_hidden_state(self):
        self.init()
        for args in (
            ["ask"],
            ["ask", ID, "--model", "local", "--ticket", ID],
            ["serve", "--ollama-model", "local"],
            ["serve", "--ollama-model=local"],
            ["serve", "--timeout", "1"],
            ["--", "ask"],
            [BAD],
        ):
            self.cli(*args, expected=2)
        self.rpc()
        self.rpc(version="2025-06-18")
        self.assertFalse(list(self.home.rglob("*.sqlite3")))
        self.assertFalse(list(self.root.rglob("__pycache__")))

    def test_blind_then_critique_and_revision_between_clients(self):
        session = self.init()
        started = self.call(
            "review_start", mode="blind", brief=BRIEF, draft=A.decode(), max_rounds=3
        )
        sid = started["id"]
        prompt = self.cli("prompt", sid).decode()
        self.assertIn(BRIEF, prompt)
        self.assertNotIn(sid, prompt)
        self.assertNotIn("sum(xs)", prompt)
        self.assertNotIn("caf", prompt)
        self.assertEqual(self.call("review_prompt", id=sid)["prompt"], prompt.rstrip("\n"))
        shown = self.call("review_show", id=sid)
        self.assertEqual(shown, self.cli_json("show", sid))
        self.assertEqual(shown["draft"].encode(), A)
        self.rpc(("review_record", {"id": sid}), invalid=True)
        self.cli_json(
            "record",
            sid,
            body={
                "ticket": started["ticket"],
                "verdict": "alternative",
                "summary": "Check the list before dividing by its length.",
                "concerns": [],
            },
        )
        current = self.call("review_revise", id=sid, ticket=started["ticket"], draft=A.decode())
        self.assertNotEqual(started["ticket"], current["ticket"])
        self.assertEqual(current["round"], 2)
        self.assertIn("sum(xs)", self.call("review_prompt", id=sid)["prompt"])
        review = {
            "ticket": current["ticket"],
            "verdict": "changes",
            "summary": "An empty list fails.",
            "concerns": ["Avoid division by zero.", "Should we round the mean?"],
        }
        self.cli_json("record", sid, body=review)
        self.assertEqual(
            self.call("review_show", id=sid)["untrusted_review"]["concerns"], review["concerns"]
        )
        path = session / "respuestas ñ.json"
        response = {
            "ticket": current["ticket"],
            "answers": [
                {"action": "accept", "reason": "Return None."},
                {"action": "reject", "reason": "Keep the requested precision."},
            ],
        }
        path.write_bytes(wire(response))
        third = self.cli_json("revise", sid, "--response-file", str(path), original=B)
        self.assertEqual(third["round"], 3)
        self.assertEqual(len({s["ticket"] for s in (started, current, third)}), 3)
        self.cli("revise", sid, "--response-file", str(path), original=B, expected=2)
        material = json.loads(
            self.call("review_prompt", id=sid)["prompt"].split("\n\nMaterial\n")[-1]
        )
        self.assertEqual(material["draft"].encode(), B)
        self.assertEqual(
            material["disposition"],
            [dict(concern=c, **a) for c, a in zip(review["concerns"], response["answers"])],
        )
        self.cli_json(
            "record",
            sid,
            body={
                "ticket": third["ticket"],
                "verdict": "approve",
                "summary": "Synthetic harness only. Empty list now returns None.",
                "concerns": [],
            },
        )
        self.call(
            "review_close",
            id=sid,
            ticket=third["ticket"],
            expected_status="awaiting_review",
            decision="Stale",
            error=True,
        )
        self.assertEqual(
            self.cli_json("verify", sid, original=B, expected=1)["reasons"], ["not_closed"]
        )
        close = self.call(
            "review_close",
            id=sid,
            ticket=third["ticket"],
            expected_status="reviewed",
            decision="Synthetic test.",
        )
        self.assertEqual(close["outcome"], "agreed")
        self.assertTrue(self.cli_json("verify", sid, original=B)["match"])
        for altered in (A, B[:-2], B[3:], B.replace(b"\r\n", b"\n")):
            self.assertEqual(
                self.cli_json("verify", sid, original=altered, expected=1)["reasons"],
                ["different_bytes"],
            )
        self.assertIn(b"**Outcome** Agreed", self.cli("report", sid))
        self.assertEqual((session / "reviews.sqlite3").stat().st_mode & 0o777, 0o600)
        self.assertFalse((self.home / ".pareja").exists())
        self.assertFalse(list(self.cwd.iterdir()))

    def test_separate_journals_and_blocked_input(self):
        self.env["PAREJA_BLOCKED_TERMS"] = BAD
        home = self.init()
        self.call("review_start", brief=BRIEF, draft=BAD, error=True)
        self.cli("capture", original=BAD.encode(), expected=2)
        self.assertFalse((home / "reviews.sqlite3").exists())
        item = self.cli_json("capture", original=A)
        db = home / "reviews.sqlite3"
        frozen = db.read_bytes()
        self.call("review_start", brief=BAD, draft="x", error=True)
        self.assertEqual(frozen, db.read_bytes())
        other = self.init()
        self.assertNotEqual(home, other)
        self.call("review_show", id=item["id"], error=True)
        self.cli("show", item["id"], expected=2)
        self.assertFalse((other / "reviews.sqlite3").exists())
        self.assertEqual(frozen, db.read_bytes())
        self.env["PAREJA_HOME"] = str(home)
        self.assertEqual(self.call("review_show", id=item["id"])["draft"].encode(), A)

    def test_readme(self):
        # Parse only the offline JSON example. Do not execute shell snippets from Markdown.
        text = (self.root / "README.md").read_text(encoding="utf-8")
        sample = re.findall(
            r"^pareja_author start <<'JSON'\n(.*?)^JSON$", text, re.MULTILINE | re.DOTALL
        )
        self.assertEqual(len(sample), 1)
        example = json.loads(sample[0])
        self.assertEqual(example["mode"], "blind")
        self.init()
        started = self.cli_json("start", body=example)
        prompt = self.cli("prompt", started["id"]).decode()
        self.assertIn(example["brief"], prompt)
        self.assertNotIn(example["draft"], prompt)
        self.assertEqual(self.call("review_show", id=started["id"])["draft"], example["draft"])
        self.assertIn('claude --restricted --tools "" --plugin-dir "$ZIP"', text)
        self.assertIn("${PAREJA_HOME:?Run init first}", text)

    def test_claude_local_validator(self):
        if not VALIDATE:
            self.skipTest("Pass --validate for the local Claude Code manifest validator.")
        executable = shutil.which("claude")
        self.assertIsNotNone(executable)
        for flags in (["--strict"], ["--strict", "--profile", "directory"]):
            result = json.loads(
                self.invoke([executable, "plugin", "validate", *flags, "--json", str(self.root)])
            )
            self.assertTrue(result["success"])
            self.assertFalse(result["manifest"]["errors"])
            self.assertFalse(result["manifest"]["warnings"])
            self.assertFalse(result["provides"]["hooks"])
            self.assertEqual(len(result["provides"]["mcpServers"]), 1)
            if "--profile" in flags:
                self.assertFalse(result["directory"]["incomplete"])
                self.assertFalse(result["directory"]["findings"])
                self.assertFalse(result["directory"]["undecided"])
                print("Local validator, non-blocking suggestions:", len(result["advice"]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, nargs="?", default=DEFAULT_SOURCE)
    parser.add_argument(
        "--validate", action="store_true", help="Also run the local Claude Code manifest validator"
    )
    args = parser.parse_args()
    SOURCE = args.source.resolve(strict=True)
    VALIDATE = args.validate
    unittest.main(argv=[sys.argv[0]], verbosity=2)
