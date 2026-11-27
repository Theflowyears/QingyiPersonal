"""Dashboard tool configuration, speech recognition, and usage endpoints."""
import json
import os
from pathlib import Path
from flask import jsonify, request, session


def _toolkit():
    import sys
    bot_dir = str(Path(__file__).parent.parent / "bot")
    if bot_dir not in sys.path:
        sys.path.insert(0, bot_dir)
    import toolkit
    return toolkit


def api_tools():
    """工具清单 + 调用记录，给她做的活留个账。"""
    if not session.get("ceylan_admin"):
        return jsonify({"error": "unauthorized"}), 401
    try:
        tk = _toolkit()
    except Exception as e:
        return jsonify({"error": "无法加载 toolkit: " + str(e)}), 500

    agent_ok = False
    try:
        import qwen_agent as _qa
        agent_ok = _qa.configured()
    except Exception:
        pass

    # 分流策略说明：面板上要看得懂什么样的问题走哪条路
    routing = {
        "cloud_when": ["明确点名塔罗/周易/运势", "主人开口", "私聊", "被 @ 点名"],
        "local_when": ["群里其他人泛问「帮我算算」"],
        "ack_enabled": True,
        "ack_samples": [
            "唔……我摇一摇，等一下",
            "行，让我算算",
            "别催，正抽着呢",
            "让我起个卦……稍等",
        ],
        "ack_note": "云端要 40~60 秒，所以先抛一句把人接住，算完再正经回。",
    }

    return jsonify({
        "tools": tk.all_tools(),
        "stats": tk.stats(),
        "calls": tk.recent_calls(40),
        "agent_ready": agent_ok,
        "routing": routing,
    })


def api_tool_test():
    """手动试一个工具，面板上能直接看效果。"""
    if not session.get("ceylan_admin"):
        return jsonify({"error": "unauthorized"}), 401
    data = request.get_json(silent=True) or {}
    key = str(data.get("tool") or "").strip()
    q = str(data.get("query") or "").strip() or "帮我看一下"
    try:
        tk = _toolkit()
    except Exception as e:
        return jsonify({"error": str(e)}), 500
    if key not in tk.TOOLS:
        return jsonify({"error": "没有这个工具: " + key}), 400

    import asyncio
    loop = asyncio.new_event_loop()
    try:
        res = loop.run_until_complete(tk.run_agent_tool(
            key, q, session='verify:panel', evidence_origin='verification'))
    except Exception as e:
        return jsonify({"ok": False, "error": type(e).__name__ + ": " + str(e)[:120]}), 500
    finally:
        loop.close()
    return jsonify(res)


def _asr_module():
    import sys
    bot_dir = str(Path(__file__).parent.parent / "bot")
    if bot_dir not in sys.path:
        sys.path.insert(0, bot_dir)
    import asr
    return asr


def api_asr_model():
    """改 ASR 的模型 ID / 端点 / 密钥。"""
    if not session.get("ceylan_admin"):
        return jsonify({"error": "unauthorized"}), 401
    data = request.get_json(silent=True) or {}
    cfg_path = Path(os.getenv("DATA_DIR", "./data")) / "models_config.json"
    try:
        cfg = json.loads(cfg_path.read_text(encoding="utf-8")) if cfg_path.is_file() else {}
    except Exception:
        cfg = {}
    asr = dict(cfg.get("asr") or {})
    if "model" in data:
        asr["model"] = str(data["model"]).strip()[:80]
    if "base_url" in data:
        asr["base_url"] = str(data["base_url"]).strip()[:200]
    if data.get("api_key"):
        asr["api_key"] = str(data["api_key"]).strip()[:200]
    cfg["asr"] = asr
    try:
        cfg_path.parent.mkdir(parents=True, exist_ok=True)
        cfg_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=1), encoding="utf-8")
    except Exception as e:
        return jsonify({"error": "写入失败: " + str(e)}), 500
    return jsonify({"ok": True, "asr": {k: ("***" if k == "api_key" and v else v)
                                         for k, v in asr.items()}})


def api_asr():
    """语音识别模型状态 + 语音回应策略。"""
    if not session.get("ceylan_admin"):
        return jsonify({"error": "unauthorized"}), 401

    policy_path = Path(os.getenv("DATA_DIR", "./data")) / "voice_policy.json"

    def _load_policy():
        try:
            if policy_path.is_file():
                return json.loads(policy_path.read_text(encoding="utf-8")) or {}
        except Exception:
            pass
        return {}

    if request.method == "POST":
        data = request.get_json(silent=True) or {}
        cur = _load_policy()
        if "voice_reply_chance" in data:
            try:
                v = int(data["voice_reply_chance"])
            except (TypeError, ValueError):
                return jsonify({"error": "voice_reply_chance 必须是整数"}), 400
            cur["voice_reply_chance"] = max(0, min(100, v))
        if "ignore_meaningless" in data:
            cur["ignore_meaningless"] = bool(data["ignore_meaningless"])
        if "asr_enabled" in data:
            cur["asr_enabled"] = bool(data["asr_enabled"])
        try:
            policy_path.parent.mkdir(parents=True, exist_ok=True)
            policy_path.write_text(json.dumps(cur, ensure_ascii=False, indent=1),
                                   encoding="utf-8")
        except Exception as e:
            return jsonify({"error": "写入失败: " + str(e)}), 500
        return jsonify({"ok": True, "policy": cur})

    st = {"enabled": False, "model": "fun-asr-flash-8k-realtime",
          "url": "", "has_key": False, "ready": False}
    try:
        st = _asr_module().status()
    except Exception as e:
        st["error"] = "无法加载 asr: " + str(e)

    cur = _load_policy()
    st["policy"] = {
        "voice_reply_chance": int(cur.get("voice_reply_chance", 50)),
        "ignore_meaningless": bool(cur.get("ignore_meaningless", True)),
        "asr_enabled": bool(cur.get("asr_enabled", True)),
    }
    st["rules"] = [
        "任何语音条都先转成文字",
        "识别出无意义文本（嗯啊、噪声、空白）就完全不回应",
        "有内容时按概率：文字回复 / 语音回复",
    ]
    return jsonify(st)


def api_cost():
    """Token 与缓存统计：看得见省了多少。"""
    if not session.get("ceylan_admin"):
        return jsonify({"error": "unauthorized"}), 401
    try:
        import sys
        bot_dir = str(Path(__file__).parent.parent / "bot")
        if bot_dir not in sys.path:
            sys.path.insert(0, bot_dir)
        import llm_router
    except Exception as e:
        return jsonify({"error": "无法加载 llm_router: " + str(e)}), 500

    if request.method == "POST" and (request.get_json(silent=True) or {}).get("reset"):
        llm_router.reset_usage()
        return jsonify({"ok": True})

    st = llm_router.usage_stats()
    # 附上当前关键配置，面板上一目了然
    import image_gen
    st["image"] = {
        "model": image_gen.IMAGE_GEN_MODEL,
        "size": image_gen.IMAGE_GEN_SIZE,
        "extend": image_gen.IMAGE_GEN_EXTEND,
    }
    return jsonify(st)


def api_draws():
    """画图流程：挂起任务 + 最近记录，看得见她查了什么。"""
    if not session.get("ceylan_admin"):
        return jsonify({"error": "unauthorized"}), 401
    try:
        import sys
        bot_dir = str(Path(__file__).parent.parent / "bot")
        if bot_dir not in sys.path:
            sys.path.insert(0, bot_dir)
        import draw_flow
    except Exception as e:
        return jsonify({"error": "无法加载 draw_flow: " + str(e)}), 500

    return jsonify({
        "pending": draw_flow.pending_list(),
        "stats": draw_flow.draw_stats(),
        "recent": draw_flow.recent_draws(20),
        "flow": [
            "认出要画什么（人物/场景）",
            "强制检索：明日方舟走 PRTS，其余走网络搜图",
            "对参考图做详细外观提取，多图综合成可还原的描述",
            "先把查到的东西简短回给用户（可以据此喊停）",
            "生图；期间用户说「错了/别画了」就立刻终止并认错",
        ],
    })


def api_human():
    """人味调节：话痨程度等。写 data/human_policy.json，bot 即时热读。"""
    if not session.get("ceylan_admin"):
        return jsonify({"error": "unauthorized"}), 401

    path = Path(os.getenv("DATA_DIR", "./data")) / "human_policy.json"

    def _load():
        try:
            if path.is_file():
                return json.loads(path.read_text(encoding="utf-8")) or {}
        except Exception:
            pass
        return {}

    if request.method == "POST":
        data = request.get_json(silent=True) or {}
        cur = _load()
        if "talk_level" in data:
            try:
                v = int(data["talk_level"])
            except (TypeError, ValueError):
                return jsonify({"error": "talk_level 必须是整数"}), 400
            cur["talk_level"] = max(1, min(5, v))
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(cur, ensure_ascii=False, indent=1), encoding="utf-8")
        except Exception as e:
            return jsonify({"error": "写入失败: " + str(e)}), 500
        return jsonify({"ok": True, "policy": cur})

    cur = _load()
    return jsonify({
        "talk_level": int(cur.get("talk_level") or 3),
        "levels": [
            {"v": 1, "name": "冷淡", "desc": "60% 只说几个字 / 24% 整句 / 6% 长篇 / 10% 不回"},
            {"v": 2, "name": "话少", "desc": "52% 短句 / 29% 整句 / 9% 长篇 / 10% 不回"},
            {"v": 3, "name": "正常", "desc": "45% 短句 / 33% 整句 / 12% 长篇 / 10% 不回（推荐）"},
            {"v": 4, "name": "健谈", "desc": "35% 短句 / 40% 整句 / 17% 长篇 / 8% 不回"},
            {"v": 5, "name": "话痨", "desc": "25% 短句 / 45% 整句 / 24% 长篇 / 6% 不回"},
        ],
    })


def install(app):
    app.add_url_rule('/admin/api/bot/tools', view_func=api_tools, methods=['GET'])
    app.add_url_rule('/admin/api/bot/tools/test', view_func=api_tool_test, methods=['POST'])
    app.add_url_rule('/admin/api/bot/asr/model', view_func=api_asr_model, methods=['POST'])
    app.add_url_rule('/admin/api/bot/asr', view_func=api_asr, methods=['GET', 'POST'])
    app.add_url_rule('/admin/api/bot/cost', view_func=api_cost, methods=['GET', 'POST'])
    app.add_url_rule('/admin/api/bot/draws', view_func=api_draws, methods=['GET'])
    app.add_url_rule('/admin/api/bot/human', view_func=api_human, methods=['GET', 'POST'])
