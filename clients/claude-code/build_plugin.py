"""Build the author ZIP offline from the exact licensed Pareja v0.1.0 sources."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import tempfile
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_SOURCE = HERE.parents[1]
OUTPUT = HERE / "dist/pareja-author-0.1.0.zip"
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
UPSTREAM = ("LICENSE", *(f"pareja/{module}.py" for module in MODULES))
BUNDLE = (".claude-plugin/plugin.json", ".claude-plugin/icon.png", "__main__.py", "README.md")
# Sorted SHA-256 manifest of the 12 .py modules and LICENSE at v0.1.0.
# https://github.com/peperoni437/pareja-mcp/tree/9cf46200e460621a74b9a1fcf9b1a483004e74e0
SOURCE_DIGEST = "d44af321c5de52cc23ab8e90b34a8f522e7a6116c107acfcae37aa2c6f57f59d"
ICON_DIGEST = "142770632434bd6b865762e246340d628361955f4cc40016a574c9943f84549e"


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def read(root: Path, names: tuple[str, ...]) -> dict[str, bytes]:
    if not root.is_dir() or root.is_symlink():
        raise ValueError("Choose a regular source directory.")
    files = {}
    for name in sorted(names):
        path = root / name
        if path.parent.is_symlink() or path.is_symlink() or not path.is_file():
            raise ValueError(f"Expected a regular file at {name}")
        files[name] = path.read_bytes()
    return files


def build(source: Path) -> bytes:
    files = read(source, UPSTREAM)
    manifest = json.dumps({k: digest(v) for k, v in files.items()}, separators=(",", ":"))
    if digest(manifest.encode()) != SOURCE_DIGEST:
        raise ValueError("Check the v0.1.0 sources, license and LF endings.")
    files.update(read(HERE / "bundle", BUNDLE))
    if digest(files[".claude-plugin/icon.png"]) != ICON_DIGEST:
        raise ValueError("The PNG differs from the original author icon.")
    payload = io.BytesIO()
    with zipfile.ZipFile(payload, "w", allowZip64=False) as archive:
        for name, content in sorted(files.items()):
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.create_version = info.extract_version = 20
            info.compress_type = zipfile.ZIP_STORED
            info.external_attr = 0o100644 << 16
            archive.writestr(info, content)
    return payload.getvalue()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "source",
        type=Path,
        nargs="?",
        default=DEFAULT_SOURCE,
        help="Pareja v0.1.0 source directory (default: repository root)",
    )
    parser.add_argument("--output", type=Path, default=OUTPUT)
    parser.add_argument(
        "--check", action="store_true", help="Require a byte-identical existing ZIP"
    )
    args = parser.parse_args()
    try:
        raw = build(args.source)
        path = args.output
        if path.suffix != ".zip" or path.is_symlink() or path.parent.is_symlink():
            raise ValueError("Choose a .zip file outside symbolic links.")
        if args.check:
            if not path.is_file() or path.stat().st_size != len(raw) or path.read_bytes() != raw:
                raise ValueError("The ZIP is missing or differs from a fresh build.")
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=path.parent) as temp:
                staged = Path(temp) / path.name
                staged.write_bytes(raw)
                os.replace(staged, path)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    print(digest(raw), " ", path.name, sep="")


if __name__ == "__main__":
    main()
