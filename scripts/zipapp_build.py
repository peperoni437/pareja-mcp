"""Reproduce the portable Pareja application from a checkout using Python 3.10+."""

from __future__ import annotations

import argparse
import hashlib
import io
import os
import re
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# Keep this list explicit. A checkout can also hold private files, caches and local tools.
MODULES = (
    "__init__",
    "__main__",
    "cli",
    "core",
    "demo",
    "filecheck",
    "guard",
    "mcp",
    "ollama",
    "report",
    "service",
    "store",
)

# Delegate to the package's original __main__.py so both entry points stay in sync.
LAUNCHER = b'''"""Run the same command line as python -m pareja."""
import runpy
import sys

if sys.version_info < (3, 10):
    raise SystemExit("Pareja requires Python 3.10 or later.")

if __name__ == "__main__":
    runpy.run_module("pareja", run_name="__main__", alter_sys=True)
'''


def source_bytes(name: str) -> bytes:
    path = ROOT / name
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"Expected a regular source file at {name}.")
    return path.read_bytes()


def build() -> tuple[str, bytes]:
    """Collect just the license, the launcher and the package's Python source."""
    if (ROOT / "pareja").is_symlink():
        raise ValueError("The package directory must not be a symbolic link.")
    files = {"LICENSE": source_bytes("LICENSE"), "__main__.py": LAUNCHER}
    for module in MODULES:
        name = f"pareja/{module}.py"
        files[name] = source_bytes(name)

    # Read the version without importing the project or creating bytecode caches.
    version = re.search(
        rb'(?m)^__version__\s*=\s*["\']([0-9]+\.[0-9]+\.[0-9]+)["\']\s*$',
        files["pareja/__init__.py"],
    )
    if not version:
        raise ValueError("No release version found in pareja/__init__.py.")
    filename = f"pareja-mcp-{version[1].decode('ascii')}.pyz"

    stream = io.BytesIO()
    stream.write(b"#!/usr/bin/env python3\n")
    # Use fixed ZIP metadata and uncompressed bytes for reproducible builds.
    with zipfile.ZipFile(stream, "w", allowZip64=False) as archive:
        for name, content in sorted(files.items()):
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.create_version = info.extract_version = 20
            info.external_attr = 0o100644 << 16
            info.compress_type = zipfile.ZIP_STORED
            archive.writestr(info, content)
    return filename, stream.getvalue()


def save(path: Path, content: bytes) -> None:
    path.parent.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=path.parent) as folder:
        temporary = Path(folder) / path.name
        temporary.write_bytes(content)
        temporary.chmod(0o755)
        os.replace(temporary, path)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check", action="store_true", help="Verify the existing app without writing."
    )
    parser.add_argument(
        "--sha256", metavar="HASH", help="Require this SHA-256 before saving or checking."
    )
    args = parser.parse_args()
    try:
        name, content = build()
        digest = hashlib.sha256(content).hexdigest()
        if args.sha256 is not None and digest != args.sha256.lower():
            parser.error("The source build does not match the supplied SHA-256.")
        path = ROOT / "dist" / name
        if path.parent.is_symlink() or path.is_symlink():
            parser.error("Use a dist directory and output file without symbolic links.")
        if args.check:
            if (
                not path.is_file()
                or path.stat().st_size != len(content)
                or path.read_bytes() != content
            ):
                parser.error(f"dist/{name} is missing or differs from the source build.")
        else:
            save(path, content)
    except ValueError as error:
        parser.error(str(error))
    except OSError:
        parser.error("Cannot read the checkout or access dist/. Check file permissions.")
    print(f"{digest}  dist/{name}")


if __name__ == "__main__":
    main()
