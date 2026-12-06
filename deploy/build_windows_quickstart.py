"""Embed the public setup ZIP, official CPython and Windows dependencies in an EXE."""

import argparse
import hashlib
from pathlib import Path, PurePosixPath
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile


PYTHON_VERSION = "3.14.10"
PYTHON_SHA256 = "90905e64a840557d8c1bc4f5b74db3d7ee85e3ffb217611cac1c7813acea4159"


def extract_setup(archive, target):
    with ZipFile(archive) as setup:
        for entry in setup.infolist():
            parts = PurePosixPath(entry.filename).parts
            if (len(parts) < 2 and not entry.is_dir()
                    or any(part in ("/", "..") or ":" in part or "\\" in part for part in parts)):
                raise ValueError("Unexpected installer ZIP member.")
            if not entry.is_dir():
                dest = target.joinpath(*parts[1:])
                dest.parent.mkdir(parents=True, exist_ok=True)
                with setup.open(entry) as source, dest.open("xb") as result:
                    shutil.copyfileobj(source, result)


def build(setup_zip, python_zip, wheels, output):
    if sys.platform != "win32" or sys.version_info[:2] != (3, 14):
        raise ValueError("Build with CPython 3.14 on Windows x64.")
    if hashlib.sha256(python_zip.read_bytes()).hexdigest() != PYTHON_SHA256:
        raise ValueError("Official CPython embeddable ZIP checksum differs.")
    compiler = Path(r"C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe")
    if not compiler.is_file():
        raise ValueError("The Windows .NET Framework C# compiler is unavailable.")
    with TemporaryDirectory(prefix="qingyi-win-build-", dir=output.parent) as directory:
        stage = Path(directory)
        app = stage / "app"
        app.mkdir()
        extract_setup(setup_zip, app)
        runtime = app / "runtime"
        runtime.mkdir()
        with ZipFile(python_zip) as python:
            python.extractall(runtime)
        (runtime / "python314._pth").write_text(
            "python314.zip\n.\nLib\\site-packages\n..\nimport site\n", encoding="ascii")
        packages = runtime / "Lib" / "site-packages"
        subprocess.run([sys.executable, "-m", "pip", "install", "--no-index", "--no-compile",
                        "--find-links", str(wheels), "--target", str(packages),
                        "-r", str(app / "requirements.txt")], check=True)
        entrypoints = packages / "bin"
        if entrypoints.is_dir():
            shutil.rmtree(entrypoints)
        subprocess.run([str(runtime / "python.exe"), "-X", "utf8", "-c",
                        "import flask, httpx, websockets, deploy.visual_installer, desktop.qq_native.transport"],
                       cwd=app, check=True)
        version = setup_zip.name.removeprefix("QingyiPersonal-").removesuffix("-setup.zip")
        (app / ".package-version").write_text(version + "\n", encoding="ascii")
        payload = stage / "payload.zip"
        with ZipFile(payload, "w", compression=ZIP_DEFLATED) as archive:
            for source in sorted(app.rglob("*")):
                if source.is_file() and "__pycache__" not in source.parts and source.suffix != ".pyc":
                    archive.write(source, source.relative_to(app).as_posix())
        executable = stage / output.name
        subprocess.run([str(compiler), "/nologo", "/utf8output", "/codepage:65001", "/target:winexe", "/platform:x64", "/optimize+",
                        "/reference:System.Drawing.dll", "/reference:System.Windows.Forms.dll",
                        "/reference:System.IO.Compression.dll", "/reference:System.IO.Compression.FileSystem.dll",
                        "/resource:" + str(payload) + ",payload.zip",
                        "/out:" + str(executable), str(Path(__file__).with_name("windows_quickstart.cs"))], check=True)
        executable.replace(output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("setup", "python", "wheels", "output"):
        parser.add_argument("--" + name, required=True, type=Path)
    args = parser.parse_args()
    build(args.setup.resolve(), args.python.resolve(), args.wheels.resolve(), args.output.resolve())
