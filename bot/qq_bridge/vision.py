"""Image intake, visual notes and media context for generation."""

import asyncio
import base64
import ceylan_runtime
import hashlib
import httpx
import json
import os
import random
import re
import time
from reply_subject import image_reference_intent
from . import delivery as qq_delivery
from . import history as qq_history
from . import settings as qq_settings
from . import transport as qq_transport


# 图片描述缓存：模型看过图后记一句“这图是啥”，下次提到时能接得上
IMAGE_DESC_CACHE = {}
IMAGE_DESC_TTL = float(os.getenv("IMAGE_DESC_TTL", "3600"))
IMAGE_DESC_FILE = os.path.join(os.getenv("DATA_DIR", "./data"), "image_desc_cache.json")


def _load_image_desc_cache():
    try:
        if os.path.isfile(IMAGE_DESC_FILE):
            with open(IMAGE_DESC_FILE, encoding="utf-8") as f:
                data = json.load(f)
            now = time.time()
            for k, v in (data or {}).items():
                if isinstance(v, dict) and now - float(v.get("ts", 0)) < IMAGE_DESC_TTL:
                    IMAGE_DESC_CACHE[k] = v
    except Exception:
        pass


def _save_image_desc_cache():
    try:
        d = os.path.dirname(IMAGE_DESC_FILE)
        if d:
            os.makedirs(d, exist_ok=True)
        tmp = IMAGE_DESC_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(IMAGE_DESC_CACHE, f, ensure_ascii=False)
        os.replace(tmp, IMAGE_DESC_FILE)
    except Exception:
        pass


def remember_image_desc(token, desc):
    """记住某张图是啥，供后续对话引用。"""
    token = str(token or "").strip()
    desc = str(desc or "").strip()
    if not token or not desc:
        return
    IMAGE_DESC_CACHE[token] = {"desc": desc[:80], "ts": time.time()}
    if len(IMAGE_DESC_CACHE) > 200:
        for k in sorted(IMAGE_DESC_CACHE, key=lambda x: IMAGE_DESC_CACHE[x].get("ts", 0))[:50]:
            IMAGE_DESC_CACHE.pop(k, None)
    _save_image_desc_cache()


def recall_image_desc(token):
    v = IMAGE_DESC_CACHE.get(str(token or "").strip())
    if not v:
        return ""
    if time.time() - float(v.get("ts", 0)) > IMAGE_DESC_TTL:
        return ""
    return v.get("desc", "")


# ===== 看图反应：别老用同一句开头 =====
_IMG_BAN_PHRASES = (
    "图里的", "这图里的", "这张图里的", "图中的", "这图中的",
    "图片里的", "这图片里的", "图里那个", "这图里那个",
    "看得我", "让我想起", "这图", "这张图",
)

_NOTE_WAIT_SECONDS = float(os.getenv("VISION_NOTE_WAIT_SECONDS", "1.5"))

# 同一个表情第二次出现时，得提醒她上次已经用过的说法。
# 生产实测同一个吃瓜表情每次都是「小葱吃西瓜还带角，看着就热」——
# 只靠全局回复去重挡不住（中间隔了别的消息），这里按「会话+这张图」记。
_IMAGE_REPLY_LAST = {}
_IMAGE_REPLY_LAST_MAX = 96


def _record_image_reply(session, image_urls, answer):
    import vision_notes as _vnI
    text = str(answer or "").strip()
    if not text:
        return
    for ref in list(image_urls or []):
        note = _vnI.note_for(ref, session=str(session or "")) or {}
        key = (str(session or ""), str(note.get("sha") or "") or _vnI.key_of(ref))
        _IMAGE_REPLY_LAST.pop(key, None)
        _IMAGE_REPLY_LAST[key] = text[:120]
    while len(_IMAGE_REPLY_LAST) > _IMAGE_REPLY_LAST_MAX:
        _IMAGE_REPLY_LAST.pop(next(iter(_IMAGE_REPLY_LAST)), None)


async def _note_ready(ref, scene, session, wait=_NOTE_WAIT_SECONDS):
    """这张图的笔记好了没？没好但正在看，就最多等 `wait` 秒。

    入库那一次的看图是后台任务，回复usually 比它先跑到 —— 不等的话第一张表情
    永远只能带原图去回，她就又去解说画面（主人指出的正是这一种）。
    等有界：等不到就交回原图，不能让她为了「想看懂」把人晾着。
    """
    import vision_notes as vn
    try:
        note = vn.note_for(ref, scene=scene, session=session)
        if note:
            return note
        task = _VISION_INFLIGHT.get((str(session), vn.key_of(ref)))
        if task is None or wait <= 0:
            return None
        done, _pending = await asyncio.wait({task}, timeout=max(0.05, float(wait)))
        if not done:
            return None
        return vn.note_for(ref, scene=scene, session=session)
    except Exception:
        return None


async def _image_reply_material(text, image_urls, scene="private", session="",
                                wait=_NOTE_WAIT_SECONDS):
    """优先复用表情含义。实拍、未知图片和明确问到细节的图片保留原图。"""
    urls = list(dict.fromkeys(u for u in (image_urls or []) if isinstance(u, str) and u))
    if not urls:
        return [], ""
    if image_reference_intent(text):
        return urls, ""

    import vision_notes as vn
    import sticker_store as stickers
    deadline = time.monotonic() + max(0.0, float(wait))

    def calibrated(hit):
        meaning = str(hit.get("meaning") or "").strip()
        source = hit.get("src")
        if meaning and (source in ("human", "chat") or
                        (source == "vision" and vn.meaning_like(meaning))):
            return vn.calibrated_card(meaning)
        return ""

    async def resolve(ref, wait_for_note):
        note = None
        declared = isinstance(ref, vn.StickerRef)
        try:
            card = calibrated(stickers.meaning_for_src(ref))
            if not card:
                note = (await _note_ready(ref, scene, session, max(0, deadline - time.monotonic()))
                        if wait_for_note else vn.note_for(ref, scene=scene, session=session))
                if note:
                    sid = str(note.get("calibrated_id") or "")
                    match = stickers.meaning_for_id(sid) if sid else stickers.meaning_for_sha(note.get("sha"))
                    card = calibrated(match)
                elif wait_for_note:
                    note = await _look_now(ref, session, scene, deadline - time.monotonic())
                card = card or (vn.meme_card(note, declared=declared) if note else "")
        except Exception as exc:
            print("[看图回复] 材料不可用 " + type(exc).__name__, flush=True)
            return ref, "", declared
        if not card:
            return ref, "", declared or vn._is_symbol_image(note)
        key = (str(session or ""), str((note or {}).get("sha") or "") or vn.key_of(ref))
        previous = _IMAGE_REPLY_LAST.get(key)
        if previous:
            card += "\n（上次回过：「" + str(previous)[:60] + "」。别重复，换个说法接住意思。）"
        return ref, card, True

    inspected = urls[:max(6, qq_settings.MAX_CONTEXT_IMAGES)]
    resolved = await asyncio.gather(*(resolve(ref, n < qq_settings.MAX_CONTEXT_IMAGES) for n, ref in enumerate(inspected)))
    pixels = [ref for ref, card, _ in resolved if not card] + urls[len(inspected):]
    cards = list(dict.fromkeys(card for _, card, _ in resolved if card))
    # Varying references can still convey the same sentiment. Select distinct evidence,
    # keeping the most recent clear emotion within the prompt budget.
    recent = "\n".join(cards[-3:])
    return pixels, recent + vn.sticker_summary(text, sum(symbol for _, _, symbol in resolved), recent)


async def _look_now(ref, session, scene, budget):
    """当场把这张图看一次，看完就读笔记；看不成就算了（交回原图）。

    复用 `_note_images_async` 是有意的：那条链路带单飞与每小时额度，
    自己另起一次视觉调用就等于绕过限额。
    """
    if budget < 0.05:
        return None
    try:
        await asyncio.wait_for(_note_images_async([ref], session=str(session or ""),
                                                  sensitive=(scene != "group")),
                               timeout=max(0.1, float(budget)))
    except asyncio.TimeoutError:
        print("[看图回复] 当场看图超时 %0.1fs，这轮带原图回" % float(budget), flush=True)
        return None
    except Exception as e:
        print("[看图回复] 当场看图失败 " + type(e).__name__, flush=True)
        return None
    try:
        import vision_notes as vn
        return vn.note_for(ref, scene=scene, session=session)
    except Exception:
        return None


def _img_reaction_hint(text=""):
    return (
        "\n\n【图片与当前对话】\n"
        "看图是为了搞懂「对方发这张图想说什么、想要什么回应」，回应该说的意思和情绪，"
        "不是交一份画面作业。不要描述画面、不要列图里有什么、不要说「这图里的」，"
        "也不要每张图都拿自己的长相作比较、固定用「这眼神……」这种开头。\n"
        "表情可能只是在回应上一句，不是请你点评图片；同一张图重发不是新话题。"
        "当前只有图片时，先根据这批图片确实表现的信息作答，只在对方提到或画面有依据时延续旧话题。"
        "分开判断是哭、委屈、撒娇还是笑哭；不确定就问，图片情绪不等于对方经历。"
        "照片和截图里确实有对方要给你看的内容，那种按问题回答；"
        "认不准角色或文字就说明哪处不确定。"
        "看不到图里有什么时，就照对方给的含义说，别装作看见了细节。"
    )


_IMG_LEAD = None


def _scrub_img_opening(answer):
    """兜底：又用「这图里的X……」开头时，把那个壳剥掉，保留真正的反应。

    只删「这图里的 / 图中的」这类短语，后面的主语留着——
    宁可是「小家伙瘫得比我还彻底。」也不能切成「伙一脸嫌弃。」。
    """
    t = str(answer or "").strip()
    if not t:
        return t
    pat = re.compile(
        r"^(?:主人|姐|呐|唔|诶|哎|喂)?[，,]?\s*"
        r"(?:这?张?图(?:里|中)的?|图片里的?|这?图里那个|这?图中那个)\s*"
    )
    m = pat.match(t)
    if not m:
        return t
    rest = t[m.end():].strip(" ，,")
    if len(rest) < 4:
        return t
    return rest


# ── 表情包含义纠正：别人教她的，就记下来 ──────────────
_MEANING_FIX = re.compile(
    r"(这|那|这个|那个|这张|那张)(表情|表情包|图|梗)?[^，。！？]{0,4}?"
    r"(意思|含义)(是|就是|其实是|指的是)"
    r"|不是[^，。！？]{0,6}意思|不是.{0,3}那回事|你(理解|想|看)错|搞反了|弄反了"
    r"|这(是|代表)(在|表示|说明)|其实是想说|想表达的"
)

async def _learn_sticker_meaning(ws, text, image_urls, group_id, user_id):
    """别人纠正或解释某张表情包的意思时，把这句记成它的含义。

    如果这张图不在库里，顺手收进来——以后她就知道这张图是什么意思了。
    """
    try:
        import sticker_store
    except Exception:
        return False
    t = str(text or "").strip()
    if not t or not _MEANING_FIX.search(t):
        return False
    if not image_urls:
        return False

    # 从话里抠出「意思是……」后面的部分
    m = re.search(r"(?:意思|含义)(?:是|就是|其实是)[:：]?\s*(.+)$", t)
    meaning = m.group(1).strip() if m else ""
    if not meaning and ("理解错" in t or "搞反" in t):
        meaning = re.sub(r"^.*?(不是|其实)", "", t).strip()[:60]
    meaning = re.sub(r"[。！？!?]+$", "", meaning)[:60]
    if not meaning or len(meaning) < 2:
        return False

    # 找到这张图对应的本地文件（优先库里已有的，其次现收）
    url = str(image_urls[0] or "").strip()
    rec = None
    try:
        import napcat_channel
        _du = await napcat_channel.fetch_image_as_dataurl(url) if napcat_channel.channel.connected else ""
        if _du:
            rec = await sticker_store.save_sticker_from_dataurl(
                _du, tags=["群友", "学的"], note="含义是别人教的", force=True)
    except Exception as e:
        print("[表情] 收录失败 " + type(e).__name__, flush=True)

    if not rec:
        return False
    # 群友教的记成 chat：低于主人在面板校准的那条。
    # 以前这里也写 "human"，于是任何人甩一句「这表情是XX」就能把主人的校准盖掉。
    ok = sticker_store.set_meaning(rec.get("id"), meaning, source="chat")
    if ok:
        print("[表情] 学到含义: " + meaning[:40], flush=True)
        try:
            import persona_growth
            persona_growth.record_fact("表情包「" + meaning[:24] + "」是这个意思")
        except Exception:
            pass
        try:
            _noted = ""
            try:
                import canned_lines
                _noted = canned_lines.pick("image_noted", str(user_id))
            except Exception:
                pass
            _noted = _noted or "哦哦，原来这张是这个意思，我记下了。"
            if group_id:
                await qq_delivery.send_group_msg(ws, group_id, user_id, _noted, mention=False)
            else:
                await qq_delivery.send_private_msg(ws, user_id, _noted)
        except Exception:
            pass
    return ok


# 敷衍式看图话术：她说"懒得看"很违和，兜底替换
_IMG_EXPLAIN = re.compile(
    r"这张(表情包|图|图片|梗图?)?.{0,3}?(表达|表示|代表|说明|想表达|意思是)"
    r"|这个(表情包|图|梗).{0,3}?(表达|表示|代表|说明|意思是)"
    r"|看来(你|您).{0,3}?(想|在)(说|表达)"
)

_IMG_EXPLAIN_POOL = ("啧", "行了行了", "我知道了", "嗯", "这样啊")


def _scrub_img_explain(answer):
    """把「这张图在表达X」这类解读句删掉，保留她真正的反应。"""
    t = str(answer or "").strip()
    if not t or not _IMG_EXPLAIN.search(t):
        return t
    parts = [x for x in re.split(r"[。！？\n]+", t) if x.strip()]
    kept = [x for x in parts if not _IMG_EXPLAIN.search(x)]
    if kept:
        return "。".join(kept) + "。"
    return random.choice(_IMG_EXPLAIN_POOL)


_IMG_LAZY = re.compile(
    r"没看懂|看不懂|看不清|看不太清|图太小|分辨不清|懒得看|懒得去看|不想看"
    r"|眼睛不好|我瞎了|糊成一团|这图太难"
    r"|只扫一眼|扫一眼|不审不夸|不夸不审|审也要排队|图收到|不审|排队审"
)


def _scrub_img_lazy(answer):
    """把敷衍话替成正常反应，保留后面真正说的话。"""
    t = str(answer or "").strip()
    if not t or not _IMG_LAZY.search(t):
        return t
    if len(t) <= 12:
        return random.choice(("啥呀这是", "唔，让我看看", "噗", "有意思"))
    parts = [x for x in re.split(r"[。！？\n]+", t) if x.strip()]
    kept = [x for x in parts if not _IMG_LAZY.search(x)]
    if kept:
        return "。".join(kept) + "。"
    return random.choice(("啥呀这是", "唔，让我看看"))


_VISION_INFLIGHT = {}
_VISION_LIMIT = asyncio.Semaphore(2)


def _note_at_ingest(image_urls, session, sensitive=False):
    """消息一进来就安排看图，不等她回复完。

    这个动作原本只有群里做了，私聊漏了 —— 于是主人在私聊发的**第一张**表情永远没有
    笔记，回复那一轮只能带原图去问模型，她张口就是解说画面。会话键必须和
    `ask_openclaw` 那边一致（group-<id> / private-user-<qq>），否则笔记写了也查不到。
    """
    if not image_urls:
        return
    coro = _note_images_async(list(image_urls[:qq_settings.MAX_IMAGES_PER_MESSAGE]),
                              session=str(session or ""), sensitive=sensitive)
    try:
        qq_transport._spawn(coro)
    except Exception as _nie:
        coro.close()
        print("[看图笔记] 入库补看调度失败 %s（session=%s）"
              % (type(_nie).__name__, str(session)[:28]), flush=True)


async def _note_images_async(urls, session="", sensitive=False):
    import vision_notes as vn
    scene = "private" if sensitive else "group"
    async def ensure(url):
        if not isinstance(url, str) or not url:
            return
        try:
            import sticker_store
            if sticker_store.meaning_for_src(url).get("src") in ("human", "chat"):
                return
        except Exception as exc:
            print("[看图笔记] 表情库查询失败 " + type(exc).__name__, flush=True)
        key = (str(session), vn.key_of(url))
        if vn.note_for(url, session=session, scene=scene):
            return
        task = _VISION_INFLIGHT.get(key)
        if task:
            await asyncio.shield(task)
            return
        if len(_VISION_INFLIGHT) >= 8:
            print("[看图笔记] 等待队列已满，本轮跳过", flush=True)
            return
        if not _vision_budget_ok()():
            print("[看图笔记] 本小时看图额度用完", flush=True)
            return
        async def analyze(ref=url):
            async with _VISION_LIMIT:
                await _describe_image("", "", image_ref=ref, sensitive=sensitive, session=session)
                if str(session or "").startswith("group:"):
                    _gid = str(session)[6:]
                    _n = vn.note_for(ref, session=session, scene="group")
                    _cap = vn.short_caption(_n) if _n else ""
                    if _cap and _gid in qq_history.group_message_cache:
                        for _grow in reversed(list(qq_history.group_message_cache[_gid])):
                            if ref in (_grow.get("image_urls") or []):
                                _grow["image_summary"] = _cap
                                break
        task = asyncio.create_task(analyze())
        _VISION_INFLIGHT[key] = task
        def finished(done, ident=key):
            if _VISION_INFLIGHT.get(ident) is done:
                _VISION_INFLIGHT.pop(ident, None)
            if not done.cancelled() and done.exception():
                print("[看图笔记] 后台识图失败 " + type(done.exception()).__name__, flush=True)
        task.add_done_callback(finished)
        try:
            await asyncio.shield(task)
        finally:
            if task.done():
                _VISION_INFLIGHT.pop(key, None)
    await asyncio.gather(*(ensure(url) for url in list(urls or [])[:qq_settings.MAX_IMAGES_PER_MESSAGE]))


_VISION_HOUR = {"hour": -1, "n": 0}


def _vision_budget_ok(limit=None):
    """每小时最多看几张新图。返一个"还能不能看"的判定函数。

    入库即看图以后，节奏从「她回一条看一张」变成「来一张看一张」——
    图多的群会变成持续烧钱。给个额度，用完本轮就不看了（下一小时恢复）。
    """
    limit = int(limit if limit is not None
                else os.getenv("VISION_NOTE_MAX_PER_HOUR", "30"))

    def take():
        hour = int(time.time() // 3600)
        if _VISION_HOUR["hour"] != hour:
            _VISION_HOUR["hour"] = hour
            _VISION_HOUR["n"] = 0
        if _VISION_HOUR["n"] >= limit:
            return False
        _VISION_HOUR["n"] += 1
        return True

    return take


_LOCAL_IMAGE_MAX = int(os.getenv("LOCAL_IMAGE_MAX_BYTES", str(8 * 1024 * 1024)))


def media_root_ok(path):
    """只允许读 uploads 目录里的文件，别把「看图」变成任意文件读取。

    返回规范化后的绝对路径；不在白名单目录内就返回 ""。
    """
    try:
        import media_upload as _mup
        root = os.path.realpath(_mup.storage_root())
        real = os.path.realpath(str(path or ""))
        if not real.startswith(root + os.sep):
            return ""
        if not os.path.isfile(real):
            return ""
        return real
    except Exception:
        return ""


async def image_url_to_openai_ref(url):
    """返回 OpenAI-compatible image_url.url。

    优先级：
    1. QQ CDN 链接（外部抓不到）→ 走 NapCat get_image 拿 base64。
    2. IMAGE_SEND_MODE=data_url → 机器人自己下载转 base64。
    3. 否则直接返回原 URL。
    """
    url = (url or "").strip()

    if not url:
        return ""

    if url.startswith("data:image/"):
        return url

    # 本地文件：面板/悄悄话发进来的图走这里（uploads 下）。
    # 不加这一支的话，绝对路径会被当成 NapCat file token 去 get_image，
    # 必然取不到，于是她永远「看不见」主人从后台发的照片。
    if url.startswith("/") or url.startswith("./"):
        try:
            import media_upload as _mup
            root = media_root_ok(url)
            if not root:
                print("[视觉取图] 本地路径不在允许的目录内，拒绝读取 %s" % url[:60], flush=True)
                return ""
            size = os.path.getsize(root)
            if size > _LOCAL_IMAGE_MAX:
                print("[视觉取图] 本地图太大 %d 字节，跳过" % size, flush=True)
                return ""
            with open(root, "rb") as f:
                body = f.read()
            import mimetypes as _mt
            kind = _mt.guess_type(root)[0] or "image/jpeg"
            if not kind.startswith("image/"):
                return ""
            b64 = base64.b64encode(body).decode("ascii")
            print("[视觉取图] 读本地图 len=%d (%s)" % (len(body), kind), flush=True)
            return "data:%s;base64,%s" % (kind, b64)
        except Exception as _le:
            print("[视觉取图] 本地图读取失败 " + type(_le).__name__, flush=True)
            return ""

    # QQ 图片标识（CDN 链接 或 xxx.jpg 这类 file token）都必须让 NapCat 取，
    # 因为：CDN 链接需登录态且会过期；file token 才是 get_image 认得的形式。
    try:
        import napcat_channel
        is_qq = napcat_channel.is_qq_cdn_url(url) or (not url.startswith("http"))
        if is_qq and not napcat_channel.channel.connected:
            print("[视觉取图] NapCat 未连接，图片不可读", flush=True)
            return ""
        if is_qq and napcat_channel.channel.connected:
            data_url = await napcat_channel.fetch_image_as_dataurl(url)
            if data_url:
                print(f"[视觉取图] NapCat get_image 成功 len={len(data_url)}", flush=True)
                return data_url
            # 取不到图就返回空串，让上层只发文字，而不是把非法 url 丢给模型（会 400）
            print(f"[视觉取图] NapCat get_image 失败，本轮按纯文字处理 ref={url[:60]}", flush=True)
            return ""
    except Exception as e:
        print(f"[视觉取图异常] {e}", flush=True)

    if qq_settings.IMAGE_SEND_MODE != "data_url":
        return url

    try:
        async with httpx.AsyncClient(timeout=20, follow_redirects=True) as client:
            resp = await client.get(url)

        if resp.status_code >= 400:
            print(f"[图片下载失败] status={resp.status_code} url={url[:120]}", flush=True)
            return url

        content = resp.content

        if len(content) > qq_settings.MAX_IMAGE_DOWNLOAD_BYTES:
            print(f"[图片过大] size={len(content)} url={url[:120]}", flush=True)
            return url

        content_type = resp.headers.get("content-type", "").split(";")[0].strip().lower()

        if not content_type.startswith("image/"):
            content_type = "image/jpeg"

        b64 = base64.b64encode(content).decode("ascii")
        return f"data:{content_type};base64,{b64}"

    except Exception as e:
        print(f"[图片转data_url失败] {e} url={url[:120]}", flush=True)
        return url


async def build_user_content(text, image_urls=None):
    image_urls = list(image_urls or [])
    valid_urls = []

    for url in image_urls[:qq_settings.MAX_IMAGES_PER_MESSAGE]:
        ref = await image_url_to_openai_ref(url)
        if ref:
            valid_urls.append(ref)

    if not valid_urls:
        return text + ("\n【视觉状态】这轮图片没有取到，不能声称看见角色、表情或文字；只回应已知文字。" if image_urls else "")

    first = valid_urls[0]
    if first.startswith("data:image/"):
        first_info = f"data_url len={len(first)} prefix={first[:40]}"
    else:
        first_info = f"url={first[:160]}"

    print(
        f"[视觉请求] mode={qq_settings.IMAGE_SEND_MODE} format={qq_settings.VISION_IMAGE_URL_FORMAT} "
        f"images={len(valid_urls)} first={first_info}",
        flush=True
    )

    content = [
        {
            "type": "text",
            "text": text or "请结合图片内容回复。"
        }
    ]

    for ref in valid_urls:
        if qq_settings.VISION_IMAGE_URL_FORMAT == "simple":
            content.append({
                "type": "image_url",
                "image_url": ref
            })
        else:
            content.append({
                "type": "image_url",
                "image_url": {
                    "url": ref
                }
            })

    return content


def recent_image_for(user_key="", group_id=None, within_s=None, speaker_id=None):
    """这一轮没有图，但上一句话刚发过图 —— 把那张图带上。

    用户实际遇到的是：发一张截图，紧接着发一句「你看」。
    那句「你看」本身没有图，于她只看到「你看」两个字，
    回了一句「图是收到了」—— 图明明就在上一条。
    所以纯文字轮要看它是不是在指刚才那张图：同一个会话、时间够近，
    就把图继承过来一起看；隔太久的旧图绝不带（否则会对着陈年旧图说事）。
    """
    now = time.time()
    limit = float(within_s if within_s is not None else
                  qq_settings.RECENT_IMAGE_MAX_AGE_SECONDS)
    try:
        if group_id:
            for m in reversed(list(qq_history.group_message_cache.get(str(group_id)) or [])):
                if m.get("is_bot"):
                    continue
                if speaker_id and str(m.get("user_id")) != str(speaker_id):
                    continue
                urls = [u for u in (m.get("image_urls") or []) if isinstance(u, str) and u]
                if not urls:
                    continue
                ts = float(m.get("ts") or m.get("ts_epoch") or 0)
                if ts and (now - ts) > limit:
                    return ""
                return urls[0]
            return ""
        if user_key:
            # 私聊缓存是按**纯 QQ 号**存的（remember_private_images 收的就是裸 id），
            # 而这里拿到的是会话键 "private-user-<id>"。不剥前缀就永远查不到，
            # 继承在私聊里静默失效 —— 群聊能用一个测试都发现不了。
            uid = str(user_key)
            if uid.startswith("private-user-"):
                uid = uid[len("private-user-"):]
            urls = get_recent_private_image_urls(uid, 1)
            return urls[0] if urls else ""
    except Exception:
        pass
    return ""


def remember_private_images(user_id, image_urls):
    user_id = str(user_id)
    image_urls = list(image_urls or [])

    if not user_id or not image_urls:
        return

    ts = time.strftime("%H:%M:%S", time.localtime())

    for url in image_urls:
        url = (url or "").strip()
        if not url:
            continue

        qq_history.private_image_cache[user_id].append({
            "time": ts,
            "ts_epoch": time.time(),   # 用于判断图片新旧，避免隔很久还拿旧图说事
            "url": url,
        })

    print(
        f"[私聊图片缓存] user={user_id} images={len(image_urls)}",
        flush=True
    )


def get_recent_private_image_urls(user_id, max_images=1):
    user_id = str(user_id)
    items = list(qq_history.private_image_cache.get(user_id, []))

    image_urls = []

    now = time.time()
    for item in reversed(items):
        url = (item.get("url") or "").strip()
        # 超过时效的图不再使用，避免隔很久还回一句"这图怎样怎样"
        _ts = item.get("ts_epoch")
        if _ts is not None:
            try:
                if now - float(_ts) > qq_settings.RECENT_IMAGE_MAX_AGE_SECONDS:
                    continue
            except Exception:
                pass
        if url and url not in image_urls:
            image_urls.append(url)

        if len(image_urls) >= max_images:
            break

    return list(reversed(image_urls))


@ceylan_runtime.guard(None)
def remember_group_images(group_id, user_id, image_urls):
    group_id = str(group_id)
    user_id = str(user_id)
    image_urls = list(image_urls or [])

    if not group_id or not user_id or not image_urls:
        return

    # 偷表情包：群友发的图看着像梗图就收一张自用。
    # 以前这段只认 `http` 开头的地址，而 NapCat 给的是 file token（如 xxx.jpg），
    # 于是永远偷不到 —— 云端日志里「偷图」0 次、库里 0 张，就是这么来的。
    # 现在统一走 image_url_to_openai_ref：token → get_image → data URL，
    # 再交给 save_sticker_from_dataurl 落盘。
    try:
        import sticker_store as _ss
        if getattr(_ss, "STEAL_ENABLED", False) and _ss.steal_ok():
            async def _steal_all(urls=list(image_urls), uid=user_id):
                for _u in urls:
                    try:
                        du = await image_url_to_openai_ref(_u)
                    except Exception:
                        continue
                    if not du or not du.startswith("data:image/"):
                        continue
                    rec = await _ss.save_sticker_from_dataurl(
                        du, tags=["群友"], note="群里收的")
                    if rec:
                        _ss.note_stolen()
                        print("[偷图] 收下一张表情（%d KB）" % (rec.get("bytes", 0) // 1024),
                              flush=True)
            qq_transport._spawn(_steal_all())
    except Exception as _se:
        print("[偷图] 接入失败 " + type(_se).__name__, flush=True)

    # 画风样本采集：指定的人（默认阿乙）发的图自动存一份，供提取画风
    try:
        import character_ref as _cref
        if _cref.CAPTURE_QQ and str(user_id) == _cref.CAPTURE_QQ:
            _have = False
            try:
                if os.path.isdir(_cref.STYLE_DIR):
                    _have = any(f.startswith("style_") for f in os.listdir(_cref.STYLE_DIR))
            except Exception:
                _have = False
            if not _have and not _cref._style_ready():
                qq_transport._spawn(_cref.capture_style_sample(image_urls[0], user_id))
                print("[画风] 收到风格样本，已存下待提取", flush=True)
    except Exception as _se:
        print("[画风] 采集失败 " + type(_se).__name__, flush=True)

    ts = time.strftime("%H:%M:%S", time.localtime())
    now = time.time()
    n = 0

    for url in image_urls:
        url = (url or "").strip()
        if not url:
            continue

        qq_history.group_image_cache[group_id].append({
            "time": ts,
            "ts_epoch": now,
            "user_id": user_id,
            "url": url,
        })
        n += 1

    print(
        f"[群图片缓存] group={group_id} user={user_id} images={n}",
        flush=True
    )



def get_recent_group_image_urls(group_id, user_id=None, limit_msgs=30, max_images=2, max_age_seconds=None):
    """
    获取某个群最近图片 URL。
    优先级：
    1. 同一用户最近图片；
    2. 本群最近图片；
    3. group_message_cache 兜底。
    """
    group_id = str(group_id)
    user_id = str(user_id) if user_id is not None else None
    max_age_seconds = qq_settings.RECENT_IMAGE_MAX_AGE_SECONDS if max_age_seconds is None else float(max_age_seconds)

    now = time.time()
    image_urls = []

    def fresh(item):
        ts_epoch = item.get("ts_epoch")
        if ts_epoch is None:
            return True
        try:
            return now - float(ts_epoch) <= max_age_seconds
        except Exception:
            return True

    # 第一优先级：专门的群图片缓存
    items = [item for item in list(qq_history.group_image_cache.get(group_id, [])) if fresh(item)]

    # 1.1 优先同一用户最近发的图
    if user_id:
        for item in reversed(items):
            if str(item.get("user_id", "")) != user_id:
                continue

            url = (item.get("url") or "").strip()
            if url and url not in image_urls:
                image_urls.append(url)

            if len(image_urls) >= max_images:
                return image_urls

    # 1.2 再取本群最近图片
    for item in reversed(items):
        url = (item.get("url") or "").strip()
        if url and url not in image_urls:
            image_urls.append(url)

        if len(image_urls) >= max_images:
            return image_urls

    # 第二优先级：从普通群消息缓存兜底找 image_urls
    # 这里同样要卡时间：只看近期消息，否则会翻出很久以前的图
    msgs = list(qq_history.group_message_cache.get(group_id, []))[-limit_msgs:]
    _now2 = time.time()
    _fresh_msgs = []
    for m in msgs:
        _mts = float(m.get("ts") or 0)
        if (not _mts) or (_now2 - _mts <= max_age_seconds):
            _fresh_msgs.append(m)
    msgs = _fresh_msgs

    if user_id:
        for m in reversed(msgs):
            if str(m.get("user_id", "")) != user_id:
                continue

            for url in reversed(list(m.get("image_urls") or [])):
                url = (url if isinstance(url, str) else "").strip()
                if url and url not in image_urls:
                    image_urls.append(url)

                if len(image_urls) >= max_images:
                    return image_urls

    for m in reversed(msgs):
        for url in reversed(list(m.get("image_urls") or [])):
            url = (url if isinstance(url, str) else "").strip()
            if url and url not in image_urls:
                image_urls.append(url)

            if len(image_urls) >= max_images:
                return image_urls

    return image_urls


async def _describe_image(reply, user_text, image_ref="", sensitive=False, *, session=""):
    """看一眼这张图，记下**结构化**的看图笔记（物体/图上文字/场景/动作/情绪/梗）。

    以前这里只要「不超过18个字说明是什么表情包/什么情绪」，max_tokens=40 ——
    那是给梗图分类，不是识图，所以她事后除了「一张表情包」什么都记得。
    现在一次调用出六个字段，成本仍是毫秒级（后台跑，不挡回复）。
    取不到结构时退回旧的短描述，至少不比从前差。
    """
    from . import autonomy as qq_autonomy
    from . import generation as qq_generation

    import re as _re
    # 1) 优先：结构化看图
    if image_ref:
        try:
            ref = await image_url_to_openai_ref(image_ref)
            if ref:
                import vision_notes as _vn
                body = (base64.b64decode(ref.split(",", 1)[1])
                        if ref.startswith("data:image/") else b"")
                sha = hashlib.sha1(body).hexdigest() if body else ""
                # 主人校准过的那张：命中库里的内容指纹就照他说的理解，不再当场猜一次。
                # 这一步以前根本不存在 —— `meaning` 只有面板在写、没人在读，
                # 于是「校准她的认知」改的只是一个没人看的字段。
                if body:
                    try:
                        import sticker_store as _sk
                        cal = _sk.meaning_for_bytes(body)
                        m = str(cal.get("meaning") or "").strip()
                        # 主人校准的、群友教过的，都比她当场再猜一次可信
                        if cal.get("src") in ("human", "chat") and m:
                            _vn.save_note(image_ref, {"kind": "表情包", "intent": m,
                                                      "mood": "", "text_in_image": "",
                                                      "objects": [],
                                                      "calibrated_id": str(cal.get("id") or "")},
                                          source="calibrated", sensitive=bool(sensitive),
                                          session=session, content_sha=sha)
                            print("[表情校准] 命中库里 %s（%s），按已定的意思理解：%s"
                                  % (str(cal.get("id"))[:8],
                                     "主人校准" if cal.get("src") == "human" else "有人教过",
                                     m[:30]), flush=True)
                            return m[:40]
                    except Exception as _ce:
                        print("[表情校准] 查库失败 " + type(_ce).__name__, flush=True)
                # 同一张图（字节相同）换了个地址：直接把旧笔记抄过去，不再看一遍
                if sha:
                    old = _vn.note_by_sha(sha, session=session, scene="private" if sensitive else "group")
                    if old:
                        k = _vn.save_note(image_ref, old, source="qq-reuse",
                                          sensitive=bool(sensitive), session=session,
                                          content_sha=sha)
                        print("[看图笔记] 同一张图已看过，复用笔记 %s" % (k or "")[:8], flush=True)
                        return _vn.short_meaning(old, 40) or "看过了"
                sticker_hint = (" 本条 QQ 消息标记为贴纸，优先判断它的表情用途。"
                                if isinstance(image_ref, _vn.StickerRef) else "")
                vmsg = [{"role": "user", "content": [
                    {"type": "text", "text": _vn.VISION_PROMPT + sticker_hint},
                    {"type": "image_url", "image_url": {"url": ref}},
                ]}]
                # 深度读图（结构化笔记）：视觉模型换成 GLM-5.3-Flash 后会先思考
                # 几百个 token，700 的预算会把正文挤掉，抬到 1200。
                raw = await qq_generation.call_mimo_vision(vmsg, max_tokens=1200, timeout=60,
                                             chat_fast=True, internal=True)
                txt = str(raw or "").strip()
                note = _vn.parse_note(txt)
                if note:
                    k = _vn.save_note(image_ref, note, source="qq",
                                      sensitive=bool(sensitive), session=session,
                                      content_sha=sha)
                    print("[看图笔记] 记下 %s（物体%d 字%s 意思：%s）"
                          % (k[:8], len(note.get("objects") or []),
                             "有" if str(note.get("text_in_image") or "").strip() else "无",
                             _vn.short_meaning(note, 24) or "没读出来"),
                          flush=True)
                    # 梗图仍然补一句短描述进旧缓存：那条路给群里的「之前聊过这张」用
                    _short = _vn.short_caption(note) or "；".join([x for x in
                                        [str(note.get("scene") or "").strip(),
                                         str(note.get("mood") or "").strip()] if x])[:40]
                    if _short:
                        remember_image_desc(image_ref, _short)
                    return _short or "看过了"
                # 解析不出来要说清返回了什么 —— 沉默的失败等于没在看
                print("[看图笔记] 结构解析失败，退回短描述；模型原话：%s"
                      % txt.replace(chr(10), " ")[:120], flush=True)
        except Exception as _ve:
            print("[看图笔记] 异常 " + type(_ve).__name__ + ": " + str(_ve)[:80], flush=True)
    if image_ref:
        try:
            import self_model as _sm_vision
            _sm_vision.record_tool_result(
                "vision", qq_autonomy.vision_note_key(image_ref), False, session=session,
                visibility="private" if sensitive else "group",
                reason="structured_vision_unavailable")
        except Exception as exc:
            print("[认知] 视觉失败记账失败 " + type(exc).__name__, flush=True)
    # 2) 退回：旧的一句话
    if image_ref:
        try:
            ref = await image_url_to_openai_ref(image_ref)
            if ref:
                import vision_notes as _vn
                msgs = [{"role": "user", "content": [
                    {"type": "text", "text":
                        "用不超过18个字说这张表情包在表达什么情绪、想让对方怎么回应；"
                        "说含义，不要报画面里有什么。只输出描述本身，不要引号、不要解释。"},
                    {"type": "image_url", "image_url": {"url": ref}},
                ]}]
                # 18 字的速读用 prefer_fast：走文本模型（同为多模态），
                # 不走 GLM —— 它 100 token 预算会全部花在思考上、正文返回空。
                d = await qq_generation.call_mimo_vision(msgs, max_tokens=200, timeout=30,
                                           chat_fast=True, internal=True, prefer_fast=True)
                d = (d or "").strip()
                d = _re.sub(r"\[[^\]]{1,8}\]", "", d).strip()
                d = d.strip("“”\"'。.，, \n")
                note = _vn.parse_note(d)
                if note and d and len(d) <= 40:
                    _vn.save_note(image_ref, note, source="qq-short", sensitive=bool(sensitive), session=session)
                    return d[:40]
        except Exception:
            pass
    # 2) 兜底：从回复里提炼
    r = (reply or "").strip()
    if not r:
        return ""
    cleaned = _re.sub(r"\[[^\]]{1,8}\]", " ", r)
    parts = [x.strip() for x in _re.split(r"[。！？!?\n]+", cleaned) if x.strip()]
    if not parts:
        return ""
    best = ""
    for p in parts:
        if len(p) < 4:
            continue
        if any(k in p for k in ("表情", "图", "这", "梗", "像", "脸", "眼神")):
            best = p
            break
    if not best:
        best = parts[0]
    return best[:50].strip()


# 认真答/长文一整段要一分多钟，光靠砍超时救不了，只能先应一声再补整段。
