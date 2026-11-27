"""Text-only processing for QQ replies and transcript excerpts."""
import re


# 沉默标记：不想说话时输出 [[沉默]]。
# 以前直接让它输出英文 SILENCE，结果模型把这词当口头禅混进正常回复。
# 现在改成隐形标记，并在发送前把残留字样清干净。
_SILENCE_WORDS = ("[[沉默]]", "[沉默]", "SILENCE", "silence")


def _is_silence(text):
    """判断这轮是不是决定不说话。"""
    up = str(text or "").upper()
    return ("[[沉默]]" in up) or ("SILENCE" in up)


def scrub_silence(text):
    """清除回复里残留的沉默标记，避免被当口头禅。"""
    t = str(text or "")
    for w in _SILENCE_WORDS:
        t = t.replace(w, "")
    t = re.sub(r"[ \t]{2,}", " ", t).strip()
    t = re.sub(r"^[，。、!！？?]+", "", t)
    return t.strip()

# 硬过滤 Unicode emoji（😭🥺🤨 这类符号脸），只保留 QQ 方括号表情 [呲牙]。
# 人设要求不用 emoji 符号脸，这里做程序级兜底，不依赖模型自觉。
_EMOJI_RE = re.compile(
    "[\U0001F300-\U0001FAFF"
    "\U00002600-\U000027BF"
    "\U0001F1E6-\U0001F1FF"
    "\U0000FE00-\U0000FE0F"
    "\U00002B00-\U00002BFF]+",
    re.UNICODE
)


# 语气词配额：呐/唔/诶嘿/啦 每条最多各 1 次，多余的直接删（程序级限频）。
_TONE_PARTICLES = ("诶嘿", "呐", "唔", "啦")
_TONE_SPLIT = re.compile(r"(诶嘿|呐|唔|啦)")


def limit_tone_particles(text):
    """限制语气词频率：同一条回复里每个语气词最多出现一次。"""
    if not text:
        return text
    seen = set()
    out = []
    for tok in _TONE_SPLIT.split(str(text)):
        if tok in _TONE_PARTICLES:
            if tok in seen:
                continue
            seen.add(tok)
        out.append(tok)
    cleaned = "".join(out)
    # 删词后可能留下开头的孤立标点，收拾干净
    cleaned = re.sub(r"^[，。！？、,.!?\s]+", "", cleaned)
    cleaned = re.sub(r"[ \t]{2,}", " ", cleaned).strip()
    return cleaned

_FACE_CODE_RE = None


def strip_emoji(text):
    """去掉 Unicode emoji 符号脸，也不许她写 [可爱] 这类方括号表情码。

    主人原话：「他说话老是有这种 emoji 表情，很出戏，以后不许用了。」
    以前 `strip_emoji` 专门保留 [方括号]，那是为了把 QQ 表情段发出去；
    但她会把这串码当文字写进句子（「我才没[可爱]呢」），读起来像在念代码。
    这里只删 QQ 表情册里存在的名字，普通的 [书名] 不动。
    """
    if not text:
        return text
    cleaned = _EMOJI_RE.sub("", str(text))
    global _FACE_CODE_RE
    if _FACE_CODE_RE is None:
        try:
            import msg_enhance
            names = sorted(msg_enhance.EMOJI_MAP, key=len, reverse=True)
            _FACE_CODE_RE = re.compile("|".join(re.escape(n) for n in names)) if names else False
        except Exception:
            _FACE_CODE_RE = False
    if _FACE_CODE_RE:
        cleaned = _FACE_CODE_RE.sub("", cleaned)
    cleaned = re.sub(r"[ \t]{2,}", " ", cleaned).strip()
    return cleaned


_TRANSCRIPT_TIME_RE = re.compile(r"^\s*(?:\[\d{1,2}:\d{2}(?::\d{2})?\]\s*)+")
_TRANSCRIPT_META_RE = re.compile(r"\[(?:seq|QQ)=\d+[^\]]*\]", re.I)


def _strip_transcript_meta(text, names=None):
    """剥掉聊天记录格式：[时间] 名字: 内容、[seq=…]、[QQ=…]。

    只剥「像记录」的前缀：名字必须在已知说话人里，避免把正常的
    「注意：……」误伤。返回 (清理后, 是否改动)。
    """
    t = str(text or "").strip()
    changed = False
    m = _TRANSCRIPT_TIME_RE.match(t)
    if m:
        t = t[m.end():].lstrip()
        changed = True
    m = re.match(r"^([^:：\n\[\]]{1,16})[:：]\s*", t)
    if m and (names is None or m.group(1).strip() in names):
        t = t[m.end():].lstrip()
        changed = True
    t2 = _TRANSCRIPT_META_RE.sub("", t).strip()
    if t2 != t:
        t = t2
        changed = True
    return t, changed


def _echo_key(text):
    import unicodedata
    return "".join(ch for ch in unicodedata.normalize("NFKC", str(text or ""))
                   if not ch.isspace() and not unicodedata.category(ch).startswith("P")).lower()


def _text_is_echo(text, recent_human):
    from difflib import SequenceMatcher
    cur = _echo_key(text)
    # 太短的「好呀」「晚安」不判复读，否则会把她自己的正常短句也拦掉
    if len(cur) < 5:
        return False
    for old in recent_human or []:
        key = _echo_key(old)
        if not key:
            continue
        if cur == key:
            return True
        if len(cur) >= 6 and len(key) >= 6 and SequenceMatcher(None, cur, key).ratio() >= 0.92:
            return True
    return False


def _transcript_echo(answer, text, recent_human, recent_bot=(), names=None):
    """这句是不是把聊天记录/别人原话当自己的回复抄出来了。"""
    cleaned, changed = _strip_transcript_meta(answer, names)
    if not cleaned:
        return True, "", "只剩记录格式"
    pool = [str(text or "")] + [str(x or "") for x in (recent_human or [])]
    if _text_is_echo(cleaned, pool):
        return True, cleaned, "复读了对方/群里的原话"
    if changed and _text_is_echo(cleaned, [str(text or "")]):
        return True, cleaned, "去掉时间戳/名字后就是原话"
    if _text_is_echo(cleaned, recent_bot):
        return True, cleaned, "重复了她自己刚说过的话"
    return False, cleaned, ""


def _drop_stale_affection(text):
    """去掉长时记忆里带好感数字的行。

    记忆里存着「主人 70 分最高」「六十五分」这类快照，写下去那天是真的，
    过几天就是错的 —— 她照着记忆报数，和面板永远对不上。
    数字只认实时值（affection.query_line），记忆里这类行整句不喂。
    """
    import re as _re_a
    out = []
    for line in str(text or "").splitlines():
        if "好感" in line and _re_a.search(r"[零〇一二两三四五六七八九十百\d]{1,4}\s*分", line):
            continue
        out.append(line)
    return "\n".join(out)
