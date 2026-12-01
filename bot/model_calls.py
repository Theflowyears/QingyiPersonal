"""Bridge-facing text and vision provider calls with explicit configuration."""
import json

import httpx

import llm_router
import reply_policy


async def text(messages, *, max_tokens, timeout, chat_fast, long_output, deep, budget_s,
               legacy_url="", legacy_token=""):
    if legacy_url and legacy_token:
        payload = {
            "model": "openclaw/default",
            "messages": messages,
            "stream": False,
            "max_tokens": max_tokens,
        }
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.post(
                legacy_url,
                headers={
                    "Content-Type": "application/json",
                    "Authorization": f"Bearer {legacy_token}",
                },
                json=payload,
            )
        if resp.status_code >= 400:
            raise RuntimeError(f"OpenClaw HTTP {resp.status_code}: {resp.text[:500]}")
        data = resp.json()
        answer = (
            data.get("choices", [{}])[0]
            .get("message", {})
            .get("content", "")
            .strip()
        )
        return llm_router._strip_think(answer) or reply_policy.NETWORK_ERROR

    # New path: use llm_router
    try:
        # 长文一律走模型自身默认（即开启思考），短回复才关思考
        # 阀门分离：
        #   长文 / 暧昧 -> high（彻底放开思考，容许长输出）
        #   水群       -> none（关思考，秒回）
        #   其他       -> 用模型自身默认
        if long_output:
            effort = "high"
        elif chat_fast:
            effort = "none"
        else:
            effort = None
        # 长文/认真答走深度模型（LLM_DEEP_*），水群仍用快的
        return await llm_router.call_text(messages, max_tokens=max_tokens, timeout=timeout,
                                          reasoning_effort=effort,
                                          deep=bool(long_output or deep),
                                          budget_s=budget_s)
    except Exception as e:
        print(f"[LLM调用失败] {type(e).__name__}", flush=True)
        return reply_policy.NETWORK_ERROR


async def vision(messages, *, max_tokens, timeout, chat_fast, long_output, prefer_fast,
                 legacy_base_url="", legacy_key="", legacy_model="", legacy_thinking=False):
    if not (legacy_base_url and legacy_key):
        if long_output:
            effort = "high"
        elif chat_fast:
            effort = "none"
        else:
            effort = None
        # 速读（表情包 18 字那种）走文本模型，别走视觉模型：
        # 视觉这边换成了 GLM-5.3-Flash，它每轮都要先想几百个 token，
        # 100~200 的预算会被思考吃光、正文直接空（2026-11-19 实测 max_tokens=120 返回空串）。
        # 深度读图才用视觉模型，那里预算给足。
        cfg = llm_router.get_text_model() if prefer_fast else llm_router.get_vision_model()
        # GLM-5.3-Flash 这类「始终思考」的模型不接受 none：
        #   400 该模型始终思考，不支持关闭思考；请使用 low、high 或 max
        # chat_fast 传下来的 none 会让深度读图直接 400、静默回落到文本模型，
        # 看上去"能出结果"其实视觉模型一次都没跑到。这里降到 low。
        if (not prefer_fast) and effort == "none":
            effort = "low"
        try:
            # 这里不能开 use_fallback：兜底链是 DeepSeek/GLM-4，它们看不了图，
            # 失败只会多绕一圈。真正的兜底是「换成同样多模态的文本模型」。
            return await llm_router.call_llm(messages, cfg, max_tokens=max_tokens,
                                             timeout=timeout, reasoning_effort=effort,
                                             use_fallback=False)
        except Exception as _exc:
            _fallback = llm_router.get_text_model()
            if cfg is _fallback:
                raise
            print("[视觉] %s 失败，回落到文本模型：%s"
                  % (cfg.name, type(_exc).__name__), flush=True)
            return await llm_router.call_llm(messages, _fallback, max_tokens=max_tokens,
                                             timeout=timeout, reasoning_effort=effort,
                                             use_fallback=False)

    # Qwen/SiliconFlow compat: merge all system messages into one first system message.
    system_parts = []
    non_system_messages = []
    for msg in messages:
        if msg.get("role") == "system":
            content = msg.get("content", "")
            if isinstance(content, str):
                content = content.strip()
            else:
                content = json.dumps(content, ensure_ascii=False)
            if content:
                system_parts.append(content)
        else:
            non_system_messages.append(msg)
    if system_parts:
        messages = [{"role": "system", "content": "\n\n".join(system_parts)}] + non_system_messages
    else:
        messages = non_system_messages

    url = legacy_base_url.rstrip("/") + "/chat/completions"

    payload = {
        "model": legacy_model,
        "messages": messages,
        "stream": False,
        "max_tokens": max_tokens,
        "enable_thinking": legacy_thinking,
    }

    # 关键修复：
    # 不再使用 httpx 的 json=payload，而是手动 ensure_ascii=True。
    # 这样中文、emoji、特殊昵称都会变成 \uXXXX，避免某些 OpenAI-compatible 网关按 ASCII 编码时报错。
    body = json.dumps(
        payload,
        ensure_ascii=True,
        separators=(",", ":")
    ).encode("utf-8")

    api_key = legacy_key.strip()
    base_url = legacy_base_url.strip()
    model = legacy_model.strip()

    # Header 必须是 ASCII。这里不打印 key，只做严格检查。
    for name, value in {
        "MIMO_VISION_BASE_URL": base_url,
        "MIMO_VISION_API_KEY": api_key,
        "MIMO_VISION_MODEL": model,
    }.items():
        try:
            value.encode("ascii")
        except UnicodeEncodeError as e:
            raise RuntimeError(f"{name} 含非 ASCII 字符，请检查 systemd 环境变量") from e

    print(
        f"[直连MiMo视觉] url={url} model={model} body_len={len(body)} ascii_safe=1",
        flush=True
    )

    headers = {
        "Content-Type": "application/json; charset=utf-8",
        "Authorization": f"Bearer {api_key}",
    }

    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.post(
                url,
                headers=headers,
                content=body,
            )
    except UnicodeEncodeError as e:
        raise RuntimeError(
            "MiMo Vision 本地编码失败：请求里仍有某个字段被当作 ASCII 编码。"
            f" detail={e}"
        ) from e

    if resp.status_code >= 400:
        raise RuntimeError(f"MiMo Vision HTTP {resp.status_code}: {resp.text[:800]}")

    data = resp.json()

    answer = (
        data.get("choices", [{}])[0]
        .get("message", {})
        .get("content", "")
        .strip()
    )

    return llm_router._strip_think(answer) or reply_policy.NETWORK_ERROR
