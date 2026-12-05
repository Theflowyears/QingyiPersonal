# -*- coding: utf-8 -*-
"""Dashboard API for group_thread trace review, human annotation, evaluation, and hot-reloadable rules."""
import hmac
from pathlib import Path
import sys
from flask import jsonify, request, session


def _bot_dir() -> str:
    return str(Path(__file__).resolve().parent.parent / "bot")


def _store():
    bdir = _bot_dir()
    if bdir not in sys.path:
        sys.path.append(bdir)
    import group_thread_store
    return group_thread_store


def _require_admin():
    if not session.get("ceylan_admin"):
        return jsonify({"error": "unauthorized", "need_login": True}), 401
    return None


def _require_write():
    unauth = _require_admin()
    if unauth is not None:
        return unauth
    if session.get("ceylan_observer"):
        return jsonify({"error": "observer_readonly"}), 403
    expected = str(session.get("bot_control_csrf") or "")
    supplied = str(request.headers.get("X-CSRF-Token") or "")
    if not expected or not hmac.compare_digest(expected, supplied):
        return jsonify({"error": "csrf"}), 403
    return None


def install(app):
    """Register group-thread human annotation & evaluation routes on Flask app."""

    @app.route("/admin/api/bot/group-thread/overview", methods=["GET"])
    def api_gt_overview():
        unauth = _require_admin()
        if unauth is not None:
            return unauth
        try:
            st = _store()
            traces = st.list_traces(limit=200)
            flagged = sum(1 for row in traces if row.get("flagged"))
            anns = st.list_annotations(limit=1000)
            rules = st.load_rules()
            ev = st.evaluate_annotations() if anns else {"total": 0, "passed": 0, "failed": 0, "accuracy": 1.0}
            return jsonify({
                "ok": True,
                "traces_total": len(traces),
                "traces_flagged": flagged,
                "annotations_total": len(anns),
                "evaluation": {
                    "total": ev["total"],
                    "passed": ev["passed"],
                    "failed": ev["failed"],
                    "accuracy": ev["accuracy"],
                },
                "rules_counts": {
                    "extra_activities": len(rules.get("extra_activities") or ()),
                    "activity_aliases": len(rules.get("activity_aliases") or {}),
                    "extra_schedule_cues": len(rules.get("extra_schedule_cues") or ()),
                    "extra_not_names": len(rules.get("extra_not_names") or ()),
                },
            })
        except Exception as exc:
            return jsonify({"ok": False, "error": type(exc).__name__}), 500

    @app.route("/admin/api/bot/group-thread/traces", methods=["GET"])
    def api_gt_traces():
        unauth = _require_admin()
        if unauth is not None:
            return unauth
        limit = request.args.get("limit", 50, type=int)
        flagged = request.args.get("flagged", "0") == "1"
        st = _store()
        return jsonify({"ok": True, "traces": st.list_traces(limit=limit, only_flagged=flagged)})

    @app.route("/admin/api/bot/group-thread/traces/<trace_id>/status", methods=["POST"])
    def api_gt_trace_status(trace_id):
        blocked = _require_write()
        if blocked is not None:
            return blocked
        body = request.get_json(silent=True) or {}
        status = str(body.get("status") or "verified").strip()
        if status not in ("verified", "ignored", "annotated", "unreviewed"):
            return jsonify({"error": "invalid_status"}), 400
        st = _store()
        updated = st.mark_trace_status(trace_id, status)
        if updated is None:
            return jsonify({"error": "not_found"}), 404
        return jsonify({"ok": True, "trace": updated})

    @app.route("/admin/api/bot/group-thread/preview", methods=["POST"])
    def api_gt_preview():
        unauth = _require_admin()
        if unauth is not None:
            return unauth
        if session.get("ceylan_observer"):
            return jsonify({"error": "observer_readonly"}), 403
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            return jsonify({"error": "json_object_required"}), 400
        st = _store()
        out = st.preview_dialogue(
            turns=body.get("turns"),
            raw_text=str(body.get("raw_text") or ""),
            aliases=body.get("aliases") if isinstance(body.get("aliases"), dict) else None,
            draft=str(body.get("draft") or ""),
            target_seq=body.get("target_seq"),
        )
        return (jsonify(out), 200) if out.get("ok") else (jsonify(out), 400)

    @app.route("/admin/api/bot/group-thread/annotations", methods=["GET", "POST"])
    def api_gt_annotations():
        st = _store()
        if request.method == "GET":
            unauth = _require_admin()
            if unauth is not None:
                return unauth
            limit = request.args.get("limit", 200, type=int)
            return jsonify({"ok": True, "annotations": st.list_annotations(limit=limit)})

        blocked = _require_write()
        if blocked is not None:
            return blocked
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            return jsonify({"error": "json_object_required"}), 400
        try:
            saved = st.save_annotation(body)
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400
        return jsonify({"ok": True, "annotation": saved})

    @app.route("/admin/api/bot/group-thread/annotations/<ann_id>", methods=["DELETE"])
    def api_gt_annotation_delete(ann_id):
        blocked = _require_write()
        if blocked is not None:
            return blocked
        st = _store()
        if not st.delete_annotation(ann_id):
            return jsonify({"error": "not_found"}), 404
        return jsonify({"ok": True, "deleted": ann_id})

    @app.route("/admin/api/bot/group-thread/evaluate", methods=["GET", "POST"])
    def api_gt_evaluate():
        unauth = _require_admin()
        if unauth is not None:
            return unauth
        if request.method == "POST":
            blocked = _require_write()
            if blocked is not None:
                return blocked
        st = _store()
        return jsonify(st.evaluate_annotations())

    @app.route("/admin/api/bot/group-thread/rules", methods=["GET", "POST"])
    def api_gt_rules():
        st = _store()
        if request.method == "GET":
            unauth = _require_admin()
            if unauth is not None:
                return unauth
            return jsonify({"ok": True, "rules": st.load_rules()})

        blocked = _require_write()
        if blocked is not None:
            return blocked
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            return jsonify({"error": "json_object_required"}), 400
        saved = st.save_rules(body)
        return jsonify({"ok": True, "rules": saved})
