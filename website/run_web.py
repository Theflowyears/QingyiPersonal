"""
website/run_web.py - start the Flask console in-process.

app.py only defines the Flask object (production uses gunicorn), so running it
directly would import-and-exit. This wrapper reads WEB_HOST/WEB_PORT and blocks.
"""
import os
import re

from flask import Response, request
from app import app
from deploy.startup import is_loopback_host, startup_proof


@app.get("/_qingyi/startup")
def startup_receipt():
    boot = os.environ.get("QINGYI_BOOT_ID", "")
    challenge = request.headers.get("X-Qingyi-Challenge", "")
    if (not boot or request.remote_addr not in {"127.0.0.1", "::1"} or not is_loopback_host(request.host)
            or not re.fullmatch(r"[0-9a-f]{32}", challenge)):
        return Response(status=404)
    return Response(status=204, headers={"X-Qingyi-Proof": startup_proof(boot, challenge), "Cache-Control": "no-store"})


def main():
    host = os.getenv("WEB_HOST", "127.0.0.1")
    port = int(os.getenv("WEB_PORT", "5000"))
    print("[Web] serving on http://%s:%d" % (host, port), flush=True)
    # threaded=True so the dashboard polling + heartbeats do not serialize behind each other
    app.run(host=host, port=port, debug=False, use_reloader=False, threaded=True)


if __name__ == "__main__":
    main()
