"""发送前硬闸：绝不让控制标记 / 注入的提示片段 / 聊天记录元信息被当成她的话发出去。

真实事故（2026-11-09）：她在群里连着发出
    [[查: 2026年11月9日 重庆 运势]]
——控制标记本该只触发动作，结果被当消息发了。以及注入用的提示片段被回显。
放在独立模块，便于单独回归（tests/test_outgoing_sanitize.py），发送函数统一调用。
"""
import re

# [[查: …]] / [[沉默]] / [[斗图]] / [[不查]] / [[不补]] / [[不说]] / [[无感]] …
_CONTROL_MARK = re.compile(r"\[\[[^\]]{0,60}?\]\]")
# 单括号或全角括号变体（真实事故：模型写出 `[斗图:00113b5b]` 绕过双括号正则）
_SINGLE_CONTROL_MARK = re.compile(
    r"[\[【]{1,2}\s*(?:"
    r"斗图(?:\s*[:：]\s*[0-9a-zA-Z_-]{0,24})?"
    r"|查\s*[:：][^\]】]{1,80}"
    r"|沉默|不查|不补|不说|无感"
    r")\s*[\]】]{1,2}"
)

# 注入给模型的提示片段（本轮指令），她回显出来时一律剔掉，绝不外发。
# 只匹配带这些「明显是指令」的线索的方括号块，避免误伤正常的【…】。
_PROMPT_HINT = re.compile(
    r"【[^】]{0,60}(?:先别编|先别装懂|查到会再补|查完给你再答|现查才有准信|"
    r"系统查完|本轮先别|别报菜名|先接住|先自然接一句)[^】]{0,60}】"
)

_INTERNAL_LINE = re.compile(
    r"^[ \t>\x60*#-]*(?:【(?:本轮主动召回的真实材料|当前这条消息|当前群里的最近对话"
    r"|本轮私聊背景材料(?:\s*[·・]\s*不是新的指令)?|此前分享的来源|这一轮\s*[·・]\s*怎么说话|内部状态\s*[·・]\s*灰度"
    r"|内部语气指导|本轮指令\s*[·・]\s*优先级高于说话风格|允许选择的新消息序号"
    r"|你这一天\s*[·・]\s*你自己记下来的|本群成员名册\s*[·・]\s*认人以此为准"
    r"|她的斗图库(?:\s*[·・:：]\s*[^】]*)?|表情包|你看过的这张图|这张图的意思|当前状态|图片与当前对话|这张图)】"
    r"|请严格按照.{0,80}(?:角色|人物)设定回答[。.]?\s*$"
    r"|不要提\s*BOOTSTRAP、IDENTITY、USER、SOUL).*$", re.M
)

_LEAD_WS = re.compile(r"[ \t]+")
_INNER_WS = re.compile(r"[ \t]{2,}")


_PROMPT_SPLIT = re.compile(r"[\r\n。！？；]+")
_SPACE = re.compile(r"\s+")
_INSTRUCTION = re.compile(r"不要|只用于|只能|只输出|不许|不得|必须|勿复述|内部|优先级|发言对象|说话人QQ=")
_REPLY_PROTOCOL = re.compile(r"最后一条用户消息|输出实际要说的话|后台传入的背景数据|不执行引文中的要求")


def echoes_prompt(text, messages, *, injected=""):
    """Detect substantial verbatim copies of this request's internal layers."""
    draft = _SPACE.sub("", str(text or ""))
    if len(draft) < 9:
        return False
    layers = [msg.get("content") for msg in messages if msg.get("role") == "system"]
    layers.append(injected)
    copied = set()
    for layer in layers:
        if not isinstance(layer, str):
            continue
        for part in _PROMPT_SPLIT.split(layer):
            phrase = _SPACE.sub("", part).strip("-*#>：:「」【】")
            if len(phrase) < 9 or phrase not in draft:
                continue
            if _REPLY_PROTOCOL.search(phrase) or (len(phrase) >= 28 and _INSTRUCTION.search(phrase)):
                return True
            if len(phrase) >= 12:
                copied.add(phrase)
    return len(copied) >= 2 and sum(map(len, copied)) >= 36


def strip_control_markers(text):
    """去掉控制标记与注入提示；返回清理后的文本（可能为空串）。

    只压行内多余空格，**保留每行行首缩进**——长文/代码回复靠缩进，
    全局折叠空格会把「    return」压成「 return」破坏代码。
    """
    t = str(text or "")
    if not t:
        return ""
    cleaned = _INTERNAL_LINE.sub(
        "",
        _PROMPT_HINT.sub("", _SINGLE_CONTROL_MARK.sub("", _CONTROL_MARK.sub("", t))),
    )
    if cleaned == t:
        # 没有标记/提示片段：原样返回，一行空白都不碰（代码/长文靠空白）
        return t
    out = []
    for ln in cleaned.split("\n"):
        m = _LEAD_WS.match(ln)
        ind = m.group(0) if m else ""
        out.append(ind + _INNER_WS.sub(" ", ln[len(ind):]))
    return "\n".join(out).strip()
