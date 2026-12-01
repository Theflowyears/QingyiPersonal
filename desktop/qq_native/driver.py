"""Small, process-scoped contract for the native desktop drivers."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
MAX_NODES = 256
WINDOWS_RAW_NODES = 1536
MAX_VALUE = 8192


class DesktopError(RuntimeError):
    """A failed desktop operation or a target that cannot be verified."""


class DesktopNotInvoked(DesktopError):
    """The driver confirmed it rejected the request before invoking the control."""


def open_driver():
    if sys.platform == "win32":
        return WindowsDriver()
    if sys.platform == "linux":
        from .linux import LinuxDriver

        return LinuxDriver()
    raise DesktopError("Supported platforms are Windows and Linux.")


class WindowsDriver:
    name = "windows-uia"

    def __init__(self):
        dotnet = Path(os.environ["WINDIR"]) / "Microsoft.NET"
        compiler = next((path for path in (
            dotnet / "Framework64/v4.0.30319/csc.exe",
            dotnet / "Framework/v4.0.30319/csc.exe",
        ) if path.is_file()), None)
        if compiler is None:
            raise DesktopError("The Windows .NET Framework compiler is unavailable.")
        references = [compiler.with_name("System.Web.Extensions.dll")]
        for name in ("UIAutomationClient", "UIAutomationTypes", "PresentationFramework",
                     "PresentationCore", "WindowsBase", "System.Xaml"):
            paths = sorted((dotnet / "assembly").glob(f"GAC*/{name}/*/{name}.dll"))
            if not paths:
                raise DesktopError(f"The Windows system assembly {name} is unavailable.")
            references.append(paths[-1])
        self.build_dir = tempfile.TemporaryDirectory(prefix="qq_native_win_")
        self.binary = Path(self.build_dir.name) / "qq_native.exe"
        built = subprocess.run(
            [str(compiler), "/nologo", f"/out:{self.binary}",
             *(f"/reference:{path}" for path in references), str(HERE / "windows.cs")],
            capture_output=True, text=True, errors="replace", timeout=30, check=False,
        )
        if built.returncode:
            raise DesktopError("Windows native helper did not build. " + built.stdout.strip()[:400])

    def request(self, process_id, operation, name="", value="", *, guards=None):
        limit = WINDOWS_RAW_NODES if operation in ("raw-probe", "raw-catalog") else MAX_NODES
        command = {"process": process_id, "operation": operation,
                   "name": name, "value": value, "limit": limit,
                   "guards": guards or {}}
        try:
            result = subprocess.run(
                [str(self.binary)],
                input=json.dumps(command), capture_output=True, encoding="utf-8",
                timeout=15 if limit == WINDOWS_RAW_NODES else 8, check=False,
            )
            response = json.loads(result.stdout)
        except (OSError, subprocess.TimeoutExpired, ValueError) as exc:
            raise DesktopError("Windows UI Automation request did not complete.") from exc
        if result.returncode or not response["ok"]:
            if operation == "invoke" and response.get("not_invoked") is True:
                raise DesktopNotInvoked(response["error"])
            raise DesktopError(response["error"])
        return response["result"]


def change_field_and_verify(driver, process_id, value):
    """Apply a desired value to the test application and verify its separate result."""
    if driver.request(process_id, "read", "Result") == value:
        return False
    driver.request(process_id, "write", "Input", value)
    if driver.request(process_id, "read", "Input") != value:
        raise DesktopError("The edited value could not be verified before applying.")
    driver.request(process_id, "invoke", "Apply")
    deadline = time.monotonic() + 2
    while True:
        if driver.request(process_id, "read", "Result") == value:
            return True
        if time.monotonic() >= deadline:
            raise DesktopError("Apply was requested but the resulting value could not be verified.")
        time.sleep(0.1)
