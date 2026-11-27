"""Dashboard text style settings and prompt diagnostics."""
import importlib
import json
import os
from pathlib import Path
from flask import jsonify, request, session


def _style_policy_path():
    return Path(os.getenv("DATA_DIR", "./data")) / "style_policy.json"


def _load_prompt_snapshot():
    """读 bot 落的真实提示词快照。读不到就返回空 dict，不猜。"""
    p = Path(os.getenv("DATA_DIR", "./data")) / "prompt_snapshot.json"
    if not p.exists():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return {}
    return data if isinstance(data, dict) else {}


def _render_prompt_snapshot(snap):
    """拼成可读的一整份提示词（按真实顺序：system 在前，user 在后）。

    中间会有一条「……（中间省略 N 条）……」，那是真的省略 —— 别当成她看到过的东西。
    """
    parts = []
    msgs = snap.get("messages") or []
    total = snap.get("count")
    if total and int(total) > len(msgs):
        parts.append("（这一轮共 %d 条消息，下面只展开开头与结尾；"
                     "省略的部分她确实看到过，但这里没存）" % int(total))
    for i, m in enumerate(msgs):
        body = str((m or {}).get("text") or "")
        parts.append("── [%d] %s（%s 字）" % (
            i + 1, str((m or {}).get("role") or "?"),
            (m or {}).get("chars", len(body))))
        parts.append(body)
    return "\n".join(parts)


def _load_style_policy():
    p = _style_policy_path()
    if p.exists():
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {}


def _save_style_policy(patch):
    p = _style_policy_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    cur = _load_style_policy()
    cur.update({k: v for k, v in patch.items() if v is not None})
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(cur, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(p)
    return cur


def _import_style_engine():
    import sys
    bot_dir = str(Path(__file__).parent.parent / "bot")
    if bot_dir not in sys.path:
        sys.path.insert(0, bot_dir)
    import style_engine
    importlib.reload(style_engine)
    return style_engine


def api_style():
    if not session.get("ceylan_admin"):
        return jsonify({"error": "unauthorized"}), 401

    policy = _load_style_policy()

    if request.method == "POST":
        data = request.get_json(silent=True) or {}
        patch = {}
        if "enabled" in data:
            patch["enabled"] = bool(data["enabled"])
        if "default_book" in data:
            patch["default_book"] = str(data["default_book"]).strip().upper()
        if "long_threshold" in data:
            try:
                v = int(data["long_threshold"])
            except (TypeError, ValueError):
                return jsonify({"error": "long_threshold 必须是整数"}), 400
            patch["long_threshold"] = max(0, min(1000, v))
        if "samples_per_call" in data:
            try:
                v = int(data["samples_per_call"])
            except (TypeError, ValueError):
                return jsonify({"error": "samples_per_call 必须是整数"}), 400
            patch["samples_per_call"] = max(0, min(6, v))
        if "flirt_enabled" in data:
            patch["flirt_enabled"] = bool(data["flirt_enabled"])
        if "flirt_max_lines" in data:
            try:
                v = int(data["flirt_max_lines"])
            except (TypeError, ValueError):
                return jsonify({"error": "flirt_max_lines 必须是整数"}), 400
            patch["flirt_max_lines"] = max(1, min(12, v))
        if "flirt_gap" in data:
            try:
                v = float(data["flirt_gap"])
            except (TypeError, ValueError):
                return jsonify({"error": "flirt_gap 必须是数字"}), 400
            patch["flirt_gap"] = round(max(0.1, min(5.0, v)), 2)
        _save_style_policy(patch)
        return jsonify({"ok": True, "policy": patch, "message": "已保存"})

    try:
        se = _import_style_engine()
    except Exception as e:
        return jsonify({"error": "无法导入 style_engine: " + str(e)}), 500

    st = se.style_status()
    st.update({
        "enabled": policy.get("enabled", st["enabled"]),
        "default_book": policy.get("default_book", st["default_book"]),
        "long_threshold": policy.get("long_threshold", st["long_threshold"]),
        "samples_per_call": policy.get("samples_per_call", st["samples_per_call"]),
    })
    # 书名要跟着 default_book 走，否则切了书还显示旧名字
    _bk = st["default_book"]
    try:
        st["default_book_name"] = se.BOOK_NAMES.get(_bk, _bk)
    except Exception:
        st["default_book_name"] = _bk
    st["books"] = [
        {"key": k, "name": v, "attrs": list(se.BOOK_PROFILES[k].keys())}
        for k, v in se.BOOK_NAMES.items()
    ]
    # 暧昧模块参数：面板可调，存 style_policy.json，bot 侧热读取
    st["flirt_enabled"] = policy.get("flirt_enabled", True)
    st["flirt_max_lines"] = policy.get("flirt_max_lines", 12)
    st["flirt_gap"] = policy.get("flirt_gap", 0.9)
    return jsonify(st)


def api_style_reload():
    if not session.get("ceylan_admin"):
        return jsonify({"error": "unauthorized"}), 401
    try:
        se = _import_style_engine()
        se._pool.load(force=True)
        return jsonify({"ok": True, "sample_total": se._pool.total})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


def api_style_preview():
    """先看真实提示词，再退回文风块。

    「提示词预览」以前的回答是现场重新拼一段文风块 —— 那是我们以为她会
    看到的，不是她真的看到的。bot 侧现在每轮落一份最终 messages 的快照
    （`data/prompt_snapshot.json`，0600），这里优先把它端出来。
    没有快照（重启后她还没说过话）就明说没有，再给文风块当兜底。
    """
    if not session.get("ceylan_admin"):
        return jsonify({"error": "unauthorized"}), 401
    data = request.get_json(silent=True) or {}
    mode = "long" if data.get("mode") == "long" else "chat"
    kind = "dm" if str(data.get("scope") or "") == "dm" else "group"
    snap = _load_prompt_snapshot().get(kind)
    if isinstance(snap, dict) and snap.get("messages"):
        return jsonify({"ok": True, "source": "real", "kind": kind,
                        "ts": snap.get("ts"), "mode": snap.get("mode"),
                        "total_chars": snap.get("total_chars"),
                        "prompt": _render_prompt_snapshot(snap),
                        "block": snap.get("messages")})
    policy = _load_style_policy()
    try:
        se = _import_style_engine()
        if not policy.get("enabled", True):
            return jsonify({"block": "", "length": 0, "mode": mode,
                            "source": "style_block",
                            "note": "文风块已关闭，且还没有真实提示词快照"})
        block = se.build_style_block(
            book=policy.get("default_book"),
            mode=mode,
            include_samples=int(policy.get("samples_per_call", se.SAMPLES_PER_CALL)) > 0,
        )
        return jsonify({"block": block, "length": len(block), "mode": mode,
                        "source": "style_block",
                        "note": "这是文风块，不是她真的看到的提示词；"
                                "她在该场景说过一次话之后就会有真实快照"})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


def install(app):
    app.add_url_rule('/admin/api/bot/style', view_func=api_style, methods=['GET', 'POST'])
    app.add_url_rule('/admin/api/bot/style/reload', view_func=api_style_reload, methods=['POST'])
    app.add_url_rule('/admin/api/bot/style/preview', view_func=api_style_preview, methods=['POST'])
