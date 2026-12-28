"""Downloads the two local services Invoice Check runs on: n8n and Qdrant.

Both go into `.tools/` inside the project, so nothing is installed system-wide and
deleting that folder removes them again. Running this twice is harmless.
"""

import hashlib
import io
import json
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path

import httpx

PROJECT_DIR = Path(__file__).resolve().parents[2]
TOOLS_DIR = PROJECT_DIR / ".tools"

N8N_VERSION = "2.50.20"
NODE_MAJOR_MINIMUM = 24
N8N_DIR = TOOLS_DIR / "n8n"

QDRANT_VERSION = "1.21.0"
QDRANT_DIR = TOOLS_DIR / "qdrant"
QDRANT_DOWNLOADS = "https://github.com/qdrant/qdrant/releases/download"
# File name and SHA-256 of the official download for each kind of computer.
QDRANT_BUILDS = {
    ("Darwin", "arm64"): (
        "qdrant-aarch64-apple-darwin.tar.gz",
        "42fa18e85665494fa2df53581f7ef109a3a80b09ff3442e635ca7968cf1ee7b7",
    ),
    ("Darwin", "x86_64"): (
        "qdrant-x86_64-apple-darwin.tar.gz",
        "d76176e76870bcaac26305c618dcd5fa8949e88f0961c518127f75337be8dd46",
    ),
    ("Linux", "x86_64"): (
        "qdrant-x86_64-unknown-linux-musl.tar.gz",
        "3d31e85e54cf6e461680dafdbe7d45ac6e16635ba6e7fa721e1b65c707d03e69",
    ),
    ("Linux", "aarch64"): (
        "qdrant-aarch64-unknown-linux-musl.tar.gz",
        "dbd156b5242d99c132e29bf51d23fa54e2aa6dc6cb8efdb3d203703a201a1556",
    ),
    ("Windows", "AMD64"): (
        "qdrant-x86_64-pc-windows-msvc.zip",
        "204f52da70a6dc6b2efb8e28566a622c5cc5dad8b869578543d6c03c3677446a",
    ),
}


class SetupProblem(Exception):
    """Something the person has to fix first. The message says what and how."""


def n8n_command() -> Path:
    name = "n8n.cmd" if platform.system() == "Windows" else "n8n"
    return N8N_DIR / "node_modules" / ".bin" / name


def qdrant_command() -> Path:
    return QDRANT_DIR / ("qdrant.exe" if platform.system() == "Windows" else "qdrant")


def installed_n8n_version() -> str | None:
    package = N8N_DIR / "node_modules" / "n8n" / "package.json"
    if not package.exists() or not n8n_command().exists():
        return None
    return json.loads(package.read_text(encoding="utf-8")).get("version")


def check_node() -> None:
    how = f"Install Node.js {NODE_MAJOR_MINIMUM} or newer from https://nodejs.org and try again."
    node = shutil.which("node")
    if node is None or shutil.which("npm") is None:
        raise SetupProblem(f"Node.js is missing. n8n needs it. {how}")
    version = subprocess.run([node, "--version"], capture_output=True, text=True, check=True).stdout
    match = re.match(r"v(\d+)", version.strip())
    if match is None or int(match.group(1)) < NODE_MAJOR_MINIMUM:
        raise SetupProblem(f"This computer has Node.js {version.strip()}, which is too old. {how}")


def install_n8n() -> None:
    if installed_n8n_version() == N8N_VERSION:
        print(f"n8n {N8N_VERSION} is already there.")
        return
    check_node()
    N8N_DIR.mkdir(parents=True, exist_ok=True)
    (N8N_DIR / "package.json").write_text('{"private": true}\n', encoding="utf-8")
    print(f"Installing n8n {N8N_VERSION}. This is about 4 GB and can take 5 to 15 minutes.")
    npm = shutil.which("npm") or "npm"
    result = subprocess.run(
        [npm, "install", f"n8n@{N8N_VERSION}", "--no-audit", "--no-fund", "--loglevel=error"],
        cwd=N8N_DIR,
        check=False,  # the message below explains a failure better than an exception
    )
    if result.returncode != 0 or installed_n8n_version() != N8N_VERSION:
        raise SetupProblem(
            "n8n could not be installed. Check your internet connection and that about "
            "5 GB of disk space is free, then run the setup again."
        )


def install_qdrant() -> None:
    marker = QDRANT_DIR / "version.txt"
    if qdrant_command().exists() and marker.exists() and marker.read_text() == QDRANT_VERSION:
        print(f"Qdrant {QDRANT_VERSION} is already there.")
        return
    build = QDRANT_BUILDS.get((platform.system(), platform.machine()))
    if build is None:
        raise SetupProblem(
            f"There is no ready-made Qdrant for this computer "
            f"({platform.system()} {platform.machine()})."
        )
    file_name, expected_sha256 = build
    print(f"Downloading Qdrant {QDRANT_VERSION} (about 35 MB).")
    try:
        response = httpx.get(
            f"{QDRANT_DOWNLOADS}/v{QDRANT_VERSION}/{file_name}", follow_redirects=True, timeout=120
        )
        response.raise_for_status()
    except httpx.HTTPError as error:
        raise SetupProblem(
            f"Qdrant could not be downloaded ({error}). Check your internet connection "
            "and run the setup again."
        ) from error
    if hashlib.sha256(response.content).hexdigest() != expected_sha256:
        raise SetupProblem(
            "The Qdrant download does not match its published checksum, so it was not installed."
        )
    QDRANT_DIR.mkdir(parents=True, exist_ok=True)
    _unpack_program(response.content, file_name)
    marker.write_text(QDRANT_VERSION)


def _unpack_program(archive: bytes, file_name: str) -> None:
    """Takes only the program itself out of the archive, whatever else is in there."""
    program = qdrant_command()
    if file_name.endswith(".zip"):
        with zipfile.ZipFile(io.BytesIO(archive)) as files:
            program.write_bytes(files.read(program.name))
    else:
        with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as files:
            member = files.extractfile(program.name)
            if member is None:
                raise SetupProblem("The Qdrant download is not in the expected form.")
            program.write_bytes(member.read())
    program.chmod(0o755)


def main() -> int:
    try:
        install_qdrant()
        install_n8n()
    except SetupProblem as problem:
        print(f"\nSetup stopped: {problem}", file=sys.stderr)
        return 1
    print("Everything is installed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
