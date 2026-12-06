"""Build the installer asset from a reviewed public Git revision."""

from argparse import ArgumentParser
from hashlib import sha256
from pathlib import Path, PurePosixPath
import re
import subprocess
from zipfile import ZipFile


FILES = (
    ".env.example", "LICENSE", "README.md", "QUICKSTART.md",
    "launcher.py", "requirements.txt", "setup.py",
    "install-windows.cmd", "start.bat", "install-linux.sh",
    "docs/VISUAL_INSTALL.md", "docs/CONFIGURATION.md",
    "deploy/visual_installer.py", "deploy/visual_installer.html", "deploy/startup.py",
    "deploy/setup_connections.py", "deploy/connection_form.html",
    "deploy/topology.py", "deploy/topology_form.html", "deploy/ha", "docs/DEPLOYMENT.md",
    "bot", "website", "desktop/qq_native",
)
FORBIDDEN_COMPONENTS = {"data", "memory", "personas", "logs", "venv", "__pycache__",
                        "keys", "config.env", ".git", ".env"}
FORBIDDEN_SUFFIXES = {".key", ".pem", ".pfx", ".sqlite", ".sqlite3", ".db", ".log", ".jsonl", ".pyc", ".bak", ".env"}
STATIC_FILES = {"chat.css", "chat.js", "chat-icon.svg", "chat-192.png", "chat-512.png",
                "console.css", "console.js", "console-legacy.css"}


def package(ref, destination, version):
    if not re.fullmatch(r"v[0-9]+(?:[.][0-9]+){2}(?:[-.][a-zA-Z0-9]+)*", version):
        raise ValueError("version must look like v4.1.0")
    root = Path(__file__).resolve().parents[1]
    revision = subprocess.check_output(["git", "-C", str(root), "rev-parse", "--verify",
                                        ref + "^{commit}"], text=True).strip()
    entries = subprocess.check_output(["git", "-C", str(root), "ls-tree", "-r", "-z", "--name-only",
                                       revision, "--", *FILES]).decode("utf-8").split("\0")
    paths = [path for path in entries if path and not path.startswith("website/legacy_backup/") and
             (not path.startswith("website/static/")
              or path.startswith("website/static/sanctum/")
              or path.split("/")[-1] in STATIC_FILES)]
    destination.mkdir(parents=True, exist_ok=True)
    name = f"QingyiPersonal-{version}"
    zip_path = destination / (name + "-setup.zip")
    target = zip_path.with_suffix(".partial")
    try:
        subprocess.run(["git", "-C", str(root), "archive", "--format=zip", "--prefix=" + name + "/",
                        "--output=" + str(target), revision, "--", *paths], check=True)
        with ZipFile(target) as archive:
            names = []
            for member in archive.infolist():
                parts = PurePosixPath(member.filename).parts[1:]
                if (any(part.lower() in FORBIDDEN_COMPONENTS for part in parts)
                        or PurePosixPath(member.filename).suffix.lower() in FORBIDDEN_SUFFIXES
                        or (member.external_attr >> 16) & 0o170000 == 0o120000):
                    raise ValueError("Unexpected package member " + member.filename)
                names.append("/".join(parts))
            if not {"website/chat.html", "bot/qq_openclaw_bridge.py"}.issubset(names):
                raise ValueError("Package is missing required runtime sources")
            if archive.testzip() is not None:
                raise ValueError("Package ZIP integrity check failed")
        target.replace(zip_path)
    finally:
        target.unlink(missing_ok=True)
    digest = sha256(zip_path.read_bytes()).hexdigest()
    (destination / "SHA256SUMS.txt").write_text(f"{digest}  {zip_path.name}\n", encoding="ascii")
    return zip_path


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--ref", required=True, help="Reviewed public commit or projection branch")
    parser.add_argument("--version", required=True)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    print(package(args.ref, args.out.resolve(), args.version))


if __name__ == "__main__":
    main()
