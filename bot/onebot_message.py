"""Decode inbound OneBot message content and resolve explicit recipients."""
from typing import NamedTuple
from urllib.parse import unquote

from onebot_transport import message_segments


def extract_image_url_from_segment(data):
    """
    从 NapCat / OneBot image segment 中提取可给视觉模型使用的图片地址。
    优先使用 url；其次尝试 file/path。
    """
    if not isinstance(data, dict):
        return ""

    # 优先返回 NapCat 可解码的 file token（如 xxx.jpg / modelId），因为 QQ CDN url
    # 需要登录态且会过期，get_image 也只认这个 token。真取不到再退回 http url。
    file_token = str(data.get("file") or "").strip()
    if file_token and not file_token.startswith("http"):
        return file_token

    candidates = [
        data.get("url"),
        data.get("file"),
        data.get("path"),
    ]

    for value in candidates:
        if not value:
            continue

        value = unquote(str(value).strip())

        if value.startswith("http://") or value.startswith("https://"):
            return value

        if value.startswith("data:image/"):
            return value

    # 调试用：不打印完整 URL，避免日志泄露太多信息
    short = {}
    for k, v in data.items():
        sv = str(v)
        short[k] = sv[:80] + ("..." if len(sv) > 80 else "")

    print(f"[图片段无可用URL] keys={list(data.keys())} data={short}", flush=True)

    return ""


class _ParseResult(tuple):
    """parse_message 的返回值（4 元组），额外支持按名字取字段。

    注意：加语音后返回值从 3 项变 4 项，所有调用点都必须解包 4 个，
    否则每条消息都会抛 ValueError 把 WebSocket 打断。
    调用处优先用命名属性，别数逗号：
        r = parse_message(e)
        r.text / r.image_urls / r.voice_recs
    """

    @property
    def at_me(self):
        return self[0]

    @property
    def text(self):
        return self[1]

    @property
    def image_urls(self):
        return self[2]

    @property
    def voice_recs(self):
        return self[3] if len(self) > 3 else []


def extract_tool_attachments(event):
    out = []
    for segment in message_segments(event):
        if not isinstance(segment, dict) or segment.get('type') not in ('video', 'file'):
            continue
        data = segment.get('data') or {}
        ref = str(data.get('url') or data.get('file') or '')
        if ref.startswith(('https://', 'http://')):
            out.append({'kind': segment['type'], 'ref': ref,
                        'name': str(data.get('name') or '')})
    return out


def parse_message(event, *, segments=None):
    self_id = str(event.get("self_id", ""))
    msg = message_segments(event) if segments is None else segments
    at_me = False
    texts = []
    image_urls = []
    voice_recs = []

    for seg in msg:
        typ = seg.get("type")
        data = seg.get("data", {})

        if typ == "at" and self_id and str(data.get("qq", "")) == self_id:
            at_me = True

        if typ == "text":
            texts.append(str(data.get("text") or ""))

        if typ in ("image", "mface"):
            url = extract_image_url_from_segment(data)
            label = str(data.get("summary") or "").strip()
            sticker = (typ == "mface" or bool(data.get("emoji_id") or data.get("emoji_package_id"))
                       or str(data.get("sub_type") or "") == "1"
                       or label in ("[动画表情]", "[表情]", "[表情包]"))
            if url:
                if sticker:
                    from vision_notes import StickerRef
                    url = StickerRef(url)
                image_urls.append(url)
            texts.append("[表情]" if sticker else "[图片]")

        if typ == "face":
            texts.append("[表情]")

        if typ in ("record", "audio"):
            # 语音条：先收着，上层转成文字再决定怎么说
            _rc = dict(data or {})
            if _rc.get("file") or _rc.get("url") or _rc.get("path"):
                voice_recs.append(_rc)
            else:
                texts.append("[语音]")

        if typ == "forward":
            texts.append("[聊天记录]")

        if typ in ("json", "xml"):
            raw_card = str(data.get("data") or "")
            low_card = raw_card.lower()
            if "聊天记录" in raw_card or "multimsg" in low_card or "forward" in low_card:
                texts.append("[聊天记录]")
            else:
                texts.append("[卡片消息]")

        if typ == "video":
            texts.append("[视频]")

        if typ == "file":
            texts.append("[文件]")

    text = "".join(texts).strip()
    return _ParseResult((at_me, text, image_urls, voice_recs))



def extract_quoted_message_id(event, *, segments=None):
    """从事件里取被引用消息的 id（用户用了QQ的“回复”功能时出现）。

    兼容 reply 段与 source/quote 字段两种形态。返回 int 或 None。
    """
    msg = message_segments(event) if segments is None else segments
    if isinstance(msg, list):
        for seg in msg:
            if isinstance(seg, dict) and seg.get("type") == "reply":
                qid = (seg.get("data") or {}).get("id")
                try:
                    return int(qid)
                except (TypeError, ValueError):
                    pass
    # NapCat 有时把被引用原文放在 source / quote 字段
    for key in ("source", "quote", "reply_message_id"):
        v = event.get(key)
        if isinstance(v, dict):
            mid = v.get("message_id") or v.get("id")
            try:
                return int(mid)
            except (TypeError, ValueError):
                pass
        elif isinstance(v, int):
            return v
    return None



class GroupAddress(NamedTuple):
    quote_id: int | None
    reply_user: str
    at_targets: list[str]


def group_address(event, segments, history):
    quote_id = extract_quoted_message_id(event, segments=segments)
    reply_user = ""
    if quote_id is not None:
        for row in reversed(history):
            if str(row.get("message_id")) == str(quote_id):
                reply_user = str(event.get("self_id", "") if row.get("is_bot") else row.get("user_id") or "")
                break
    targets = [str(seg["data"].get("qq")) for seg in segments if seg.get("type") == "at"]
    return GroupAddress(quote_id, reply_user, targets)
