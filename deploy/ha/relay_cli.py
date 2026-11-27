#!/usr/bin/env python3
"""SSH forced-command RPC relay bridging HK/US agents to AU loopback arbiter."""
import json
import os
import sys
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ha_common  # noqa: E402

ALLOWED_ENDPOINTS = {"heartbeat", "status", "simulate", "failback", "maintenance"}


def main():
    raw = sys.stdin.read(65536)
    try:
        req_obj = json.loads(raw or "{}")
    except Exception:
        print(json.dumps({"ok": False, "error": "bad_json"}))
        return 1

    ep = str(req_obj.get("endpoint") or "status").strip().lstrip("/")
    if ep not in ALLOWED_ENDPOINTS:
        print(json.dumps({"ok": False, "error": "forbidden_endpoint"}))
        return 1

    port = int(ha_common.get_cfg("ARBITER_PORT", "18443"))
    url = "http://127.0.0.1:%d/v1/%s" % (port, ep)

    try:
        if ep == "status":
            req = urllib.request.Request(url, method="GET")
        else:
            body = json.dumps(req_obj.get("envelope") or {}, ensure_ascii=False).encode("utf-8")
            req = urllib.request.Request(
                url,
                data=body,
                method="POST",
                headers={"Content-Type": "application/json"},
            )
        with urllib.request.urlopen(req, timeout=15) as resp:
            sys.stdout.write(resp.read().decode("utf-8", errors="replace"))
            sys.stdout.flush()
            return 0
    except urllib.error.HTTPError as err:
        sys.stdout.write(err.read().decode("utf-8", errors="replace"))
        sys.stdout.flush()
        return 0
    except Exception as exc:
        print(json.dumps({"ok": False, "error": "%s: %s" % (type(exc).__name__, str(exc)[:100])}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
