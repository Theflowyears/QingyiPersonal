"""Dashboard persona, model, and configuration endpoints."""
import json
import os
import secrets
import sys
import time
from pathlib import Path
from flask import jsonify, request, session


def _safe_store():
    bot_dir = str(Path(__file__).resolve().parent.parent / "bot")
    if bot_dir not in sys.path:
        sys.path.insert(0, bot_dir)
    import safe_store
    return safe_store


def api_personality():
    if not session.get("ceylan_admin"):
        return jsonify({"error": "unauthorized"}), 401

    persona_file = Path(os.getenv("DATA_DIR", "./data")) / "persona.json"

    if request.method == "GET":
        # Load current personality
        defaults = {
            "name": os.getenv("BOT_PERSONA_NAME", "小助手"),
            "persona": os.getenv("BOT_PERSONA", "你是群聊里的 AI 助手。说话自然、友善、简洁，不暴露内部实现。"),
            "trigger_words": os.getenv("BOT_TRIGGER_WORDS", "小助手,助手"),
        }
        if persona_file.exists():
            try:
                saved = json.loads(persona_file.read_text(encoding="utf-8"))
                defaults.update(saved)
            except Exception:
                pass
        return jsonify(defaults)

    # POST - save personality
    ss = _safe_store()
    data = request.get_json(silent=True) or {}
    persona_file.parent.mkdir(parents=True, exist_ok=True)
    with ss.file_transaction(str(persona_file)):
        ss.atomic_write_json(str(persona_file), data, mode=0o600)

    # persona.json 历史上没人读，光写这里等于没保存。
    # 触发词要同时写进 persona_policy.json（bot 热加载）和 config.env（重启生效），
    # 否则面板显示和实际生效永远是两回事。
    try:
        raw = data.get("trigger_words")
        words = []
        if isinstance(raw, str):
            words = [x.strip() for x in raw.replace("，", ",").split(",")]
        elif isinstance(raw, (list, tuple)):
            for x in raw:
                words.extend(str(x).replace("，", ",").split(","))
            words = [x.strip() for x in words]
        words = [w for w in words if w][:12]

        if words:
            pol = Path(os.getenv("DATA_DIR", "./data")) / "persona_policy.json"
            pol.parent.mkdir(parents=True, exist_ok=True)
            with ss.file_transaction(str(pol)):
                cur = {}
                if pol.exists():
                    try:
                        cur = json.loads(pol.read_text(encoding="utf-8"))
                    except Exception:
                        cur = {}
                cur["triggers"] = words
                if data.get("name"):
                    cur["display_name"] = str(data["name"])[:60]
                ss.atomic_write_json(str(pol), cur, mode=0o600)

            # config.env：走 config_store（原子替换 + 代次可回滚 + 归一重复键）。
            # 以前这里自己 re.sub(count=1) 只改第一处，而 launcher 逐行赋值
            # 是「后出现的赢」—— 同一个键写过两次的话，面板改完重启就被盖回去。
            try:
                import config_store as _cs
                _cs.set_values({"BOT_TRIGGER_WORDS": ",".join(words)},
                               reason="面板改触发词")
            except Exception as _ce:
                print("[面板] 写 config.env 失败 " + str(_ce)[:60], flush=True)
            print("[面板] 触发词已保存: " + ",".join(words), flush=True)

            # 本进程立刻生效
            try:
                import sys as _sys
                _bd = str(Path(__file__).parent.parent / "bot")
                if _bd not in _sys.path:
                    _sys.path.insert(0, _bd)
                import project_config as _pcx
                _pcx.refresh_from_policy()
            except Exception:
                pass
    except Exception as _e:
        print("[面板] 触发词保存失败 " + str(_e)[:80], flush=True)
        return jsonify({"ok": False, "error": "触发词保存失败: " + str(_e)[:80]}), 500

    return jsonify({"ok": True, "message": "性格设定已保存"})


def api_models_config():
    if not session.get("ceylan_admin"):
        return jsonify({"error": "unauthorized"}), 401

    models_file = Path(os.getenv("DATA_DIR", "./data")) / "models_config.json"

    if request.method == "GET":
        # Return current model configuration from env
        models = []
        try:
            import sys as _s2
            _bd = str(Path(__file__).parent.parent / "bot")
            if _bd not in _s2.path:
                _s2.path.insert(0, _bd)
            import llm_router as _lr
        except Exception as _ae:
            _lr = None
            adapt = {"error": str(_ae)[:80]}
        else:
            try:
                adapt = _lr.adapt_state()
            except Exception as _ae:
                adapt = {"error": str(_ae)[:80]}

        # 九类模型：文本 / 视觉 / 视频 / 摘要 / 生图 / 语音
        ROLE_SPECS = [
            ("text", "LLM_TEXT_", "文本对话 · 首选", "qwen3.8-flash"),
            ("vision", "LLM_VISION_", "视觉识别", "qwen3.8-flash"),
            ("video", "LLM_VIDEO_", "视频理解 · Omni", "qwen3.8-omni-flash"),
            ("summary", "LLM_SUMMARY_", "记忆摘要", "qwen3.8-flash"),
            ("deep", "LLM_DEEP_", "深度模型 · 长文", "gpt-6.1-sol"),
            ("sonnet", "LLM_SOL_", "深度模型 · SONNET", "claude-sonnet-5-5"),
            ("flare", "FLARE_", "图像生成 · 首选", "gpt-image-2.5-flare"),
            ("image", "QWENIMG_", "图像生成 · 兜底·Qwen", "qwen-image-3.0"),
            ("tts", "TTS_", "语音合成", "qwen3-tts-flash"),
        ]
        for role, prefix, label, default_model in ROLE_SPECS:
            base_url = os.getenv(f"{prefix}BASE_URL", "") or os.getenv(f"{prefix}URL", "")
            model = os.getenv(f"{prefix}MODEL", default_model)
            name = os.getenv(f"{prefix}NAME", label)
            key = os.getenv(f"{prefix}API_KEY", "")
            maxtok = int(os.getenv(f"{prefix}MAX_TOKENS", "2048"))
            timeout = int(os.getenv(f"{prefix}TIMEOUT", "120"))
            effort = os.getenv(f"{prefix}REASONING_EFFORT", "").strip()
            if role == "video":
                # 没配 LLM_VIDEO_* 时，真正生效的是「视觉通道 + omni」；
                # 面板必须显示实际那一份，不能显示空白让人以为没配。
                try:
                    vm = _lr.get_video_model() if _lr else None
                except Exception:
                    vm = None
                if vm is not None:
                    base_url = vm.base_url or base_url
                    model = vm.model or model
                    key = vm.api_key or key
                    maxtok = int(vm.max_tokens or maxtok)
                    timeout = int(vm.timeout or timeout)
                    effort = vm.reasoning_effort or effort
                else:
                    key = ""
            configured = bool(model and key and (base_url or role in {"flare", "image", "tts"}))
            models.append({
                "role": role,
                "label": label,
                "name": name,
                "base_url": base_url,
                "model": model,
                "configured": configured,
                "max_tokens": maxtok,
                "timeout": timeout,
                "reasoning_effort": effort,
            })

        # Also load saved overrides
        if models_file.exists():
            try:
                saved = json.loads(models_file.read_text(encoding="utf-8"))
                for m in models:
                    # video 的生效值已经由 llm_router 算过（含视觉通道兜底），
                    # 再用原始覆盖层糊一遍会把地址/Key 变回空白。
                    if m["role"] == "video":
                        if m["role"] in saved:
                            m["has_saved_key"] = bool(saved[m["role"]].get("api_key"))
                        continue
                    if m["role"] in saved:
                        override = saved[m["role"]]
                        m.update({k: v for k, v in override.items() if k != "api_key"})
                        m["has_saved_key"] = bool(override.get("api_key"))
                        if m["has_saved_key"]:
                            m["configured"] = bool(m["model"] and (m["base_url"] or m["role"] in {"flare", "image", "tts"}))
            except Exception:
                pass

        # 生成通道：直连模型 or 云端智能体
        providers = {"image": "builtin", "tts": "builtin", "tts_sing": "builtin"}
        agent_cfg = {}
        if models_file.exists():
            try:
                saved_all = json.loads(models_file.read_text(encoding="utf-8"))
                for k in ("image", "tts", "tts_sing"):
                    v = str(((saved_all.get("providers") or {}).get(k)) or "").strip().lower()
                    if v in ("builtin", "agent"):
                        providers[k] = v
                agent_cfg = saved_all.get("agent") or {}
            except Exception:
                pass

        agent_status = {
            "enabled": True,
            "agent_id": str(agent_cfg.get("agent_id") or os.getenv("QWEN_AGENT_ID", "")),
            "base": str(agent_cfg.get("base") or os.getenv("QWEN_AGENT_BASE", "https://maas.qianwenaiapi.com/api/v1/agentstudio")),
            "has_key": bool(agent_cfg.get("api_key") or os.getenv("QWEN_AGENT_API_KEY") or os.getenv("LLM_TEXT_API_KEY")),
        }
        agent_status["ready"] = bool(agent_status["agent_id"] and agent_status["has_key"])
        return jsonify({"models": models, "providers": providers, "agent": agent_status, "adapt": adapt})

    # POST - save model config
    data = request.get_json(silent=True) or {}

    # 生成通道切换 / Agent 配置
    ss = _safe_store()
    if str(data.get("action", "")).strip() == "providers":
        try:
            models_file.parent.mkdir(parents=True, exist_ok=True)
            with ss.file_transaction(str(models_file)):
                cur = {}
                if models_file.exists():
                    try:
                        cur = json.loads(models_file.read_text(encoding="utf-8"))
                    except Exception:
                        cur = {}
                prov = cur.get("providers") or {}
                for k in ("image", "tts", "tts_sing"):
                    v = str((data.get("providers") or {}).get(k, prov.get(k, "builtin"))).strip().lower()
                    prov[k] = v if v in ("builtin", "agent") else "builtin"
                cur["providers"] = prov

                ag = dict(cur.get("agent") or {})
                incoming = data.get("agent") or {}
                for field in ("agent_id", "base"):
                    if field in incoming:
                        ag[field] = str(incoming.get(field) or "").strip()
                if incoming.get("api_key"):
                    ag["api_key"] = str(incoming["api_key"]).strip()
                cur["agent"] = ag

                if not ss.atomic_write_json(str(models_file), cur, mode=0o600):
                    return jsonify({"error": "保存失败"}), 500
        except Exception as e:
            return jsonify({"error": "保存失败: " + str(e)[:80]}), 500
        return jsonify({"ok": True, "providers": prov})

    role = str(data.get("role", "text")).strip().lower()
    if role not in ("text", "vision", "video", "summary", "deep", "sonnet", "flare", "image", "tts"):
        return jsonify({"error": "未知模型类型: " + role}), 400

    from deploy.setup_connections import auth_value, model_base
    base = data.get("base_url", "")
    model_id = data.get("model", "qwen3.8-flash")
    if (not isinstance(base, str) or len(base) > 512 or not isinstance(model_id, str)
            or len(model_id) > 160 or any(ord(char) < 32 for char in model_id)):
        return jsonify(error="请检查接口地址和模型 ID 格式"), 400
    try:
        base = model_base(base.strip())
        key = auth_value(data.get("api_key") or "")
    except ValueError as exc:
        return jsonify(error=str(exc)), 400

    effort = str(data.get("reasoning_effort", "") or "").strip().lower()
    if effort not in ("low", "medium", "high", "none", "minimal"):
        effort = ""  # Default

    try:
        models_file.parent.mkdir(parents=True, exist_ok=True)
        with ss.file_transaction(str(models_file)):
            existing = {}
            if models_file.exists():
                try:
                    existing = json.loads(models_file.read_text(encoding="utf-8"))
                except Exception:
                    existing = {}
            old_role = existing.get(role) if isinstance(existing.get(role), dict) else {}
            entry = {
                "name": data.get("name", ""),
                "base_url": base,
                "model": model_id.strip(),
                "max_tokens": data.get("max_tokens", 2048),
                "timeout": data.get("timeout", 120),
                "reasoning_effort": effort,
            }
            if key:
                entry["api_key"] = key
            elif old_role.get("api_key"):
                if base.rstrip("/") != str(old_role.get("base_url") or "").rstrip("/"):
                    return jsonify(error="更换接口地址时请填写这个地址对应的 API 密钥。"), 400
                entry["api_key"] = old_role["api_key"]
            existing[role] = entry
            if not ss.atomic_write_json(str(models_file), existing, mode=0o600):
                return jsonify({"error": "保存失败"}), 500
    except Exception as e:
        return jsonify({"error": "保存失败: " + str(e)[:80]}), 500
    return jsonify({"ok": True, "message": f"{role} 模型配置已保存"})


def api_persona_mode():
    """人设切换：whale(内置示例人格) / generic(通用助手)。写入 data/persona_policy.json 供 bot 读取。"""
    if not session.get("ceylan_admin"):
        return jsonify({"error": "unauthorized"}), 401
    policy_path = Path(os.getenv("DATA_DIR", "./data")) / "persona_policy.json"

    if request.method == "POST":
        data = request.get_json(silent=True) or {}
        mode = str(data.get("mode", "")).strip().lower()
        if mode not in ("whale", "generic"):
            return jsonify({"error": "mode must be whale or generic"}), 400
        patch = {"mode": mode}
        if "custom_persona" in data:
            patch["custom_persona"] = str(data["custom_persona"])[:2000]
        if "display_name" in data:
            patch["display_name"] = str(data["display_name"])[:60]

        # 触发词：这是 bot 判「这句话是不是她自己说的」的依据，
        # 以前面板根本不存它，所以改完永远变回去。现在两处都写：
        #   ① persona_policy.json —— bot 会热加载（refresh_from_policy）
        #   ② config.env —— 重启后仍然生效
        if "trigger_words" in data:
            raw = data["trigger_words"]
            if isinstance(raw, str):
                words = [x.strip() for x in raw.replace("，", ",").split(",")]
            elif isinstance(raw, (list, tuple)):
                words = []
                for x in raw:
                    words.extend(str(x).replace("，", ",").split(","))
                words = [x.strip() for x in words]
            else:
                words = []
            words = [w for w in words if w][:12]
            if words:
                patch["triggers"] = words
                try:
                    import config_store as _cs
                    _cs.set_values({"BOT_TRIGGER_WORDS": ",".join(words)},
                                   reason="面板保存人设")
                except Exception as _ee:
                    print("[面板] 写 config.env 失败 " + str(_ee)[:60], flush=True)

        policy_path.parent.mkdir(parents=True, exist_ok=True)
        ss = _safe_store()
        with ss.file_transaction(str(policy_path)):
            if not ss.atomic_write_json(str(policy_path), patch, mode=0o600):
                return jsonify({"error": "保存人设策略失败"}), 500

        # 立刻让本进程生效（不用等 bot 那边轮询）
        try:
            import sys as _sys
            _bd = str(Path(__file__).parent.parent / "bot")
            if _bd not in _sys.path:
                _sys.path.insert(0, _bd)
            import project_config as _pcw
            _pcw.refresh_from_policy()
        except Exception:
            pass

        return jsonify({"ok": True, "mode": mode, "triggers": patch.get("triggers", [])})

    cur = {"mode": os.getenv("BOT_PERSONA_MODE", "whale").strip().lower() or "whale"}
    if policy_path.exists():
        try:
            cur.update(json.loads(policy_path.read_text(encoding="utf-8")))
        except Exception:
            pass

    # 触发词有三个历史来源，按优先级统一：
    #   ① persona_policy.json（面板保存的，最权威）
    #   ② persona.json（旧版面板写的，虽然没人读但别丢用户的改动）
    #   ③ whale_persona.PERSONA_META（代码里硬编码的兜底）
    # 以前只认 ③，所以面板里改完一刷新就"变回去"了。
    _trig = None
    if "triggers" in cur and cur["triggers"]:
        _trig = cur["triggers"]
    if _trig is None:
        try:
            _pj = Path(os.getenv("DATA_DIR", "./data")) / "persona.json"
            if _pj.exists():
                _saved = json.loads(_pj.read_text(encoding="utf-8"))
                if _saved.get("trigger_words"):
                    _trig = _saved["trigger_words"]
        except Exception:
            pass
    meta = []
    try:
        import sys
        bot_dir = str(Path(__file__).parent.parent / "bot")
        if bot_dir not in sys.path:
            sys.path.insert(0, bot_dir)
        import whale_persona
        m = whale_persona.PERSONA_META
        meta.append(m)
        cur.setdefault("display_name", m.get("display_name", ""))
        if _trig:
            cur["triggers"] = _trig
        else:
            cur.setdefault("triggers", m.get("trigger_words", []))
    except Exception:
        pass
    cur["meta"] = meta
    return jsonify(cur)


def api_effective_config():
    """回读机器人当前真正生效的配置，供面板确认设置是否已生效。"""
    if not session.get("ceylan_admin"):
        return jsonify({"error": "unauthorized"}), 401
    data_dir = Path(os.getenv("DATA_DIR", "./data"))
    result = {}

    pp = data_dir / "persona_policy.json"
    persona = {"mode": os.getenv("BOT_PERSONA_MODE", "whale"), "source": "env-default"}
    if pp.exists():
        try:
            loaded = json.loads(pp.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                persona.update(loaded)
                persona["source"] = "panel-saved"
                persona["has_custom"] = bool(str(loaded.get("custom_persona", "")).strip())
        except Exception as e:
            persona["error"] = str(e)[:120]
    result["persona"] = persona

    stp = data_dir / "control-v4" / "state.json"
    settings = {"available": False}
    if stp.exists():
        try:
            st = json.loads(stp.read_text(encoding="utf-8"))
            age = time.time() - float(st.get("sampled", 0))
            settings = {
                "available": True,
                "age_sec": round(age, 1),
                "fresh": 0 <= age < 90,
                "reply_tokens": (st.get("settings") or {}).get("reply_tokens"),
                "reply_chars": (st.get("settings") or {}).get("reply_chars"),
                "bubbles": (st.get("settings") or {}).get("bubbles"),
                "delay_ms": (st.get("settings") or {}).get("delay_ms"),
                "style_note": (st.get("settings") or {}).get("style_note", ""),
            }
        except Exception as e:
            settings = {"available": False, "error": str(e)[:120]}
    result["settings"] = settings

    sp = data_dir / "style_policy.json"
    style = {"enabled": True}
    if sp.exists():
        try:
            style.update(json.loads(sp.read_text(encoding="utf-8")))
            style["source"] = "panel-saved"
        except Exception:
            pass
    result["style"] = style

    # 提供控制面 CSRF，让 dashboard 能直接提交 settings（同 session）
    if not session.get("bot_control_csrf"):
        session["bot_control_csrf"] = secrets.token_urlsafe(32)
    result["control_csrf"] = session.get("bot_control_csrf")

    # 顶层也放一份在线状态，方便前端直接读（settings 里那份保留兼容）
    result["fresh"] = bool(settings.get("fresh"))
    result["age_sec"] = settings.get("age_sec")

    result["server_time"] = time.time()
    return jsonify(result)


def install(app):
    app.add_url_rule('/admin/api/bot/personality', view_func=api_personality, methods=['GET', 'POST'])
    app.add_url_rule('/admin/api/bot/models-config', view_func=api_models_config, methods=['GET', 'POST'])
    app.add_url_rule('/admin/api/bot/persona-mode', view_func=api_persona_mode, methods=['GET', 'POST'])
    app.add_url_rule('/admin/api/bot/effective-config', view_func=api_effective_config)
