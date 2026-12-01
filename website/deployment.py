"""Administrator deployment planner with a local status view and inert exports."""

import json
import math
import os
from pathlib import Path
import time

from flask import Response, jsonify, redirect, request, session

from deploy import topology
from deploy.startup import read_state

WEB = Path(__file__).resolve().parent


def _folder():
    return (WEB.parent / os.getenv("DATA_DIR", "./data")).resolve()


def _observation(plan):
    filename = os.getenv("HA_OBSERVATION_FILE", "")
    if not filename and plan["mode"] == "quorum" and os.name != "nt":
        role = "us" if plan["role"] == "standby" else "hk"
        filename = f"/opt/qingyi-ha/agent_{role}_last.json"
    if not filename:
        return None
    try:
        with Path(filename).open("rb") as source:
            envelope = json.loads(source.read(32768))
        response = envelope["resp"]
        if response.get("ok") is not True:
            return None
        timestamp = float(envelope["ts"])
        snapshot = response["state"]
        owner = {"hk": "primary", "us": "standby"}.get(snapshot["owner"])
        epoch = int(snapshot["epoch"])
        if not owner or epoch < 0 or not math.isfinite(timestamp):
            return None
        seconds = time.time() - timestamp
        return {"age_s": int(max(0, seconds)), "fresh": -5 <= seconds <= 90, "owner": owner,
                "epoch": epoch, "preview": response.get("directive", {}).get("simulated") is True}
    except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError):
        return None


def install(app):
    @app.get("/admin/deployment")
    def deployment_page():
        if not session.get("ceylan_admin"):
            return redirect("/admin/login?next=/admin/deployment")
        if session.get("ceylan_role") == "observer":
            return Response(status=403)
        form = (WEB.parent / "deploy" / "topology_form.html").read_text(encoding="utf-8")
        page = (WEB / "deployment.html").read_text(encoding="utf-8").replace("<!-- TOPOLOGY_FORM -->", form)
        return Response(page, mimetype="text/html", headers={"Cache-Control": "no-store"})

    @app.get("/admin/api/deployment/state")
    def deployment_state():
        if not session.get("ceylan_admin"):
            return jsonify({"error": "unauthorized"}), 401
        if session.get("ceylan_role") == "observer":
            return jsonify({"error": "observer_readonly"}), 403
        folder = _folder()
        plan, recorded = topology.load(folder)
        state = read_state(folder)
        response = jsonify({"plan": plan, "recorded": recorded,
                            "launcher_phase": state.get("phase", "external"),
                            "observation": _observation(plan),
                            "system": "windows" if os.name == "nt" else "linux"})
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.post("/admin/api/deployment/export")
    def deployment_export():
        if not session.get("ceylan_admin"):
            return jsonify({"error": "unauthorized"}), 401
        if session.get("ceylan_role") == "observer":
            return jsonify({"error": "observer_readonly"}), 403
        if request.content_length is None or not 1 <= request.content_length <= 4096:
            return jsonify({"error": "部署表单无效。"}), 400
        try:
            payload = topology.archive(request.get_json(silent=True))
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400
        return Response(payload, mimetype="application/zip", headers={
            "Content-Disposition": 'attachment; filename="QingyiPersonal-deployment.zip"',
            "Cache-Control": "no-store",
        })
