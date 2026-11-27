"""Download and probe Tencent's Linux client inside the acceptance lab."""

import hashlib
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
from urllib.parse import urlsplit
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from .driver import DesktopError, open_driver


RELEASE_CATALOG = "https://qq-web.cdn-go.cn/im.qq.com_new/latest/rainbow/pcConfig.json"
SIGN_URL = "https://im.qq.com/http2rpc/gotrpc/noauth/trpc.qqntv2.urlsign.UrlSign/GetSign"
DOWNLOAD_HOST = "qqdl.gtimg.cn"
VERIFIED_PACKAGES = {
    "436c65e1dd28422e128a21cbddb5fe4e2e6c079d7f27fec2541e014d38cc336e": "3.2.34-53644",
}


def _package_url(url, original=None):
    parsed = urlsplit(url)
    if (parsed.scheme != "https" or parsed.netloc != DOWNLOAD_HOST
            or not parsed.path.startswith("/qqfile/QQNTV2/")
            or not parsed.path.endswith(".deb")
            or parsed.fragment or (original is not None and parsed.path != original.path)):
        raise ValueError("Tencent returned an unexpected package URL.")
    return parsed


def _json_request(request, stage):
    try:
        with urlopen(request, timeout=20) as response:
            return json.load(response)
    except HTTPError as exc:
        raise DesktopError(f"Tencent {stage} returned HTTP {exc.code}.") from None


def _copy(source, path):
    digest = hashlib.sha256()
    size = 0
    with path.open("xb") as output:
        while True:
            block = source.read(1024 * 1024)
            if not block:
                break
            size += len(block)
            if size > 512 * 1024 * 1024:
                raise ValueError("The official installer exceeded the download limit.")
            digest.update(block)
            output.write(block)
    return size, digest.hexdigest()


def download(path):
    release = _json_request(RELEASE_CATALOG, "release catalog")["Linux"]
    url = release["x64DownloadUrl"]["deb"]
    original = _package_url(url)
    headers = {"Content-Type": "application/json", "Origin": "https://im.qq.com",
               "Referer": "https://im.qq.com/linux/",
               "x-oidb": json.dumps({"uint32_command": "0x9b8e", "uint32_service_type": 1})}
    request = Request(SIGN_URL, data=json.dumps({"url": url}).encode(), headers=headers)
    for attempt in range(2):
        signed = _json_request(request, "download signing")
        if signed.get("retcode") != 0:
            raise DesktopError("Tencent could not issue a download address.")
        address = signed["data"]["url"]
        _package_url(address, original)
        try:
            with urlopen(address, timeout=25) as response:
                _package_url(response.geturl(), original)
                size, digest = _copy(response, path)
            return {"official_download": {"version": release["version"], "sha256": digest,
                                          "bytes": size}}
        except HTTPError as exc:
            if attempt or exc.code != 403:
                raise DesktopError(f"Tencent package CDN returned HTTP {exc.code}.") from None
            # A short-lived address can expire between signing and transfer.
            time.sleep(1)


def cache_package(path, source, expected):
    version = VERIFIED_PACKAGES.get(expected)
    if version is None:
        raise DesktopError("The local copy is not a QQ release authenticated in this lab.")
    with Path(source).open("rb") as file:
        size, actual = _copy(file, path)
    if actual != expected:
        raise DesktopError("The official package copy did not match its expected SHA-256.")
    return {"official_download": {"source": "sha256_verified_local_copy", "version": version, "sha256": actual,
                                  "bytes": size}}


def _session_processes(session):
    for item in os.scandir("/proc"):
        if not item.name.isdecimal():
            continue
        pid = int(item.name)
        try:
            if os.getpgid(pid) == session:
                yield pid
        except (ProcessLookupError, PermissionError):
            pass


def probe(executable):
    driver = open_driver()
    with (Path.home() / "native-qq-launch.log").open("wb") as log:
        child = subprocess.Popen(
            [str(executable), "--force-renderer-accessibility", "--disable-gpu", "--ozone-platform=x11"],
            cwd=executable.parent, start_new_session=True, stdout=log, stderr=subprocess.STDOUT,
        )
        try:
            deadline = time.monotonic() + 25
            while time.monotonic() < deadline and child.poll() is None:
                for pid in _session_processes(child.pid):
                    try:
                        view = driver.request(pid, "probe")
                    except DesktopError:
                        continue
                    if view["roots"] and view["roles"].get("document web"):
                        view.pop("catalog", None)
                        return {"official_login": {"status": "observed", **view}}
                time.sleep(0.4)
            raise DesktopError("The official QQ login page did not expose an accessible document.")
        finally:
            try:
                os.killpg(child.pid, signal.SIGTERM)
                child.wait(timeout=4)
            except subprocess.TimeoutExpired:
                os.killpg(child.pid, signal.SIGKILL)
                child.wait()
            except ProcessLookupError:
                child.wait()


def main():
    operation, target, *args = sys.argv[1:]
    try:
        result = {"download": download, "reuse": cache_package, "probe": probe}[operation](
            Path(target).resolve(), *args
        )
    except (DesktopError, KeyError, OSError, ValueError) as exc:
        # The signed download address must not enter logs or acceptance reports.
        message = str(exc) if isinstance(exc, DesktopError) else type(exc).__name__
        stage = "official_login" if operation == "probe" else "official_download"
        print(json.dumps({stage: {"status": "blocked", "error": message}}))
        return 2
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
