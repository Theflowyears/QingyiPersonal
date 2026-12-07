"""
Dashboard extension - Unified UI with personality editor, model config, emoji picker
"""
import os
import gzip
import hashlib
import json
import re
import threading
import time
import hmac
import secrets
from pathlib import Path
from flask import jsonify, request, session, send_file, Response


from admin_skin import ASSET_TYPES, SANCTUM_DIR, STATIC_DIR, classic_dashboard_page, dashboard_page


def install(app, namespace):
    """Install dashboard routes into the Flask app."""
    
    from ceylan_dashboard_models import install as install_models
    from ceylan_dashboard_style import install as install_style
    from ceylan_dashboard_tools import install as install_tools
    from ceylan_dashboard_stickers import install as install_stickers
    from ceylan_dashboard_group_thread import install as install_group_thread

    install_models(app)
    install_style(app)
    install_tools(app)
    install_stickers(app)
    install_group_thread(app)

    @app.route("/admin/dashboard")
    @app.route("/admin/dashboard/<path:subpath>")
    def dashboard(subpath=""):
        if not session.get("ceylan_admin"):
            return app.redirect("/admin/login")
        return dashboard_page()

    @app.route("/admin/classic")
    def dashboard_classic():
        """Preserved classic console backup route."""
        if not session.get("ceylan_admin"):
            return app.redirect("/admin/login?next=/admin/classic")
        return classic_dashboard_page()

    @app.route("/")
    def index_redirect():
        """Redirect root to dashboard."""
        return app.redirect("/admin/dashboard")


    # --------------------------------------------------------
    # 文风指纹面板 API
    # Web 与 Bot 是两个进程，设定写入 data/style_policy.json，
    # Bot 侧构建提示词前读取该文件，实现跨进程热更新。
    # --------------------------------------------------------


    def _whisper():
        """愿望墙模块（在 bot/ 下）。"""
        import sys as _sys
        from pathlib import Path as _P
        _bot = str(_P(__file__).resolve().parent.parent / "bot")
        if _bot not in _sys.path:
            _sys.path.insert(0, _bot)
        os.environ.setdefault("DATA_DIR", str(_P(os.getenv("DATA_DIR", "./data"))))
        import whisper
        return whisper

    @app.route("/admin/api/bot/emotion-shadow", methods=["GET"])
    def api_emotion_shadow():
        if not session.get("ceylan_admin"):
            return jsonify({"error": "unauthorized"}), 401
        try:
            import sys
            bot_dir = str(Path(__file__).resolve().parent.parent / "bot")
            if bot_dir not in sys.path:
                sys.path.append(bot_dir)
            import emotion_shadow
            import valence_candidates
            candidate_detail = request.args.get("candidate_detail", "0") == "1"
            # 默认不扫描全部历史，也不通过候选recent建库；详情必须明确请求。
            out = emotion_shadow.status(include_valence=candidate_detail)
            out["candidate_detail"] = bool(candidate_detail)
            out["valence_candidates"] = (valence_candidates.recent_readonly(20)
                                         if candidate_detail else {"ok": False, "status": "not_loaded"})
            return jsonify(out)
        except Exception as exc:
            return jsonify({"ok": False, "mode": "shadow", "expression_control": False,
                            "error": type(exc).__name__}), 503

    @app.route("/admin/api/bot/cognition-control", methods=["POST"])
    def api_cognition_control():
        """Explicit administrator instructions only; never infer consent from chat."""
        if not session.get("ceylan_admin"):
            return jsonify({"error": "unauthorized"}), 401
        import hmac
        expected = str(session.get("bot_control_csrf") or "")
        supplied = str(request.headers.get("X-CSRF-Token") or "")
        if not expected or not hmac.compare_digest(expected, supplied):
            return jsonify({"error": "csrf"}), 403
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            return jsonify({"error": "json_object_required"}), 400
        reason = str(body.get("reason") or "").strip()
        if not reason or len(reason) > 2000:
            return jsonify({"error": "explicit_reason_required"}), 400
        import sys
        bot_dir = str(Path(__file__).resolve().parent.parent / "bot")
        if bot_dir not in sys.path:
            sys.path.append(bot_dir)
        import self_model
        try:
            operation = body.get("operation")
            if operation == "consent":
                recipient = str(body.get("recipient") or "")
                action = str(body.get("action") or "")
                if not recipient.isdigit() or action not in (
                        "send", "dm", "group", "send_private_msg", "send_group_msg"):
                    raise ValueError("invalid_scope")
                result = self_model.record_consent(recipient, action,
                                                  body.get("decision"), reason)
            elif operation == "revoke_consent":
                result = self_model.revoke_consent(str(body.get("id") or ""), reason)
            elif operation == "retract_evidence":
                result = self_model.retract_evidence(str(body.get("id") or ""), reason)
            else:
                raise ValueError("unsupported_operation")
            return jsonify({"ok": True, "result": result, "stage3_authorized": False})
        except (ValueError, TypeError) as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400
        except Exception as exc:
            return jsonify({"ok": False, "error": type(exc).__name__}), 503

    @app.route("/admin/api/bot/readiness", methods=["GET"])
    def api_readiness():
        """阶段2.5 准入判定：只读账本，把每一项的真实状态摊开。

        原来面板上显眼的是校准 10/10 这种好数字，可准入看的是另一码事
        （动作带不带证据、终态有没有回执、自我修订挂没挂具体对话）。
        两套混在一起，「检查通过」就会被读成「可以进阶段3」。
        读不到就如实报 unknown —— 这里出错绝不能默认给个绿灯。
        """
        if not session.get("ceylan_admin"):
            return jsonify({"error": "unauthorized"}), 401
        try:
            import sys
            bot_dir = str(Path(__file__).resolve().parent.parent / "bot")
            if bot_dir not in sys.path:
                sys.path.append(bot_dir)
            import phase_audit
            try:
                window = int(request.args.get("window", "86400"))
            except (TypeError, ValueError):
                window = 86400
            # 候选全历史反事实很贵，且不属于准入判定；默认不跑，需显式 candidate_replay=1。
            replay = request.args.get("candidate_replay") == "1"
            out = phase_audit.audit_readiness(window_seconds=window,
                                              include_candidate_replay=replay)
            out["transport_ok"] = True
            return jsonify(out)
        except Exception as exc:
            return jsonify({"ok": False, "error": type(exc).__name__,
                            "phase25": {"status": "unknown", "checks": [],
                                        "blockers": ["audit_unavailable"]},
                            "stage3": {"authorized": False, "expression_control": False,
                                       "stage3a": "blocked", "stage3b": "blocked"}}), 503

    def _qingyi_admin():
        return session.get("ceylan_admin") is True

    def _qingyi_csrf_ok():
        expected = str(session.get("bot_control_csrf") or "")
        supplied = str(request.headers.get("X-CSRF-Token") or "")
        return bool(expected and hmac.compare_digest(expected, supplied))

    def _qingyi_modules():
        import sys
        bot_dir = str(Path(__file__).resolve().parent.parent / "bot")
        if bot_dir not in sys.path:
            sys.path.insert(0, bot_dir)
        import qingyi_preflight_jobs
        import qingyi_roadmap
        return qingyi_preflight_jobs, qingyi_roadmap

    def _qingyi_plan():
        """自动驾驶最近一轮的计划快照，按**当前**授权账本重新分桶。

        分桶只算一次：ops_channel.plan_view 同时给面板、/ops plan 和分发器用，
        三端不再各算一套（以前面板现算、QQ 读旧快照，主人批完两边对不上）。
        """
        try:
            import sys
            bot_dir = str(Path(__file__).resolve().parent.parent / "bot")
            if bot_dir not in sys.path:
                sys.path.insert(0, bot_dir)
            import ops_channel
            view = ops_channel.plan_view()
        except Exception:
            return {}
        return {"at": view.get("at", ""), "doable": view.get("doable", []),
                "approval": view.get("approval", []), "waiting": view.get("waiting", []),
                "blocked": view.get("blocked", [])}

    def _qingyi_ops_state():
        try:
            path = os.path.join(os.getenv("DATA_DIR", "./data"), "ops", "state.json")
            with open(path, encoding="utf-8") as f:
                return json.load(f) or {}
        except (OSError, ValueError):
            return {}

    def _qingyi_round_report():
        """自动驾驶每轮推送的检测快照。它比「上次保存的作业报告」新得多。"""
        try:
            path = os.path.join(os.getenv("DATA_DIR", "./data"), "ops", "preflight.json")
            with open(path, encoding="utf-8") as f:
                rep = json.load(f) or {}
        except (OSError, ValueError):
            return None
        return rep if rep.get("tasks") else None

    @app.route("/admin/api/bot/qingyi/decision", methods=["POST"])
    def api_qingyi_decision():
        """面板上直接批准/否决单个任务。走的是同一个人工授权账本。"""
        if not _qingyi_admin():
            return jsonify({"error": "unauthorized"}), 401
        if not _qingyi_csrf_ok():
            return jsonify({"error": "csrf"}), 403
        body = request.get_json(silent=True)
        if not isinstance(body, dict) or set(body) - {"task_id", "decision", "note"}:
            return jsonify({"ok": False, "error": "invalid_request"}), 400
        decision = str(body.get("decision") or "")
        if decision not in ("approve", "reject"):
            return jsonify({"ok": False, "error": "invalid_decision"}), 400
        try:
            import sys
            bot_dir = str(Path(__file__).resolve().parent.parent / "bot")
            if bot_dir not in sys.path:
                sys.path.insert(0, bot_dir)
            import ops_channel
            ok, message = ops_channel.record_decision(
                str(body.get("task_id") or ""), decision,
                str(body.get("note") or "面板操作")[:300], by="panel")
            return jsonify({"ok": ok, "message": message}), (200 if ok else 400)
        except Exception as exc:
            return jsonify({"ok": False, "error": type(exc).__name__}), 503

    def _expression_gate():
        import sys
        bot_dir = str(Path(__file__).resolve().parent.parent / "bot")
        if bot_dir not in sys.path:
            sys.path.insert(0, bot_dir)
        import expression_gate
        return expression_gate

    def _expression_control_payload():
        status = _expression_gate().gate_status()
        return {
            "ok": True,
            "expression_control": False,  # shadow kernel remains decoupled/read-only
            "live_expression_active": bool(status.get("active")),
            "live_expression_mode": str(status.get("mode") or "off"),
            "live_expression_source": str(status.get("source") or "surface"),
            "stage3_scope": str(status.get("stage3_scope") or "off"),
            **status,
        }

    @app.route("/admin/api/bot/qingyi/stage3-signoff", methods=["POST"])
    def api_qingyi_stage3_signoff():
        """Authenticated, revocable authority for the reply tone projection."""
        if not _qingyi_admin():
            return jsonify({"error": "unauthorized"}), 401
        if not _qingyi_csrf_ok():
            return jsonify({"error": "csrf"}), 403
        body = request.get_json(silent=True)
        if (not isinstance(body, dict) or set(body) - {"granted", "note", "mode"}
                or type(body.get("granted")) is not bool
                or not isinstance(body.get("note", ""), str)
                or body.get("mode", "reviewed") not in ("reviewed", "direct")):
            return jsonify({"ok": False, "error": "invalid_request"}), 400
        granted, mode = body["granted"], body.get("mode", "reviewed")
        try:
            gate = _expression_gate()
            if granted and mode == "reviewed":
                ready, blockers = gate.review_status()
                if not ready:
                    return jsonify({**_expression_control_payload(), "ok": False,
                                    "ready": False, "message": "阶段验收未通过",
                                    "blockers": blockers}), 400
            import ops_channel
            ops_channel.set_expression_authorization(
                granted, mode, by="panel-owner", note=body.get("note", ""))
            app.logger.info("Expression authorization mode=%s granted=%s actor=panel-owner",
                            mode, granted)
            return jsonify({**_expression_control_payload(),
                            "message": "已授权情感表达接管" if granted else "已撤回情感表达接管"})
        except Exception as exc:
            return jsonify({"ok": False, "error": type(exc).__name__}), 503

    @app.route("/admin/api/bot/qingyi/stage3-signoff", methods=["GET"])
    def api_qingyi_stage3_signoff_get():
        if not _qingyi_admin():
            return jsonify({"error": "unauthorized"}), 401
        try:
            return jsonify(_expression_control_payload())
        except Exception as exc:
            return jsonify({"ok": False, "error": type(exc).__name__}), 503

    def _evidence_module():
        import sys
        bot_dir = str(Path(__file__).resolve().parent.parent / "bot")
        if bot_dir not in sys.path:
            sys.path.insert(0, bot_dir)
        import evidence_repair
        return evidence_repair

    @app.route("/admin/api/bot/qingyi/evidence-intervene", methods=["GET"])
    def api_qingyi_evidence_intervene():
        if not _qingyi_admin():
            return jsonify({"error": "unauthorized"}), 401
        try:
            er = _evidence_module()
            status = {}
            try:
                p = os.path.join(os.getenv("DATA_DIR", "./data"), "ops",
                                 "consolidation_status.json")
                with open(p, encoding="utf-8") as f:
                    status = json.load(f) or {}
            except (OSError, ValueError):
                pass
            return jsonify({"ok": True,
                            "unlinked": er.unlinked_actions(),
                            "self_view": er.self_view_stats(),
                            "consolidation": status})
        except Exception as exc:
            return jsonify({"ok": False, "error": type(exc).__name__}), 503

    @app.route("/admin/api/bot/qingyi/repair-action", methods=["POST"])
    def api_qingyi_repair_action():
        if not _qingyi_admin():
            return jsonify({"error": "unauthorized"}), 401
        if not _qingyi_csrf_ok():
            return jsonify({"error": "csrf"}), 403
        body = request.get_json(silent=True)
        if not isinstance(body, dict) or set(body) - {"action_id"}:
            return jsonify({"ok": False, "error": "invalid_request"}), 400
        try:
            res = _evidence_module().repair_action(str(body.get("action_id") or ""))
            return jsonify(res), (200 if res["ok"] else 400)
        except Exception as exc:
            return jsonify({"ok": False, "error": type(exc).__name__}), 503

    @app.route("/admin/api/bot/qingyi/run-consolidation", methods=["POST"])
    def api_qingyi_run_consolidation():
        """人工触发整理/历史回顾。后台线程跑，立即返回，避免网关 504。

        mode=new 整点整理（新对话）；mode=history 从近 N 天历史做自我修订。
        结果写 ops/consolidation_status.json，面板刷新读取。
        """
        if not _qingyi_admin():
            return jsonify({"error": "unauthorized"}), 401
        if not _qingyi_csrf_ok():
            return jsonify({"error": "csrf"}), 403
        body = request.get_json(silent=True) or {}
        mode = str(body.get("mode") or "history")
        import threading
        import sys
        bot_dir = str(Path(__file__).resolve().parent.parent / "bot")
        if bot_dir not in sys.path:
            sys.path.insert(0, bot_dir)

        def _run():
            import asyncio
            import json as _json
            # web 进程默认不带模型密钥，先加载 config.env，否则 LLM 调用 RuntimeError。
            try:
                cfgp = os.path.join(os.getenv("DATA_DIR", "./data"), "..", "config.env")
                if not os.path.isfile(cfgp):
                    cfgp = "/opt/qqbot/config.env"
                for line in open(cfgp, encoding="utf-8"):
                    line = line.strip()
                    if line and not line.startswith("#") and "=" in line:
                        k, v = line.split("=", 1)
                        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))
            except OSError:
                pass
            import persona_growth
            import llm_router

            async def call_llm(prompt):
                return await llm_router.call_text(
                    [{"role": "user", "content": prompt}], max_tokens=900, timeout=90)

            try:
                if mode == "new":
                    res = asyncio.run(persona_growth.consolidate(call_llm))
                else:
                    res = asyncio.run(persona_growth.reflect_history(call_llm, days=14))
            except Exception as exc:
                res = {"ok": False, "reason": type(exc).__name__}
            try:
                p = os.path.join(os.getenv("DATA_DIR", "./data"), "ops",
                                 "consolidation_status.json")
                os.makedirs(os.path.dirname(p), exist_ok=True)
                with open(p, "w", encoding="utf-8") as f:
                    _json.dump({"mode": mode, "at": time.time(), "result": res}, f,
                               ensure_ascii=False)
            except Exception:
                pass

        threading.Thread(target=_run, daemon=True).start()
        return jsonify({"ok": True, "started": True, "mode": mode})

    def _annotate_module():
        import sys
        bot_dir = str(Path(__file__).resolve().parent.parent / "bot")
        if bot_dir not in sys.path:
            sys.path.insert(0, bot_dir)
        import annotation_queue
        return annotation_queue

    def _qingyi_takeover():
        status = _expression_gate().gate_status()
        return {"active": status["active"], "granted": status["signoff_granted"],
                "ready": status["ready"], "mode": status["mode"],
                "source": status["source"], "reasons": status["reasons"]}

    @app.route("/admin/api/bot/annotate/queue", methods=["GET"])
    def api_annotate_queue():
        if not _qingyi_admin():
            return jsonify({"error": "unauthorized"}), 401
        try:
            aq = _annotate_module()
            return jsonify({"ok": True, "samples": aq.samples(limit=8),
                            "status": aq.status()})
        except Exception as exc:
            return jsonify({"ok": False, "error": type(exc).__name__}), 503

    @app.route("/admin/api/bot/annotate/status", methods=["GET"])
    def api_annotate_status():
        if not _qingyi_admin():
            return jsonify({"error": "unauthorized"}), 401
        try:
            return jsonify({"ok": True, **_annotate_module().status()})
        except Exception as exc:
            return jsonify({"ok": False, "error": type(exc).__name__}), 503

    @app.route("/admin/api/bot/annotate/submit", methods=["POST"])
    def api_annotate_submit():
        if not _qingyi_admin():
            return jsonify({"error": "unauthorized"}), 401
        if not _qingyi_csrf_ok():
            return jsonify({"error": "csrf"}), 403
        body = request.get_json(silent=True)
        if not isinstance(body, dict) or set(body) - {"store", "id", "event_ids", "note", "group_id"}:
            return jsonify({"ok": False, "error": "invalid_request"}), 400
        try:
            aq = _annotate_module()
            res = aq.submit(str(body.get("store") or ""), str(body.get("id") or ""),
                            body.get("event_ids") or [], str(body.get("note") or ""),
                            group_id=body.get("group_id"), by="panel")
            return jsonify({**res, "status": aq.status()}), (200 if res["ok"] else 400)
        except Exception as exc:
            return jsonify({"ok": False, "error": type(exc).__name__}), 503

    @app.route("/admin/api/bot/annotate/autolink", methods=["POST"])
    def api_annotate_autolink():
        if not _qingyi_admin():
            return jsonify({"error": "unauthorized"}), 401
        if not _qingyi_csrf_ok():
            return jsonify({"error": "csrf"}), 403
        body = request.get_json(silent=True) or {}
        try:
            limit = max(1, min(500, int(body.get("limit") or 100)))
        except (TypeError, ValueError):
            limit = 100
        try:
            aq = _annotate_module()
            res = aq.auto_link(limit=limit)
            return jsonify({"ok": True, **res, "status": aq.status()})
        except Exception as exc:
            return jsonify({"ok": False, "error": type(exc).__name__}), 503

    @app.route("/admin/api/bot/annotate/delete", methods=["POST"])
    def api_annotate_delete():
        if not _qingyi_admin():
            return jsonify({"error": "unauthorized"}), 401
        if not _qingyi_csrf_ok():
            return jsonify({"error": "csrf"}), 403
        body = request.get_json(silent=True)
        if not isinstance(body, dict) or set(body) - {"store", "id", "group_id"}:
            return jsonify({"ok": False, "error": "invalid_request"}), 400
        try:
            aq = _annotate_module()
            res = aq.delete(str(body.get("store") or ""), str(body.get("id") or ""),
                            group_id=body.get("group_id"), by="panel")
            return jsonify({**res, "status": aq.status()}), (200 if res["ok"] else 400)
        except Exception as exc:
            return jsonify({"ok": False, "error": type(exc).__name__}), 503

    @app.route("/admin/api/bot/annotate/confirm", methods=["POST"])
    def api_annotate_confirm():
        if not _qingyi_admin():
            return jsonify({"error": "unauthorized"}), 401
        if not _qingyi_csrf_ok():
            return jsonify({"error": "csrf"}), 403
        body = request.get_json(silent=True)
        if not isinstance(body, dict) or set(body) - {"store", "id", "note", "group_id"}:
            return jsonify({"ok": False, "error": "invalid_request"}), 400
        try:
            aq = _annotate_module()
            res = aq.confirm(str(body.get("store") or ""), str(body.get("id") or ""),
                             str(body.get("note") or ""), group_id=body.get("group_id"),
                             by="panel")
            return jsonify({**res, "status": aq.status()}), (200 if res["ok"] else 400)
        except Exception as exc:
            return jsonify({"ok": False, "error": type(exc).__name__}), 503

    @app.route("/admin/api/bot/qingyi/organic", methods=["GET"])
    def api_qingyi_organic():
        if not _qingyi_admin():
            return jsonify({"error": "unauthorized"}), 401
        try:
            path = os.path.join(os.getenv("DATA_DIR", "./data"), "ops", "organic_history.json")
            with open(path, encoding="utf-8") as f:
                hist = json.load(f) or []
            return jsonify({"ok": True, "history": hist[-60:]})
        except (OSError, ValueError):
            return jsonify({"ok": True, "history": []})

    @app.route("/admin/api/bot/qingyi/capabilities", methods=["GET"])
    def api_qingyi_capabilities():
        if not _qingyi_admin():
            return jsonify({"error":"unauthorized"}),401
        try:
            _qingyi_modules()
            import capability_audit
            return jsonify(capability_audit.status())
        except Exception as exc:
            return jsonify({"ok":False,"error":type(exc).__name__}),503

    @app.route("/admin/api/bot/qingyi/capabilities/evaluate", methods=["POST"])
    def api_qingyi_capability_evaluate():
        if not _qingyi_admin():
            return jsonify({"error":"unauthorized"}),401
        if not _qingyi_csrf_ok():
            return jsonify({"error":"csrf"}),403
        try:
            _qingyi_modules()
            import capability_audit
            report=capability_audit.evaluate()
            return jsonify({"ok":report["failed"]==0,"evaluation":report})
        except Exception as exc:
            return jsonify({"ok":False,"error":type(exc).__name__}),503

    @app.route("/admin/api/bot/qingyi/overview", methods=["GET"])
    def api_qingyi_overview():
        if not _qingyi_admin():
            return jsonify({"error": "unauthorized"}), 401
        try:
            jobs, roadmap = _qingyi_modules()
            latest = jobs.latest()
            report = jobs.read_report(latest["run_id"]) if latest else None
            # 目录版本变了以后，旧报告里的任务状态已经过时（新任务/新默认值会被
            # 旧快照盖住）。代码/解释器 binding 或数据根变了同样过时（§23.4）：
            # 只认与当前目录和当前身份都一致的报告，否则回退到实时目录。
            import qingyi_preflight as _qp
            identity = _qp.report_identity()

            def _is_fresh(rep):
                return bool(rep and rep.get("tasks") is not None
                            and rep.get("catalog_version") == _qp.CATALOG_VERSION
                            and rep.get("binding_digest") == identity["binding_digest"]
                            and rep.get("data_identity_digest") == identity["data_identity_digest"])

            # 优先用本轮巡检刚测出来的那份：任务状态才不会慢一拍
            # （刚做完的还写着「拟议」，主人当然会以为没同步）。
            source = "job"
            round_report = _qingyi_round_report()
            if _is_fresh(round_report):
                report = round_report
                source = "round"
            fresh = _is_fresh(report)
            if fresh:
                progress = {"stages": report.get("stages", []),
                            "tasks": report.get("tasks", []),
                            "validation": report.get("validation", {"ok": False, "reason": "report_invalid"})}
            else:
                progress = roadmap.summary(projection={"tasks": {}})

            # ── 当前进度 / 历史报告分开 ──
            # 旧实现把「本轮算好的 progress」和「旧 report」一起返回，前端读的是
            # d.report.tasks（旧对象），于是刚测出来的状态被上一份报告盖回去，
            # 面板就会一直显示过期进度。这里显式给一份 current_progress，
            # 并把「为什么这份报告不能当当前状态」写出来。判据仍用原 _is_fresh，
            # 不改 phase_audit 的任何结论。
            _stale_reasons = []
            if not report:
                _stale_reasons.append("no_report")
            else:
                if report.get("catalog_version") != _qp.CATALOG_VERSION:
                    _stale_reasons.append("catalog_changed")
                if report.get("binding_digest") != identity["binding_digest"]:
                    _stale_reasons.append("binding_mismatch")
                if report.get("data_identity_digest") != identity["data_identity_digest"]:
                    _stale_reasons.append("data_root_changed")
            current_progress = {
                "schema_version": 2,
                "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S+08:00", time.localtime()),
                "stages": progress.get("stages", []),
                "tasks": progress.get("tasks", []),
                "validation": progress.get("validation", {}),
                "freshness": {
                    "engineering": "valid" if fresh else "stale",
                    "organic": str((report or {}).get("scope_status") or "unknown"),
                    "report": "fresh" if fresh else "stale",
                },
                "stale_reasons": _stale_reasons,
            }
            return jsonify({
                "ok": True,
                "overview_reads_only": True,
                "current_progress": current_progress,
                "historical_reports": ([{"id": (latest or {}).get("run_id"),
                                         "generated_at": (latest or {}).get("started_at"),
                                         "stale_reasons": _stale_reasons}]
                                       if latest else []),
                "latest_job": latest,
                "report": report,
                "report_source": source,
                # 前端拿它跟报告逐字段比对；只给布尔会在轮询换新报告后失真。
                "identity": {**identity, "catalog_version": _qp.CATALOG_VERSION},
                # 与 QQ 通知同源：同一份 frontier 决定「可做/待批」。
                "next": _qingyi_plan(),
                # 人工授权账本：面板据此显示「已批准/已否决」并决定按钮状态。
                "approvals": {k: (v or {}).get("decision")
                              for k, v in (_qingyi_ops_state().get("approvals") or {}).items()},
                # 实际语气来源与独立的阶段验收并列呈现。
                "takeover": _qingyi_takeover(),
                **progress,
                "authorization": {"stage3": False, "expression_control": False,
                                  "deployment": False, "automatic_progress": False},
            })
        except Exception as exc:
            return jsonify({"ok": False, "error": type(exc).__name__}), 503

    @app.route("/admin/api/bot/qingyi/preflight", methods=["POST"])
    def api_qingyi_preflight():
        if not _qingyi_admin():
            return jsonify({"error": "unauthorized"}), 401
        if not _qingyi_csrf_ok():
            return jsonify({"error": "csrf"}), 403
        body = request.get_json(silent=True)
        if not isinstance(body, dict) or set(body) - {"profile"}:
            return jsonify({"error": "invalid_preflight_request"}), 400
        profile = body.get("profile", "evidence")
        if profile not in ("evidence", "isolated"):
            return jsonify({"error": "invalid_preflight_request"}), 400
        try:
            jobs, _ = _qingyi_modules()
            result = jobs.start(profile=profile)
            return jsonify({"ok": result.get("state") in ("queued", "running"),
                            "authorization_granted": False, **result}), (202 if result.get("state") == "queued" else 200)
        except ValueError as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400
        except Exception as exc:
            return jsonify({"ok": False, "error": type(exc).__name__}), 503

    @app.route("/admin/api/bot/qingyi/preflight/<run_id>", methods=["GET"])
    def api_qingyi_preflight_status(run_id):
        if not _qingyi_admin():
            return jsonify({"error": "unauthorized"}), 401
        if not re.fullmatch(r"[0-9a-f]{32}", str(run_id or "")):
            return jsonify({"error": "invalid_run_id"}), 400
        jobs, _ = _qingyi_modules()
        row = jobs.get(run_id)
        if row is None:
            return jsonify({"error": "not_found"}), 404
        report = jobs.read_report(run_id) if row.get("state") in ("pass", "blocked", "unknown") else None
        return jsonify({"ok": True, "job": row, "report": report})

    @app.route("/admin/api/bot/qingyi/preflight/<run_id>/download", methods=["GET"])
    def api_qingyi_preflight_download(run_id):
        if not _qingyi_admin():
            return jsonify({"error": "unauthorized"}), 401
        if not re.fullmatch(r"[0-9a-f]{32}", str(run_id or "")):
            return jsonify({"error": "invalid_run_id"}), 400
        jobs, _ = _qingyi_modules()
        row = jobs.get(run_id)
        if row is None or row.get("state") not in ("pass", "blocked", "unknown"):
            return jsonify({"error": "not_found"}), 404
        report = jobs.read_report(run_id)
        if report is None:
            return jsonify({"error": "report_missing"}), 404
        return Response(json.dumps(report, ensure_ascii=False, sort_keys=True, allow_nan=False),
                        mimetype="application/json", headers={
                            "Content-Disposition": 'attachment; filename="qingyi-%s.json"' % run_id,
                            "Cache-Control": "no-store"})

    @app.route("/admin/api/bot/activity")
    def api_activity():
        """她自己查过什么、刷到什么、记住了什么、主动讲过什么。

        只读，且只给 admin session —— 这份流水里会有她查到的原文片段，
        不该挂在没人管的地址上。
        """
        if not session.get("ceylan_admin"):
            return jsonify({"error": "unauthorized"}), 401

        def _load(name):
            import sys as _sys
            from pathlib import Path as _P
            _bot = str(_P(__file__).resolve().parent.parent / "bot")
            if _bot not in _sys.path:
                _sys.path.insert(0, _bot)
            return __import__(name)

        out = {"ok": True, "events": [], "counts": {}, "curiosity": {},
               "bili": {}, "errors": []}
        try:
            al = _load("activity_log")
            out["events"] = al.recent(limit=60)
            out["counts"] = al.stats()
        except Exception as e:
            out["errors"].append("activity_log: %s" % type(e).__name__)
        try:
            cu = _load("curiosity")
            topics = cu.all_topics()[:20]
            out["curiosity"] = {
                "stats": cu.stats(),
                "topics": [{"topic": t.get("topic"), "state": t.get("state"),
                            "seed_from": t.get("seed_from"),
                            "score": cu.score_at(t.get("topic") or ""),
                            "mentions": t.get("mentions"),
                            "fails": t.get("fails")}
                           for t in topics]}
        except Exception as e:
            out["errors"].append("curiosity: %s" % type(e).__name__)
        try:
            bl = _load("bili")
            out["bili"] = {"stats": bl.stats(), "notes": bl.latest_notes(10)}
        except Exception as e:
            out["errors"].append("bili: %s" % type(e).__name__)
        return jsonify(out)

    def _media():
        """上传校验模块（在 bot/ 下，和 whisper 同一套导入路子）。"""
        try:
            import sys as _sys
            from pathlib import Path as _P
            _bot = str(_P(__file__).resolve().parent.parent / "bot")
            if _bot not in _sys.path:
                _sys.path.insert(0, _bot)
            import media_upload
            return media_upload
        except Exception:
            return None

    @app.route("/admin/api/bot/photo", methods=["GET", "POST"])
    def api_photo():
        """给她发一张图（悄悄话通道），并看她记下的看图笔记。

        安全口径逐条写死：只认 admin session；文件名一律由内容哈希生成，
        客户端给的名字只用于取扩展名参与白名单判断；类型走扩展名 + 文件头双重，
        并且两者必须一致；大小有上限；落盘限定在 uploads 目录内。
        不收 svg —— 它能带脚本，落进可访问目录就是存储型 XSS。
        """
        if not session.get("ceylan_admin"):
            return jsonify({"error": "unauthorized"}), 401
        mod = _media()
        if mod is None:
            return jsonify({"error": "模块加载失败"}), 500
        w = _whisper()

        if request.method == "GET":
            try:
                import vision_notes as _vn
                notes = _vn.latest_notes(scene="private", limit=20)
                return jsonify({"ok": True,
                                "notes": notes,
                                "queue": (w.snapshot() or {}).get("images") or [],
                                "stats": mod.stats()})
            except Exception as e:
                return jsonify({"error": str(e)[:120]}), 500

        f = request.files.get("photo") or request.files.get("file")
        if f is None:
            return jsonify({"error": "没收到文件"}), 400
        try:
            _limit = 10 * 1024 * 1024
            body = f.stream.read(_limit + 1)
            if len(body) > _limit:
                return jsonify({"error": "图片超过 10 MB 上限"}), 413
        except Exception as e:
            return jsonify({"error": "读取失败: " + str(e)[:80]}), 400
        name = str(f.filename or "")
        try:
            path = mod.save_upload(body, name)
        except Exception as e:
            # 校验不过就是 4xx，别把原因吞成 500
            return jsonify({"error": str(e)[:140]}), 400
        caption = str(request.form.get("caption") or "")[:120]
        rec = None
        try:
            rec = w.add_image(path, by="father", caption=caption)
        except Exception as e:
            return jsonify({"ok": False, "error": "入队失败: " + str(e)[:80],
                            "path": path}), 500
        # token 是「天/文件名」形式的相对标记：愿望墙要带图时只能回传这个，
        # 绝对路径永不交给前端，回读时再按标记重新校验一遍。
        return jsonify({"ok": True, "image": rec, "token": mod.token(path),
                        "bytes": len(body or b"")})


    @app.route("/admin/api/bot/photo/file")
    def api_photo_file():
        """回读一张已经落在 uploads 里的图（愿望墙缩略图用）。

        只认 `YYYY-MM-DD/<哈希>.<白名单扩展名>` 这一种标记；不合法就 404，
        不去猜调用方想要哪个文件。管理会话门控与 API 一致。
        """
        if not session.get("ceylan_admin"):
            return jsonify({"error": "unauthorized"}), 401
        mod = _media()
        if mod is None:
            return jsonify({"error": "模块加载失败"}), 500
        path = mod.resolve(request.args.get("name")
                           or request.args.get("token") or "")
        if not path:
            return jsonify({"error": "not_found"}), 404
        from flask import send_file as _send
        resp = _send(path, conditional=True)
        resp.headers["Cache-Control"] = "private, max-age=300"
        return resp


    @app.route("/admin/api/bot/wishes", methods=["GET", "POST"])
    def api_wishes():
        """愿望墙 + 悄悄话。只活在控制台，不进 QQ，但会写进她的记忆。"""
        if not session.get("ceylan_admin"):
            return jsonify({"error": "unauthorized"}), 401
        try:
            w = _whisper()
        except Exception as e:
            return jsonify({"error": "模块加载失败: " + str(e)[:100]}), 500

        if request.method == "GET":
            data = w.snapshot()
            data["ok"] = True
            return jsonify(data)

        body = request.get_json(silent=True) or {}
        if not isinstance(body, dict):
            return jsonify({"error": "请求格式不正确"}), 400
        action = str(body.get("action") or "").strip()
        text = str(body.get("text") or "").strip()

        try:
            if action == "say":
                if not text:
                    return jsonify({"error": "说点什么"}), 400
                w.queue_request("chat", text)
                return jsonify({"ok": True, "queued": True})

            if action == "reply_wish":
                wid = str(body.get("wish_id") or "").strip()
                if not wid or not text:
                    return jsonify({"error": "缺少 wish_id 或内容"}), 400
                if w.queue_request("wish", text, wid) is None:
                    return jsonify({"error": "这条愿望已找不到"}), 404
                return jsonify({"ok": True, "queued": True})

            if action == "add_wish":
                if not text:
                    return jsonify({"error": "写点什么"}), 400
                # 带的图必须是刚才真的上传成功、且还能按标记解析回来的文件；
                # 校验不过就照写愿望，但把「图没挂上」说清楚，不静默吞掉。
                mark = str(body.get("image") or "").strip()[:80]
                image_error = ""
                if mark:
                    mod = _media()
                    if mod is None or not mod.resolve(mark):
                        image_error = "图不在 uploads 里，只记了文字"
                        mark = ""
                rec = w.add_wish(text, body.get("kind") or "want",
                                 by="father", image=mark)
                return jsonify({"ok": True, "wish": rec,
                                "image_error": image_error})

            if action == "close_wish":
                ok = w.close_wish(str(body.get("wish_id") or ""))
                return jsonify({"ok": bool(ok)})

            return jsonify({"error": "未知操作: " + action}), 400
        except Exception as e:
            return jsonify({"error": "失败: " + str(e)[:120]}), 500

    @app.route("/admin/api/bot/persona-self", methods=["GET", "POST"])
    def api_persona_self():
        """她的人格成长档案。

        【同步铁律】读和写都必须走 persona_store（SQLite），
        不能直接改 self.json —— 那是导出备份，机器人只认数据库。
        之前面板写 JSON，机器人读 SQLite，手工加的记忆会静默丢失。
        """
        if not session.get("ceylan_admin"):
            return jsonify({"error": "unauthorized"}), 401

        import sys as _sys
        bot_dir = str(Path(__file__).parent.parent / "bot")
        if bot_dir not in _sys.path:
            _sys.path.insert(0, bot_dir)
        import persona_store as ps

        data_dir = Path(os.getenv("DATA_DIR", "./data"))
        journal = data_dir / "persona" / "journal.jsonl"
        FIELDS = ("facts", "experiences", "likes", "dislikes", "curious")

        def _profile():
            prof = {k: ps.items(k) for k in FIELDS}
            for k in ("self_view", "voice", "stats", "revision", "updated",
                      "last_consolidated"):
                v = ps.get_meta(k)
                if v is not None:
                    prof[k] = v
            return prof

        out = {"ok": True, "exists": True, "profile": _profile(), "journal_lines": 0,
               "backend": "sqlite", "counts": ps.counts()}
        try:
            if journal.exists():
                with open(journal, encoding="utf-8") as f:
                    out["journal_lines"] = sum(1 for _ in f)
        except Exception:
            pass

        if request.method == "POST":
            body = request.get_json(silent=True) or {}
            action = str(body.get("action") or "update").strip()
            try:
                if action == "add":
                    field = str(body.get("field") or "facts").strip()
                    text = str(body.get("text") or "").strip()
                    if field not in FIELDS:
                        return jsonify({"error": "不支持的字段: " + field}), 400
                    if not text:
                        return jsonify({"error": "内容不能为空"}), 400
                    ps.add(field, text)

                elif action == "remove":
                    field = str(body.get("field") or "facts").strip()
                    idx = int(body.get("index", -1))
                    arr = ps.items(field)
                    if 0 <= idx < len(arr):
                        ps.delete(field, arr[idx])

                elif action == "edit":
                    field = str(body.get("field") or "facts").strip()
                    idx = int(body.get("index", -1))
                    text = str(body.get("text") or "").strip()
                    arr = ps.items(field)
                    if 0 <= idx < len(arr) and text:
                        ps.delete(field, arr[idx])
                        ps.add(field, text)

                elif action == "self_view":
                    ps.set_meta("self_view", str(body.get("text") or "")[:600])

                else:
                    return jsonify({"error": "未知操作: " + action}), 400

                prof = _profile()
                prof["revision"] = int(prof.get("revision", 0) or 0) + 1
                prof["updated"] = time.time()
                ps.set_meta("revision", prof["revision"])
                ps.set_meta("updated", prof["updated"])

                # 同时刷一份 JSON 导出，方便人工查看/备份（失败不影响）
                try:
                    import safe_store as _ss_self
                    sf = data_dir / "persona" / "self.json"
                    sf.parent.mkdir(parents=True, exist_ok=True)
                    _ss_self.atomic_write_json(str(sf), prof)
                except Exception:
                    pass

                out["profile"] = prof
                out["counts"] = ps.counts()
                return jsonify({"ok": True, "profile": prof,
                                "counts": out["counts"]})
            except Exception as e:
                return jsonify({"error": "写入失败: " + str(e)[:100]}), 500

        return jsonify(out)

    def _custom_mem_path():
        return Path(os.getenv("DATA_DIR", "./data")) / "memory" / "custom_memory.json"

    def _load_custom_memory():
        dd = _custom_mem_path()
        try:
            if dd.exists():
                return (json.loads(dd.read_text(encoding="utf-8")) or {}).get("entries") or []
        except Exception:
            pass
        return []

    def _save_custom_memory(entries):
        import safe_store as _ss_cm
        dd = _custom_mem_path()
        dd.parent.mkdir(parents=True, exist_ok=True)
        clean = []
        for it in entries or []:
            txt = str((it or {}).get("text") or "").strip()
            if not txt:
                continue
            clean.append({
                "id": str((it or {}).get("id") or secrets.token_hex(4)),
                "text": txt[:300],
                "ts": float((it or {}).get("ts") or time.time()),
            })
        clean = clean[-60:]
        if not _ss_cm.atomic_write_json(str(dd), {"entries": clean}):
            raise OSError("custom_memory_write_failed")
        return clean

    @app.route("/admin/api/bot/custom-memory", methods=["GET", "POST"])
    def api_custom_memory():
        """主人亲手写的记忆：增删改查。"""
        if not session.get("ceylan_admin"):
            return jsonify({"error": "unauthorized"}), 401
        if request.method == "GET":
            items = _load_custom_memory()
            return jsonify({"entries": items, "count": len(items)})
        data = request.get_json(silent=True) or {}
        action = str(data.get("action") or "add").strip().lower()
        dd = _custom_mem_path()
        dd.parent.mkdir(parents=True, exist_ok=True)
        try:
            import safe_store as _ss_cm
            with _ss_cm.file_transaction(str(dd)):
                if action == "add":
                    text = str(data.get("text") or "").strip()
                    if not text:
                        return jsonify({"error": "内容为空"}), 400
                    items = _load_custom_memory()
                    items.append({"id": secrets.token_hex(4), "text": text[:300], "ts": time.time()})
                    items = _save_custom_memory(items)
                    return jsonify({"ok": True, "entries": items, "count": len(items)})
                if action == "delete":
                    eid = str(data.get("id") or "").strip()
                    items = [x for x in _load_custom_memory() if str(x.get("id")) != eid]
                    items = _save_custom_memory(items)
                    return jsonify({"ok": True, "entries": items, "count": len(items)})
                if action == "replace":
                    items = _save_custom_memory(data.get("entries") or [])
                    return jsonify({"ok": True, "entries": items, "count": len(items)})
            return jsonify({"error": "未知操作"}), 400
        except Exception as e:
            return jsonify({"error": str(e)[:150]}), 500

    _TEXT_ASSET_MIMES = frozenset({
        "text/css", "application/javascript", "text/javascript", "image/svg+xml"
    })
    _ASSET_CACHE_LOCK = threading.Lock()
    _ASSET_CACHE = {}

    _SANCTUM_MIMES = {
        ".js": "application/javascript",
        ".mjs": "application/javascript",
        ".css": "text/css",
        ".svg": "image/svg+xml",
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".webp": "image/webp",
        ".woff2": "font/woff2",
        ".json": "application/json",
    }

    @app.route("/admin/sanctum/<path:subpath>", methods=["GET"])
    def admin_sanctum_asset(subpath):
        root = SANCTUM_DIR.resolve()
        try:
            target = (root / subpath).resolve()
            target.relative_to(root)
        except Exception:
            return "not found", 404
        mime = _SANCTUM_MIMES.get(target.suffix.lower())
        if not mime or not target.is_file():
            return "not found", 404
        is_hashed_asset = subpath.startswith("assets/")
        cache_ctrl = (
            "public, max-age=31536000, immutable"
            if is_hashed_asset
            else "public, max-age=604800, stale-while-revalidate=86400"
        )
        if mime not in _TEXT_ASSET_MIMES:
            resp = send_file(target, mimetype=mime, max_age=604800, conditional=True)
            resp.headers["Cache-Control"] = cache_ctrl
            return resp
        st = target.stat()
        key = ("sanctum:" + subpath, st.st_mtime_ns, st.st_size)
        with _ASSET_CACHE_LOCK:
            cached = _ASSET_CACHE.get(key)
        if cached is None:
            raw = target.read_bytes()
            gz = gzip.compress(raw, compresslevel=6)
            etag = '"' + hashlib.sha256(raw).hexdigest()[:16] + '"'
            cached = (raw, gz, etag)
            with _ASSET_CACHE_LOCK:
                _ASSET_CACHE[key] = cached
        raw, gz, etag = cached
        headers = {
            "ETag": etag,
            "Cache-Control": cache_ctrl,
            "Vary": "Accept-Encoding",
        }
        inm = request.headers.get("If-None-Match", "")
        if etag in inm or etag.strip('"') in inm:
            return Response(status=304, headers=headers)
        accepts_gz = "gzip" in request.headers.get("Accept-Encoding", "").lower()
        if accepts_gz and len(gz) < len(raw):
            headers["Content-Encoding"] = "gzip"
            headers["Content-Length"] = str(len(gz))
            return Response(gz, status=200, mimetype=mime, headers=headers)
        headers["Content-Length"] = str(len(raw))
        return Response(raw, status=200, mimetype=mime, headers=headers)

    @app.route("/admin/assets/<name>", methods=["GET"])
    def admin_asset(name):
        mime = ASSET_TYPES.get(name)
        path = STATIC_DIR / name
        if not mime or not path.is_file():
            return "not found", 404
        if mime not in _TEXT_ASSET_MIMES:
            return send_file(path, mimetype=mime, max_age=86400, conditional=True)
        st = path.stat()
        key = (name, st.st_mtime_ns, st.st_size)
        with _ASSET_CACHE_LOCK:
            cached = _ASSET_CACHE.get(key)
        if cached is None:
            raw = path.read_bytes()
            gz = gzip.compress(raw, compresslevel=6)
            etag = '"' + hashlib.sha256(raw).hexdigest()[:16] + '"'
            cached = (raw, gz, etag)
            with _ASSET_CACHE_LOCK:
                for old_k in [k for k in _ASSET_CACHE if k[0] == name]:
                    _ASSET_CACHE.pop(old_k, None)
                _ASSET_CACHE[key] = cached
        raw, gz, etag = cached
        headers = {
            "ETag": etag,
            "Cache-Control": "public, max-age=86400",
            "Vary": "Accept-Encoding",
        }
        inm = request.headers.get("If-None-Match", "")
        if etag in inm or etag.strip('"') in inm:
            return Response(status=304, headers=headers)
        accepts_gz = "gzip" in request.headers.get("Accept-Encoding", "").lower()
        if accepts_gz and len(gz) < len(raw):
            headers["Content-Encoding"] = "gzip"
            headers["Content-Length"] = str(len(gz))
            return Response(gz, status=200, mimetype=mime, headers=headers)
        headers["Content-Length"] = str(len(raw))
        return Response(raw, status=200, mimetype=mime, headers=headers)

    @app.after_request
    def _security_headers(resp):
        """安全响应头。

        HSTS：让浏览器之后一律用 HTTPS，减少移动端「不安全」提示。
        CSP：全部资源都是同源内联/外链，不放开任何第三方，降低被误报的概率。
        """
        try:
            if request.path.startswith("/admin"):
                resp.headers.setdefault(
                    "Strict-Transport-Security", "max-age=31536000; includeSubDomains")
                resp.headers.setdefault(
                    "Content-Security-Policy",
                    "default-src 'self'; "
                    "img-src 'self' data: blob:; "
                    "media-src 'self' blob:; "
                    "style-src 'self' 'unsafe-inline'; "
                    "script-src 'self' 'unsafe-inline'; "
                    "connect-src 'self'; "
                    "object-src 'none'; base-uri 'self'; frame-ancestors 'none'")
                resp.headers.setdefault("X-Frame-Options", "DENY")
                resp.headers.setdefault("X-Content-Type-Options", "nosniff")
                resp.headers.setdefault("Referrer-Policy", "same-origin")
        except Exception:
            pass
        return resp

    def _transport_mod():
        try:
            import sys as _sys
            from pathlib import Path as _P
            _bot = str(_P(__file__).resolve().parent.parent / "bot")
            if _bot not in _sys.path:
                _sys.path.insert(0, _bot)
            import onebot_transport
            return onebot_transport
        except Exception:
            return None

    def _direct_chat_mod():
        try:
            import sys as _sys
            from pathlib import Path as _P
            _bot = str(_P(__file__).resolve().parent.parent / "bot")
            if _bot not in _sys.path:
                _sys.path.insert(0, _bot)
            import direct_chat
            return direct_chat
        except Exception:
            return None

    def _read_bot_status_file():
        data_dir = Path(os.getenv("DATA_DIR", "./data"))
        st_file = Path(os.getenv("CEYLAN_BOT_STATUS_FILE", str(data_dir / "bot_status.json")))
        try:
            if st_file.is_file():
                return json.loads(st_file.read_text(encoding="utf-8")) or {}
        except Exception:
            pass
        return {}

    def _collect_transport_status():
        tmod = _transport_mod()
        cfg = tmod.load_config() if tmod else {
            "ws_url": "ws://127.0.0.1:3001", "redacted_url": "ws://127.0.0.1:3001",
            "host": "127.0.0.1", "port": 3001, "backend_mode": "auto",
            "backend_name": "OneBot v11", "qr_path": "", "qr_url": "",
        }
        native = cfg["backend_mode"] == "native"
        port_ok = bool(tmod.tcp_endpoint_open(cfg["ws_url"], timeout=1.5)) if tmod and not native else False
        probe = {}
        if port_ok and tmod:
            probe = tmod.probe_onebot_ws(cfg["ws_url"], cfg.get("access_token"), timeout=3.0)
        dc = _direct_chat_mod()
        dc_snap = dc.snapshot(limit=1) if dc else {}
        bot_st = _read_bot_status_file()
        return {
            "backend_mode": cfg["backend_mode"],
            "backend_name": cfg["backend_name"],
            "endpoint": cfg["redacted_url"],
            "port_ok": port_ok,
            "onebot_online": _native_online(bot_st) if native else (
                bool(probe.get("online")) if probe else bool(bot_st.get("online"))),
            "user_id": probe.get("user_id") or "",
            "nickname": probe.get("nickname") or "",
            "bot_transport": bot_st.get("transport") or {},
            "direct_chat": {
                "online": bool(dc_snap.get("brain_online")),
                "pending": int(dc_snap.get("pending") or 0),
                "heartbeat_age_sec": dc_snap.get("heartbeat_age_sec"),
            },
        }

    def _native_online(status):
        from datetime import datetime, timezone
        transport = status.get("transport") or {}
        try:
            age = (datetime.now(timezone.utc) - datetime.fromisoformat(status["received_at"])).total_seconds()
        except (ValueError, TypeError, KeyError):
            return False
        return 0 <= age < 120 and transport.get("mode") == "native" and transport.get("online") is True

    @app.route("/admin/api/bot/cluster/status", methods=["GET"])
    def api_cluster_status():
        """Read-only 3-node HA topology snapshot (HK Primary, US Standby, AU Arbiter)."""
        if not session.get("ceylan_admin"):
            return jsonify({"error": "unauthorized", "need_login": True}), 401
        now = time.time()
        candidates = []
        env_obs = os.getenv("HA_OBSERVATION_FILE", "").strip()
        if env_obs:
            candidates.append(Path(env_obs))
        candidates.extend([
            Path("/opt/qingyi-ha/agent_hk_last.json"),
            Path("/opt/qingyi-ha/agent_us_last.json"),
        ])
        envelope = None
        source_file = ""
        for cand in candidates:
            try:
                if cand.is_file():
                    envelope = json.loads(cand.read_text(encoding="utf-8"))
                    source_file = cand.name
                    break
            except Exception:
                continue
        if not isinstance(envelope, dict) or not isinstance(envelope.get("resp"), dict):
            return jsonify({"ok": True, "available": False, "nodes": [], "server_time": now})
        resp = envelope.get("resp") or {}
        st = resp.get("state") or {}
        hk = st.get("hk") or {}
        us = st.get("us") or {}
        au = st.get("au") or {}
        owner = str(st.get("owner") or "hk")
        epoch = int(st.get("epoch") or 0)
        ha_state = str(st.get("state") or "UNKNOWN")
        maintenance = bool(st.get("maintenance"))
        hk_age = int(max(0, now - float(hk.get("ts") or 0))) if hk.get("ts") else None
        us_age = int(max(0, now - float(us.get("ts") or 0))) if us.get("ts") else None
        au_ts = au.get("last_probe_ts") or au.get("ts") or envelope.get("ts")
        au_age = int(max(0, now - float(au_ts))) if au_ts else None
        sync_age = int(max(0, float(us.get("sync_age_sec")))) if us.get("sync_age_sec") is not None else None
        sync_dbs = int(us.get("sync_db_count") or 0)
        hk_probe_ok = bool(au.get("hk_probe_ok")) or (au.get("hk_probe_status") == 200)
        hk_ok = bool(hk.get("qqbot_active") and hk.get("web_ok") and (hk_age is None or hk_age < 120))
        us_ok = bool(us.get("standby_ready") and (us_age is None or us_age < 120))
        au_ok = bool((resp.get("ok") is not False) and hk_probe_ok and (au_age is None or au_age < 120))
        primary_name = os.getenv("HA_PRIMARY_NAME", "").strip() or "主节点"
        primary_region = os.getenv("HA_PRIMARY_REGION", "").strip() or "Primary · 运行主节点"
        standby_name = os.getenv("HA_STANDBY_NAME", "").strip() or "热备节点"
        standby_region = os.getenv("HA_STANDBY_REGION", "").strip() or "Standby · 备用节点"
        arbiter_name = os.getenv("HA_ARBITER_NAME", "").strip() or "仲裁节点"
        arbiter_region = os.getenv("HA_ARBITER_REGION", "").strip() or "Arbiter · 独立仲裁节点"
        nodes = [
            {
                "id": "PRIMARY",
                "name": primary_name,
                "region": primary_region,
                "role": "PRIMARY" if owner == "hk" else "STANDBY",
                "roleZh": "主节点" if owner == "hk" else "降级备机",
                "online": hk_ok,
                "statusLabel": "ACTIVE" if (hk_ok and owner == "hk") else ("ONLINE" if hk_ok else "DEGRADED"),
                "heartbeatAgeSec": hk_age,
                "epoch": epoch,
                "metrics": [
                    {"label": "主服务 qqbot", "value": "运行中" if hk.get("qqbot_active") else "停止", "ok": bool(hk.get("qqbot_active"))},
                    {"label": "NapCat 网关", "value": "在线" if hk.get("napcat_up") else "离线", "ok": bool(hk.get("napcat_up"))},
                    {"label": "Web 控制台", "value": "HTTP 200" if hk.get("web_ok") else "异常", "ok": bool(hk.get("web_ok"))},
                ],
                "showHostBars": True,
            },
            {
                "id": "STANDBY",
                "name": standby_name,
                "region": standby_region,
                "role": "PRIMARY" if owner == "us" else "STANDBY",
                "roleZh": "接管主跑" if owner == "us" else "热备待命",
                "online": us_ok,
                "statusLabel": "READY" if us_ok else "WARN",
                "heartbeatAgeSec": us_age,
                "epoch": epoch,
                "metrics": [
                    {"label": "灾备就绪态", "value": "已校验就绪" if us.get("standby_ready") else "未就绪", "ok": bool(us.get("standby_ready"))},
                    {"label": "数据库同步", "value": f"{sync_dbs} / {sync_dbs} DBs" if sync_dbs else "同步中", "ok": sync_dbs > 0},
                    {"label": "最近同步距今", "value": f"{sync_age // 60} 分钟前" if sync_age is not None else "-", "ok": sync_age is not None and sync_age < 10800},
                    {"label": "防双活隔离", "value": "待机关闭" if not us.get("qqbot_active") else "运行中", "ok": owner == "us" or not us.get("qqbot_active")},
                ],
                "showHostBars": False,
            },
            {
                "id": "ARBITER",
                "name": arbiter_name,
                "region": arbiter_region,
                "role": "ARBITER",
                "roleZh": "仲裁节点",
                "online": au_ok,
                "statusLabel": "MAINT" if maintenance else ("QUORUM" if au_ok else "OFFLINE"),
                "heartbeatAgeSec": au_age,
                "epoch": epoch,
                "metrics": [
                    {"label": "集群仲裁态", "value": ha_state, "ok": ha_state in ("ACTIVE_HK", "ACTIVE_US")},
                    {"label": "公网主动探活", "value": f"HTTPS {au.get('hk_probe_status') or '-'}" if hk_probe_ok else "探活失败", "ok": hk_probe_ok},
                    {"label": "连续失败计数", "value": f"{int(au.get('au_probe_fails') or 0)} 次", "ok": int(au.get("au_probe_fails") or 0) == 0},
                    {"label": "维护锁定", "value": "已开启" if maintenance else "正常监控", "ok": not maintenance},
                ],
                "showHostBars": False,
            },
        ]
        return jsonify({
            "ok": True,
            "available": True,
            "source": source_file,
            "owner": owner,
            "state": ha_state,
            "epoch": epoch,
            "maintenance": maintenance,
            "sync_age_sec": sync_age,
            "sync_db_count": sync_dbs,
            "hk_probe_status": au.get("hk_probe_status"),
            "online_count": sum(1 for n in nodes if n["online"]),
            "total_count": len(nodes),
            "nodes": nodes,
            "server_time": now,
        })

    @app.route("/admin/api/bot/transport/status", methods=["GET"])
    def api_transport_status():
        """OneBot 传输层 + 独立直连通道实时状态。"""
        if not session.get("ceylan_admin"):
            return jsonify({"error": "unauthorized", "need_login": True}), 401
        return jsonify({"ok": True, "data": _collect_transport_status()})

    @app.route("/admin/api/bot/pipeline/telemetry", methods=["GET"])
    def api_pipeline_telemetry():
        """Dialogue V2 延迟、上下文体积与实时环境遥测（只读）。"""
        if not session.get("ceylan_admin"):
            return jsonify({"error": "unauthorized", "need_login": True}), 401
        data_dir = Path(os.getenv("DATA_DIR", "./data"))

        def _load_json(filename: str) -> dict:
            p = data_dir / filename
            try:
                if p.exists():
                    raw = json.loads(p.read_text(encoding="utf-8"))
                    return raw if isinstance(raw, dict) else {}
            except Exception:
                pass
            return {}

        stats = _load_json("latency_stats.json")
        today_key = time.strftime("%Y-%m-%d", time.gmtime(time.time() + 8 * 3600))

        def _parse_day_bucket(raw_day: object) -> tuple[dict, dict]:
            if not isinstance(raw_day, dict):
                return ({"n": 0, "avg_s": 0.0, "max_s": 0.0, "over": 0, "stages_avg": {"pre": 0.0, "model": 0.0, "post": 0.0}}, {})
            raw_n = raw_day.get("n")
            if isinstance(raw_n, (int, float)):
                n_val = int(raw_n or 0)
                avg_v = raw_day.get("avg_s")
                if avg_v is None and n_val > 0:
                    total_sum = raw_day.get("sum_s") if raw_day.get("sum_s") is not None else raw_day.get("sum")
                    if total_sum is not None:
                        avg_v = round(float(total_sum) / n_val, 2)
                st_raw = raw_day.get("stages_avg") if isinstance(raw_day.get("stages_avg"), dict) else {}
                return ({
                    "n": n_val,
                    "avg_s": round(float(avg_v or 0.0), 2),
                    "max_s": round(float(raw_day.get("max_s") or raw_day.get("max") or 0.0), 2),
                    "over": int(raw_day.get("over") or 0),
                    "stages_avg": {
                        "pre": round(float(st_raw.get("pre") or raw_day.get("pre_s") or 0.0), 2),
                        "model": round(float(st_raw.get("model") or raw_day.get("model_s") or 0.0), 2),
                        "post": round(float(st_raw.get("post") or raw_day.get("post_s") or 0.0), 2),
                    },
                }, {})
            subs = {
                str(k): v
                for k, v in raw_day.items()
                if isinstance(v, dict) and int(v.get("n") or 0) > 0
            }
            if not subs:
                return ({"n": 0, "avg_s": 0.0, "max_s": 0.0, "over": 0, "stages_avg": {"pre": 0.0, "model": 0.0, "post": 0.0}}, {})
            n_val = sum(int(v.get("n") or 0) for v in subs.values())
            sum_total = sum(float(v.get("sum") or 0.0) for v in subs.values())
            avg_s = round(sum_total / n_val, 2) if n_val > 0 else 0.0
            max_s = round(max((float(v.get("max") or 0.0) for v in subs.values()), default=0.0), 2)
            over = sum(int(v.get("over") or 0) for v in subs.values())
            pre_avg = round(sum(float(v.get("pre") or 0.0) for v in subs.values()) / n_val, 2) if n_val > 0 else 0.0
            model_avg = round(sum(float(v.get("model") or 0.0) for v in subs.values()) / n_val, 2) if n_val > 0 else 0.0
            post_avg = round(sum(float(v.get("post") or 0.0) for v in subs.values()) / n_val, 2) if n_val > 0 else 0.0
            by_kind = {
                k: {
                    "n": int(v.get("n") or 0),
                    "avg_s": round(float(v.get("sum") or 0.0) / max(1, int(v.get("n") or 0)), 2),
                }
                for k, v in subs.items()
            }
            return ({
                "n": n_val,
                "avg_s": avg_s,
                "max_s": max_s,
                "over": over,
                "stages_avg": {"pre": pre_avg, "model": model_avg, "post": post_avg},
            }, by_kind)

        active_key = today_key
        parsed, by_kind = _parse_day_bucket(stats.get(today_key))
        is_today = parsed["n"] > 0
        if not is_today and stats:
            for k in sorted((str(k) for k, v in stats.items() if isinstance(v, dict)), reverse=True):
                cand_parsed, cand_by_kind = _parse_day_bucket(stats.get(k))
                if cand_parsed["n"] > 0:
                    active_key = k
                    parsed, by_kind = cand_parsed, cand_by_kind
                    is_today = (active_key == today_key)
                    break

        latency = {
            "day": active_key,
            "is_today": is_today,
            "n": parsed["n"],
            "avg_s": parsed["avg_s"],
            "max_s": parsed["max_s"],
            "over": parsed["over"],
            "stages_avg": parsed["stages_avg"],
            **({"by_kind": by_kind} if by_kind else {}),
        }

        snap = _load_json("prompt_snapshot.json")
        def _snap_view(section: object) -> dict:
            if not isinstance(section, dict):
                return {"total_chars": 0, "messages_count": 0, "updated_at": ""}
            return {
                "total_chars": int(section.get("total_chars") or 0),
                "messages_count": int(section.get("messages_count") or len(section.get("messages") or [])),
                "updated_at": str(section.get("updated_at") or ""),
            }

        ambient = _load_json("life_ambient.json")
        weather = ambient.get("weather") if isinstance(ambient.get("weather"), dict) else {}
        return jsonify({
            "ok": True,
            "data": {
                "latency": latency,
                "prompt": {
                    "group": _snap_view(snap.get("group")),
                    "dm": _snap_view(snap.get("dm")),
                },
                "ambient": {
                    "day": str(ambient.get("day") or ""),
                    "city": str(ambient.get("city") or "香港"),
                    "summary": str(weather.get("summary") or ""),
                    "temp_c": weather.get("temp_c"),
                },
            },
        })

    @app.route("/admin/api/bot/napcat/status", methods=["GET"])
    def api_napcat_status():
        """OneBot / NapCat 登录状态：优先协议探活，仅在存在 napcat 容器时补充日志诊断。"""
        if not session.get("ceylan_admin"):
            return jsonify({"error": "unauthorized", "need_login": True}), 401
        import subprocess as _sp
        tmod = _transport_mod()
        cfg = tmod.load_config() if tmod else {
            "ws_url": "ws://127.0.0.1:3001", "backend_mode": "auto", "backend_name": "OneBot v11"
        }
        mode = cfg.get("backend_mode", "auto")
        out = {
            "state": "unknown", "port_ok": False, "online": False,
            "has_qr": False, "qr_age": -1, "container": "",
            "backend_mode": mode, "backend_name": cfg.get("backend_name", "OneBot v11"),
        }
        if mode == "native":
            status = _read_bot_status_file()
            out["online"] = _native_online(status)
            out["state"] = "online" if out["online"] else "unknown"
            out["desktop"] = (status.get("transport") or {}).get("desktop") or {}
            return jsonify({"ok": True, "data": out})
        out["port_ok"] = bool(tmod.tcp_endpoint_open(cfg["ws_url"], timeout=1.5)) if tmod else False
        if out["port_ok"] and tmod:
            probe = tmod.probe_onebot_ws(cfg["ws_url"], cfg.get("access_token"), timeout=3.0)
            if probe.get("online"):
                out["online"] = True
                out["state"] = "online"
                out["user_id"] = probe.get("user_id") or ""
                out["nickname"] = probe.get("nickname") or ""

        if mode != "onebot":
            try:
                r = _sp.run(["docker", "inspect", "napcat", "--format", "{{.State.Status}}"],
                            capture_output=True, text=True, timeout=10)
                out["container"] = (r.stdout or "").strip()
            except Exception:
                pass
            if not out["online"] and out["container"]:
                try:
                    r = _sp.run(["docker", "logs", "--tail", "60", "napcat"],
                                capture_output=True, text=True, timeout=15)
                    txt = (r.stdout or "") + (r.stderr or "")
                    last_qr = txt.rfind("二维码已保存")
                    last_ok = max(txt.rfind("Adapter opened"), txt.rfind("适配器初始化完成"))
                    if last_qr > last_ok:
                        out["has_qr"] = True
                        out["state"] = "waiting_scan"
                    elif last_ok > 0:
                        out["online"] = True
                        out["state"] = "online"
                except Exception:
                    pass
        else:
            out["container"] = "external-onebot"
            if not out["online"]:
                out["state"] = "offline" if not out["port_ok"] else "waiting_scan"

        return jsonify({"ok": True, "data": out})

    @app.route("/admin/api/bot/napcat/qr", methods=["GET"])
    def api_napcat_qr():
        """返回最新登录二维码 PNG：优先通用 ONEBOT_QR_PATH/ONEBOT_QR_URL，否则回退 NapCat 容器。"""
        if not session.get("ceylan_admin"):
            return jsonify({"error": "unauthorized", "need_login": True}), 401
        if session.get("ceylan_role") == "observer":
            return jsonify({"error": "observer_readonly"}), 403
        from flask import Response as _Resp
        tmod = _transport_mod()
        cfg = tmod.load_config() if tmod else {}
        if cfg.get("backend_mode") == "native":
            return jsonify({"ok": False, "error": "请在本机 QQ 客户端登录"}), 404
        qr_path = str(cfg.get("qr_path") or "").strip()
        if qr_path and os.path.isfile(qr_path):
            with open(qr_path, "rb") as f:
                data = f.read()
            resp = _Resp(data, mimetype="image/png")
            resp.headers["Cache-Control"] = "no-store, max-age=0"
            return resp
        qr_url = str(cfg.get("qr_url") or "").strip()
        if qr_url:
            from urllib.parse import urlparse as _up
            parsed = _up(qr_url)
            if parsed.scheme in ("http", "https") and (parsed.hostname or "") in ("127.0.0.1", "localhost", "::1"):
                try:
                    import urllib.request as _ur
                    with _ur.urlopen(qr_url, timeout=8) as r:
                        data = r.read(2 * 1024 * 1024)
                    resp = _Resp(data, mimetype="image/png")
                    resp.headers["Cache-Control"] = "no-store, max-age=0"
                    return resp
                except Exception as exc:
                    return jsonify({"ok": False, "error": str(exc)[:120]}), 502

        import subprocess as _sp
        tmp = "/tmp/napcat_qr_%d.png" % int(__import__("time").time())
        try:
            r = _sp.run(["docker", "cp", "napcat:/app/napcat/cache/qrcode.png", tmp],
                        capture_output=True, text=True, timeout=25)
            if not os.path.isfile(tmp):
                return jsonify({"ok": False,
                                "error": "没拿到二维码（可能已登录或协议端未运行）",
                                "stderr": (r.stderr or "")[:120]}), 404
            with open(tmp, "rb") as f:
                data = f.read()
            try:
                os.unlink(tmp)
            except Exception:
                pass
            resp = _Resp(data, mimetype="image/png")
            resp.headers["Cache-Control"] = "no-store, max-age=0"
            return resp
        except Exception as e:
            return jsonify({"ok": False, "error": str(e)[:120]}), 500

    # ---------- Independent Direct-Chat & PWA Channel ----------
    @app.after_request
    def direct_chat_cache_control(response):
        if request.path in ("/chat", "/admin/chat") or request.path.startswith("/admin/api/direct-chat/"):
            response.headers["Cache-Control"] = "private, no-store"
        return response

    @app.route("/admin/chat", methods=["GET"])
    def admin_chat():
        if not session.get("ceylan_admin"):
            from flask import redirect as _redirect
            return _redirect("/admin/login?next=/admin/chat")
        from admin_skin import chat_page
        return chat_page(read_only=session.get("ceylan_role") == "observer")

    @app.route("/admin/manifest.webmanifest", methods=["GET"])
    def admin_manifest():
        from flask import Response as _Resp
        bot_name = os.getenv("BOT_DISPLAY_NAME", "").strip() or "QQ AI 助手"
        from admin_skin import asset_version
        version = asset_version()
        manifest = {
            "id": "/admin/chat",
            "name": "%s · 直连通道" % bot_name,
            "short_name": bot_name,
            "description": "独立直连私聊",
            "start_url": "/admin/chat",
            "scope": "/admin/",
            "display": "standalone",
            "background_color": "#f4f7fc",
            "theme_color": "#0055d3",
            "icons": [
                {
                    "src": "/admin/assets/chat-%s.png?v=%s" % (size, version),
                    "sizes": "%sx%s" % (size, size),
                    "type": "image/png",
                    "purpose": "any maskable" if size == 512 else "any",
                }
                for size in (192, 512)
            ],
        }
        return _Resp(
            json.dumps(manifest, ensure_ascii=False),
            mimetype="application/manifest+json",
            headers={"Cache-Control": "no-cache"},
        )

    @app.route("/admin/sw.js", methods=["GET"])
    def admin_sw():
        from flask import Response as _Resp
        from admin_skin import asset_version as _av
        ver = _av()
        shell = json.dumps(["/admin/assets/%s?v=%s" % (name, ver) for name in (
            "chat.css", "chat.js", "chat-icon.svg", "chat-192.png", "chat-512.png")])
        sw_code = """const CACHE_NAME = 'qingyi-chat-%s';
const SHELL = %s;
self.addEventListener('install', (e) => {
  e.waitUntil(caches.open(CACHE_NAME).then((c) => c.addAll(SHELL)).then(() => self.skipWaiting()));
});
self.addEventListener('activate', (e) => {
  e.waitUntil(
    caches.keys().then((keys) => Promise.all(keys.filter((k) => k.startsWith('qingyi-chat-') && k !== CACHE_NAME).map((k) => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});
self.addEventListener('fetch', (e) => {
  const url = new URL(e.request.url);
  if (e.request.method !== 'GET' || url.origin !== self.location.origin) return;
  if (SHELL.includes(url.pathname + url.search)) {
    e.respondWith(caches.open(CACHE_NAME).then((cache) => cache.match(e.request)).then((hit) => hit || fetch(e.request)));
  }
});
""" % (ver, shell)
        resp = _Resp(sw_code, mimetype="application/javascript")
        resp.headers["Service-Worker-Allowed"] = "/admin/"
        resp.headers["Cache-Control"] = "no-cache, max-age=0"
        return resp

    def _asr_ready():
        try:
            import sys as _sys
            from pathlib import Path as _P
            _bot = str(_P(__file__).resolve().parent.parent / "bot")
            if _bot not in _sys.path:
                _sys.path.insert(0, _bot)
            import asr as _asr_mod
            return bool(_asr_mod.configured())
        except Exception:
            return False

    @app.route("/admin/api/direct-chat/history", methods=["GET"])
    def api_direct_chat_history():
        if not session.get("ceylan_admin"):
            return jsonify({"error": "unauthorized", "need_login": True}), 401
        dc = _direct_chat_mod()
        if dc is None:
            return jsonify({"error": "direct_chat module unavailable"}), 500
        after_id = (request.args.get("after") or "").strip()
        try:
            limit = int(request.args.get("limit") or 80)
        except Exception:
            limit = 80
        snap = dc.snapshot(limit=limit, after_id=after_id, delta=request.args.get("delta") == "1")
        bot_st = _read_bot_status_file()
        snap["onebot_online"] = bool(bot_st.get("online"))
        snap["backend_name"] = (bot_st.get("transport") or {}).get("backend") or "OneBot v11"
        snap["asr_ready"] = _asr_ready()
        snap["ok"] = True
        return jsonify(snap)

    @app.route("/admin/api/direct-chat/audio", methods=["GET"])
    def api_direct_chat_audio():
        if not session.get("ceylan_admin"):
            return jsonify({"error": "unauthorized", "need_login": True}), 401
        mod = _media()
        if mod is None:
            return jsonify({"error": "media_upload 不可用"}), 500
        name = (request.args.get("name") or "").strip()
        abs_path = mod.resolve_audio(name)
        if not abs_path:
            return jsonify({"error": "not_found"}), 404
        ext = Path(abs_path).suffix.lower().lstrip(".")
        mime = mod.ALLOWED_AUDIO_EXT.get(ext, "application/octet-stream")
        resp = send_file(abs_path, mimetype=mime, conditional=True)
        resp.headers["Cache-Control"] = "private, max-age=3600"
        resp.headers["X-Content-Type-Options"] = "nosniff"
        return resp

    @app.route("/admin/api/direct-chat/send", methods=["POST"])
    def api_direct_chat_send():
        if not session.get("ceylan_admin"):
            return jsonify({"error": "unauthorized", "need_login": True}), 401
        if session.get("ceylan_role") == "observer":
            return jsonify({"error": "observer_readonly"}), 403
        dc = _direct_chat_mod()
        if dc is None:
            return jsonify({"error": "direct_chat module unavailable"}), 500
        text = ""
        image_marks = []
        audio_mark = ""
        audio_duration = 0.0
        if request.content_type and "multipart/form-data" in request.content_type.lower():
            text = str(request.form.get("text") or "").strip()
            mod = _media()
            files = request.files.getlist("image") or request.files.getlist("photo") or request.files.getlist("file")
            if not files:
                single = request.files.get("photo") or request.files.get("image") or request.files.get("file")
                files = [single] if single else []
            for f in files[:4]:
                if not f or not getattr(f, "filename", ""):
                    continue
                if mod is None:
                    return jsonify({"error": "media_upload 不可用"}), 500
                try:
                    _limit = 10 * 1024 * 1024
                    body = f.stream.read(_limit + 1)
                    if len(body) > _limit:
                        return jsonify({"error": "图片超过 10 MB 上限"}), 413
                    saved = mod.save_upload(body, str(f.filename or ""))
                    mark = mod.token(saved)
                    if mark:
                        image_marks.append(mark)
                except Exception as exc:
                    return jsonify({"error": "图片校验失败: " + str(exc)[:80]}), 400
            audio_file = request.files.get("audio") or request.files.get("voice")
            if audio_file and getattr(audio_file, "filename", ""):
                if mod is None:
                    return jsonify({"error": "media_upload 不可用"}), 500
                try:
                    _limit = 10 * 1024 * 1024
                    abody = audio_file.stream.read(_limit + 1)
                    if len(abody) > _limit:
                        return jsonify({"error": "语音超过 10 MB 上限"}), 413
                    saved_audio = mod.save_audio_upload(abody, str(audio_file.filename or "voice.wav"))
                    audio_mark = mod.audio_token(saved_audio)
                    try:
                        audio_duration = float(request.form.get("audio_duration") or 0.0)
                    except (TypeError, ValueError):
                        audio_duration = 0.0
                except Exception as exc:
                    return jsonify({"error": "语音校验失败: " + str(exc)[:80]}), 400
        else:
            body = request.get_json(silent=True) or {}
            text = str(body.get("text") or "").strip()
            raw_marks = body.get("images") or []
            if isinstance(raw_marks, list) and raw_marks:
                mod = _media()
                for m in raw_marks[:4]:
                    if mod and mod.resolve(str(m)):
                        image_marks.append(str(m))
        if not text and not image_marks and not audio_mark:
            return jsonify({"error": "empty"}), 400
        try:
            rec = dc.enqueue_user_message(
                text=text,
                images=image_marks,
                audio=audio_mark,
                audio_duration=audio_duration,
            )
        except OSError:
            return jsonify({"error": "暂时无法保存消息，请稍后重试。"}), 503
        if not rec:
            return jsonify({"error": "empty"}), 400
        return jsonify({"ok": True, "message": rec["message"], "request_id": rec["request_id"]})

    @app.route("/admin/api/direct-chat/clear", methods=["POST"])
    def api_direct_chat_clear():
        if not session.get("ceylan_admin"):
            return jsonify({"error": "unauthorized", "need_login": True}), 401
        if session.get("ceylan_role") == "observer":
            return jsonify({"error": "observer_readonly"}), 403
        dc = _direct_chat_mod()
        if dc is None:
            return jsonify({"error": "direct_chat module unavailable"}), 500
        ok = dc.clear_history()
        return jsonify({"ok": bool(ok)})

    @app.route("/admin/api/bot/tokens", methods=["GET"])
    def api_tokens():
        """今日 token 用量（按模型汇总）。"""
        if not session.get("ceylan_admin"):
            return jsonify({"error": "unauthorized", "need_login": True}), 401
        import sys as _sys
        _bd = str(Path(__file__).parent.parent / "bot")
        if _bd not in _sys.path:
            _sys.path.insert(0, _bd)
        try:
            import token_stats as _ts
            return jsonify({"ok": True, "today": _ts.today(),
                            "recent": _ts.recent(7),
                            "prices": _ts.price_table()})
        except Exception as e:
            return jsonify({"ok": False, "error": str(e)[:150]}), 500

    @app.route("/admin/api/bot/billing", methods=["GET", "POST"])
    def api_billing():
        """账单对账：粘贴控制台账单 → 解析 → 和本地记录比对。"""
        if not session.get("ceylan_admin"):
            return jsonify({"error": "unauthorized"}), 401
        import sys as _sys
        _bd = str(Path(__file__).parent.parent / "bot")
        if _bd not in _sys.path:
            _sys.path.insert(0, _bd)
        try:
            import billing as _bl
            import token_stats as _ts
        except Exception as e:
            return jsonify({"ok": False, "error": str(e)[:150]}), 500

        # 存盘位置：data/billing_baseline.json（最近一次粘贴的账单）
        store = Path(os.getenv("DATA_DIR", "./data")) / "billing_baseline.json"

        if request.method == "POST":
            body = request.get_json(silent=True) or {}
            action = str(body.get("action") or "parse")
            if action == "pull":
                # 直接从阿里云 BSS 拉账单，不用再手动粘贴
                try:
                    import aliyun_bss as _bss
                    if not _bss.configured():
                        return jsonify({"ok": False,
                                        "error": "阿里云 AK/SK 未配置"}), 400
                    day = str(body.get("date") or "").strip() or None
                    bill = _bss.fetch_bill(day=day)
                    if not bill.get("models"):
                        return jsonify({"ok": False,
                                        "error": "这一天还没有计费数据（账单有延迟）"}), 400
                    try:
                        store.parent.mkdir(parents=True, exist_ok=True)
                        store.write_text(json.dumps({"parsed": {
                            bill["date"]: {m: {k: list(v) for k, v in cat.items()}
                                           for m, cat in bill["models"].items()}},
                            "source": "bss"}, ensure_ascii=False), encoding="utf-8")
                    except Exception:
                        pass
                    return jsonify({"ok": True, "source": "bss",
                                    "parsed": _billing_view(_bl, {
                                        bill["date"]: bill["models"]}),
                                    "total": bill.get("total"),
                                    "items": bill.get("items")})
                except Exception as e:
                    return jsonify({"ok": False, "error": str(e)[:150]}), 500
            if action == "clear":
                try:
                    store.unlink()
                except FileNotFoundError:
                    pass
                return jsonify({"ok": True, "cleared": True})
            text = str(body.get("text") or "")
            parsed = _bl.parse(text)
            if not parsed:
                return jsonify({"ok": False,
                                "error": "没解析出内容，确认粘贴的是控制台账单原文"}), 400
            try:
                store.parent.mkdir(parents=True, exist_ok=True)
                store.write_text(json.dumps({"raw": text[:20000], "parsed": {
                    d: {m: {k: list(v) for k, v in cat.items()} for m, cat in ms.items()}
                    for d, ms in parsed.items()}}, ensure_ascii=False), encoding="utf-8")
            except Exception:
                pass
            return jsonify({"ok": True, "parsed": _billing_view(_bl, parsed)})

        # GET：有存盘就回放，顺便和当天本地记录比一次
        parsed = {}
        if store.exists():
            try:
                saved = json.loads(store.read_text(encoding="utf-8"))
                parsed = {d: {m: {k: tuple(v) for k, v in cat.items()}
                              for m, cat in ms.items()}
                          for d, ms in (saved.get("parsed") or {}).items()}
            except Exception:
                parsed = {}
        return jsonify({"ok": True, "parsed": _billing_view(_bl, parsed),
                        "today": _ts.today()})

    def _billing_view(_bl, parsed):
        """把解析结果整理成前端好渲染的形状，并附上对账结论。"""
        try:
            import token_stats as _ts2
            today_rows = {m.get("model"): m for m in
                          (_ts2.today().get("models") or [])}
        except Exception:
            today_rows = {}
        out = []
        for day in sorted(parsed.keys(), reverse=True):
            for model, cat in (parsed.get(day) or {}).items():
                local = today_rows.get(model) or {}
                # compare 的第 2 个参数是「这个模型的类目数据」，不是模型名
                row = _bl.compare(day, cat, local)
                row["model"] = model
                out.append(row)
        out.sort(key=lambda x: (x.get("date") or "", x.get("model") or ""), reverse=True)
        return out

    @app.route("/admin/api/bot/health", methods=["GET", "POST"])
    def api_health():
        """服务健康状态 + watchdog 配置。"""
        if not session.get("ceylan_admin"):
            return jsonify({"error": "unauthorized"}), 401
        import sys as _sys
        _bd = str(Path(__file__).parent.parent / "bot")
        if _bd not in _sys.path:
            _sys.path.insert(0, _bd)

        # 让 watchdog 用和服务一致的数据目录
        os.environ.setdefault("DATA_DIR",
                              str(Path(os.getenv("DATA_DIR", "./data")).resolve()))

        if request.method == "POST":
            body = request.get_json(silent=True) or {}
            if str(body.get("action") or "") == "recheck":
                try:
                    import watchdog as _wd
                    d = _wd.status()
                    d["probe"] = _probe_view()
                    return jsonify({"ok": True, "data": d})
                except Exception as e:
                    return jsonify({"error": str(e)[:120]}), 500
            return jsonify({"error": "未知操作"}), 400

        try:
            import watchdog as _wd
            d = _wd.status()
            d["probe"] = _probe_view()
            return jsonify({"ok": True, "data": d})
        except Exception as e:
            return jsonify({"error": str(e)[:150]}), 500

    def _probe_view():
        """探针结果：掉线时长、原因、shm、崩溃次数、多余账号。"""
        try:
            import login_probe as _lp
            return _lp.status()
        except Exception as e:
            return {"state": "unknown", "error": str(e)[:80]}

    @app.route("/admin/api/bot/affection", methods=["GET", "POST"])
    def api_affection():
        """她对每个人的好感度。"""
        if not session.get("ceylan_admin"):
            return jsonify({"error": "unauthorized"}), 401
        import sys as _sys
        _bd = str(Path(__file__).parent.parent / "bot")
        if _bd not in _sys.path:
            _sys.path.insert(0, _bd)
        import affection as af

        if request.method == "POST":
            body = request.get_json(silent=True) or {}
            act = str(body.get("action") or "").strip()
            try:
                if act == "reset":
                    af.reset(body.get("uid") or None)
                    return jsonify({"ok": True, "list": af.snapshot()})
                if act == "bump":
                    uid = str(body.get("uid") or "").strip()
                    delta = float(body.get("delta") or 0)
                    if not uid:
                        return jsonify({"error": "缺少 uid"}), 400
                    af.bump(uid, delta, "面板手动")
                    return jsonify({"ok": True, "list": af.snapshot()})
                if act == "set":
                    uid = str(body.get("uid") or "").strip()
                    if not uid:
                        return jsonify({"error": "缺少 uid"}), 400
                    af.set_score(uid, float(body.get("score") or 0), "面板手动设定")
                    return jsonify({"ok": True, "list": af.snapshot()})
                return jsonify({"error": "未知操作"}), 400
            except Exception as e:
                return jsonify({"error": str(e)[:120]}), 500

        return jsonify({"ok": True, "list": af.snapshot(),
                        "scale": {"min": af.MIN_SCORE, "max": af.MAX_SCORE,
                                  "daily_cap": af.DAILY_CAP}})

    @app.get("/admin/api/bot/group-memory/<group_id>")
    def api_group_memory(group_id):
        if not session.get("ceylan_admin"):
            return jsonify({"error": "unauthorized"}), 401
        blocked = {value.strip() for value in os.getenv("BLOCKED_GROUP_IDS", "").split(",")}
        if not group_id.isascii() or not group_id.isdecimal() or group_id in blocked:
            return jsonify({"error": "群组不可用"}), 404
        from ceylan_dashboard_memory import group_memory_page
        page = max(1, request.args.get("page", 1, type=int))
        query = request.args.get("q", "").strip()[:120]
        try:
            return jsonify(group_memory_page(Path(os.getenv("DATA_DIR", "./data")), group_id, page, query))
        except (OSError, ValueError, TypeError, AttributeError) as exc:
            app.logger.warning("group memory read failed: %s", type(exc).__name__)
            return jsonify({"error": "群长期记忆暂时不可读"}), 503

    @app.route("/admin/api/bot/memories", methods=["GET"])
    def api_memories():
        """列出机器人记住的所有会话（私聊/群聊），供面板查看长期记忆。"""
        if not session.get("ceylan_admin"):
            return jsonify({"error": "unauthorized"}), 401
        data_dir = Path(os.getenv("DATA_DIR", "./data"))
        store = data_dir / "memory" / "histories.json"
        sessions = []
        if store.exists():
            try:
                raw = json.loads(store.read_text(encoding="utf-8"))
                for key, rec in (raw or {}).items():
                    turns = rec.get("turns") or []
                    if not turns:
                        continue
                    last = turns[-1].get("content", "") if turns else ""
                    sessions.append({
                        "key": key,
                        "kind": rec.get("kind", "other"),
                        "user_id": rec.get("user_id"),
                        "group_id": rec.get("group_id"),
                        "turns": len(turns),
                        "updated": rec.get("updated", 0),
                        "preview": str(last)[:80],
                    })
            except Exception as e:
                return jsonify({"error": str(e)[:150], "sessions": []})
        # 带上长期记忆摘要
        summaries = {}
        mem_file = data_dir / "memory" / "private_memory.json"
        if mem_file.exists():
            try:
                summaries = json.loads(mem_file.read_text(encoding="utf-8")) or {}
            except Exception:
                summaries = {}
        group_sums = {}
        gm_file = data_dir / "group_memory_state.json"
        if gm_file.exists():
            try:
                gs = json.loads(gm_file.read_text(encoding="utf-8")) or {}
                group_sums = gs.get("group_memory_summary") or {}
            except Exception:
                group_sums = {}
        for s in sessions:
            key = s.get("key")
            s["summary"] = summaries.get(key) or (group_sums.get(s.get("group_id") or "") if s.get("kind") == "group" else "") or ""
        sessions.sort(key=lambda x: x.get("updated", 0), reverse=True)
        return jsonify({"sessions": sessions, "count": len(sessions)})

    @app.route("/admin/api/bot/memories/<path:key>", methods=["GET"])
    def api_memory_detail(key):
        """看某个会话的完整对话记录。"""
        if not session.get("ceylan_admin"):
            return jsonify({"error": "unauthorized"}), 401
        data_dir = Path(os.getenv("DATA_DIR", "./data"))
        store = data_dir / "memory" / "histories.json"
        if not store.exists():
            return jsonify({"error": "not found", "turns": []}), 404
        try:
            raw = json.loads(store.read_text(encoding="utf-8"))
        except Exception as e:
            return jsonify({"error": str(e)[:150], "turns": []}), 500
        rec = (raw or {}).get(key)
        if not rec:
            return jsonify({"error": "session not found", "turns": []}), 404
        return jsonify(rec)


    @app.route("/admin/api/bot/memories/rebuild", methods=["POST"])
    def api_memory_rebuild():
        """请求机器人重建某个会话的长期记忆（异步，bot 轮询执行）。"""
        if not session.get("ceylan_admin"):
            return jsonify({"error": "unauthorized"}), 401
        body = request.get_json(silent=True) or {}
        key = (body.get("key") or "").strip()
        kind = (body.get("kind") or "private").strip()
        if not key:
            return jsonify({"error": "缺少 key"}), 400
        data_dir = Path(os.getenv("DATA_DIR", "./data"))
        mem_dir = data_dir / "memory"
        try:
            import sys
            bot_dir = str(Path(__file__).resolve().parents[1] / "bot")
            if bot_dir not in sys.path:
                sys.path.insert(0, bot_dir)
            from safe_store import atomic_write_json, file_transaction
            req_file = mem_dir / "rebuild_requests.json"
            with file_transaction(req_file):
                reqs = json.loads(req_file.read_text(encoding="utf-8")) if req_file.exists() else {}
                req_id = secrets.token_hex(8)
                reqs[req_id] = {"key": key, "kind": kind, "ts": time.time()}
                if not atomic_write_json(req_file, reqs):
                    return jsonify({"error": "无法保存记忆整理请求"}), 503
            return jsonify({"ok": True, "id": req_id, "note": "已提交整理请求"})
        except Exception as e:
            return jsonify({"error": str(e)[:150]}), 500

    print("[Dashboard] Routes installed: dashboard, personality, persona-mode, models-config, style, effective-config, qq-faces, memories, memory-rebuild", flush=True)
