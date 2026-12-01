"""Dashboard sticker library, QQ faces, and media link endpoints."""
import hmac
import json
import os
import time
from pathlib import Path
from flask import jsonify, request, send_file, session


def api_emojis():
    """内置表情 + 她自己的斗图库。

    原先这里只返回内置表情，斗图库（真的会发出去的那批图）在面板上完全看不见。
    现在一并返回，免得「表情库」点进去只有一堆小黄脸。
    """
    if not session.get("ceylan_admin"):
        return jsonify({"error": "unauthorized"}), 401
    out = {"emojis": [], "stickers": [], "stats": {}}
    try:
        import sys
        bot_dir = Path(__file__).parent.parent / "bot"
        if str(bot_dir) not in sys.path:
            sys.path.insert(0, str(bot_dir))
        import msg_enhance
        out["emojis"] = msg_enhance.get_emoji_list()
    except Exception as e:
        out["error"] = type(e).__name__
    try:
        import sticker_store as _ss
        out["stickers"] = _ss.all_stickers(300)
        out["stats"] = _ss.stats()
    except Exception as e:
        out["sticker_error"] = type(e).__name__
    return jsonify(out)


def api_qq_faces():
    """返回用户 QQ 收藏的表情包（fetch_custom_face），供表情库面板展示。"""
    if not session.get("ceylan_admin"):
        return jsonify({"error": "unauthorized"}), 401
    return jsonify({"urls": _qq_face_cache_payload(), "note": "QQ 收藏表情（斗图用）"})


def api_sticker_meaning(sid):
    """主人校准她对某一张表情包的理解：写进去的那条就是她现在用的那条。

    为什么不让在网格里直接改：库里几百张，一格一个输入框既点不准，
    也分不清「这张图是什么意思」和「她这时候该不该发」。悬浮窗一次只看一张。
    空含义也是一次人工判断（「这张没有固定意思」），比留着一个错的总结强。
    """
    if not session.get("ceylan_admin"):
        return jsonify({"error": "unauthorized"}), 401
    token = str(session.get("bot_control_csrf") or "")
    if not token or not hmac.compare_digest(token,
                                            request.headers.get("X-CSRF-Token", "")):
        return jsonify({"error": "安全校验失败，请刷新页面"}), 403
    body = request.get_json(silent=True) or {}
    meaning = str(body.get("meaning") or "").strip()[:80]
    if len(str(body.get("meaning") or "")) > 80:
        return jsonify({"error": "这条总结请控制在 80 字内"}), 400
    try:
        import sticker_store as _ss
    except Exception as e:
        return jsonify({"error": "模块加载失败: " + str(e)[:100]}), 500
    if not _ss.sticker_path(sid):
        return jsonify({"error": "库里没有这张（可能刚被删掉，请刷新）"}), 404
    # 空串 = 主人判定「这张没有固定含义」，也要落住，不能被机器再猜一遍填回去
    ok = _ss.set_meaning(sid, meaning, source="human")
    if not ok:
        return jsonify({"error": "没写进去：这张已不在库里"}), 404
    return jsonify({"ok": True, "id": sid, "meaning": meaning,
                    "meaning_src": "human", "stats": _ss.stats()})


def api_sticker_delete(sid):
    """人工筛选：把她自动收进来但你不想要的那张剔掉。

    文件不直接抹掉，先移进 data/stickers_trash（上限 TRASH_KEEP）。
    点错一张常用的梗图，成本应该是能捞回来。
    """
    if not session.get("ceylan_admin"):
        return jsonify({"error": "unauthorized"}), 401
    token = str(session.get("bot_control_csrf") or "")
    if not token or not hmac.compare_digest(token,
                                            request.headers.get("X-CSRF-Token", "")):
        return jsonify({"error": "安全校验失败，请刷新页面"}), 403
    try:
        import sticker_store as _ss
    except Exception as e:
        return jsonify({"error": "模块加载失败: " + str(e)[:100]}), 500
    got = _ss.delete_sticker(sid)
    if not got.get("ok"):
        return jsonify({"error": got.get("reason") or "库里没有这张",
                        "stats": _ss.stats()}), 404
    return jsonify({"ok": True, "id": sid, "trashed": got.get("trashed") or "",
                    "stats": _ss.stats()})


def api_sticker_img(sid):
    """取一张斗图的图片。只认索引里的 id，且路径必须在库目录内。"""
    if not session.get("ceylan_admin"):
        return jsonify({"error": "unauthorized"}), 401

    def _botmod(name):
        import sys as _sys
        from pathlib import Path as _P
        _bot = str(_P(__file__).resolve().parent.parent / "bot")
        if _bot not in _sys.path:
            _sys.path.insert(0, _bot)
        return __import__(name)

    try:
        ss = _botmod("sticker_store")
        p = ss.sticker_path(sid)
    except Exception:
        p = ""
    if not p:
        return jsonify({"error": "not found"}), 404
    return send_file(p, conditional=True)


def api_quick_video(token):
    """给视频理解模型取一次临时媒体。

    链接是 HMAC 签名、带 TTL、不可猜；只服务 media_public 登记过的文件，
    不做目录浏览。模型端取完就过期，不能当公开视频站用。
    """
    try:
        import sys as _sys
        from pathlib import Path as _P
        _bot = str(_P(__file__).resolve().parent.parent / "bot")
        if _bot not in _sys.path:
            _sys.path.insert(0, _bot)
        import media_public
        path = media_public.resolve(token)
    except Exception:
        path = ""
    if not path or not Path(path).is_file():
        return jsonify({"error": "not found"}), 404
    return send_file(path, conditional=True, mimetype="video/mp4")


def _sticker_store():
    try:
        import sys as _sys
        from pathlib import Path as _P
        _bot = str(_P(__file__).resolve().parent.parent / "bot")
        if _bot not in _sys.path:
            _sys.path.insert(0, _bot)
        import sticker_store
        return sticker_store
    except Exception:
        return None


def api_qq_face_img():
    """收藏表情走服务端代理。

    p.qpic.cn 认 Referer，浏览器带着面板的地址直连就是坏图；
    而且面板经 https 隧道访问，图取不到就只会显示一排破图标。
    只按序号取，序号来自 bot 同步的列表，不接受任意 URL。
    """
    if not session.get("ceylan_admin"):
        return jsonify({"error": "unauthorized"}), 401
    ss = _sticker_store()
    if ss is None:
        return jsonify({"error": "模块加载失败"}), 500
    try:
        idx = int(request.args.get("i") or "")
    except (TypeError, ValueError):
        return jsonify({"error": "index 无效"}), 400
    urls = ss.qq_face_urls()
    if idx < 0 or idx >= len(urls):
        return jsonify({"error": "out_of_range"}), 404
    import asyncio
    try:
        body, info = asyncio.run(ss.fetch_qq_face(urls[idx]))
    except RuntimeError:
        body, info = None, "事件循环不可用"
    if not body:
        return jsonify({"error": info or "取不到"}), 502
    from flask import Response as _Resp
    resp = _Resp(body, mimetype=info)
    resp.headers["Cache-Control"] = "private, max-age=3600"
    return resp


def _qq_face_cache_payload():
    # 从 bot 写的缓存文件读，避免 web 侧另开 WS 连接
    p = Path(os.getenv("DATA_DIR", "./data")) / "qq_faces.json"
    if p.exists():
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            if 0 <= time.time() - float(d.get("ts", 0)) < 900:
                return d.get("urls") or []
        except Exception:
            pass
    return []


def install(app):
    app.add_url_rule('/admin/api/bot/emojis', view_func=api_emojis, methods=['GET'])
    app.add_url_rule('/admin/api/bot/qq-faces', view_func=api_qq_faces, methods=['GET'])
    app.add_url_rule('/admin/api/bot/sticker/<sid>/meaning', view_func=api_sticker_meaning, methods=['POST'])
    app.add_url_rule('/admin/api/bot/sticker/<sid>/delete', view_func=api_sticker_delete, methods=['POST'])
    app.add_url_rule('/admin/api/bot/sticker/<sid>', view_func=api_sticker_img, methods=['GET'])
    app.add_url_rule('/media/qv/<token>', view_func=api_quick_video)
    app.add_url_rule('/admin/api/bot/qq-face', view_func=api_qq_face_img)
