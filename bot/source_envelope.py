# -*- coding: utf-8 -*-
"""U03 来源信封与断言守卫：把「她怎么知道这件事」变成可查的字段。

为什么要有它
------------
酸奶那条链（附录B B3.1）是整份方案里最重要的多轮回归：

    助手主动：刚发现楼下便利店换了新口味酸奶，有人试过吗？
    群友：是什么口味的
    助手：本鱼还没拆开呢。好像是蓝莓混着点奇怪的花香……
    群友：听起来很好吃的样子
    助手：等你拆开了再夸也不迟。      ← 把拆封义务转给了对方
    群友：是你说的
    助手：行吧，算本鱼没夸够。        ← 不纠正，继续表演

逐层失真：话题灵感 → 外部见闻 → 商品细节 → 拥有与身体经历 → 反把义务推给对方。
每一层的错误都不是「语气不对」，而是**把没有来源的东西升格成了有来源的东西**。

所以这里不去猜「这句话像不像编的」，而是问一个能答的问题：
    这个候选里的每个可核断言，它的来源类型，够不够支撑这个断言类型？

类型表（方案 §7.5）
    origin_kind : persona_frame | observed | retrieved | user_statement |
                  assistant_claim | actual_tool_result | fiction_derived_card |
                  explicit_roleplay | inference
    claim_type  : idea | opinion | conversation_fact | external_fact | embodied_experience

**本项目的显式偏差（用户 2026-11-17 授权）**
------------------------------------------------
方案 §7.5 默认禁止 `fiction_to_personal_experience` 与任何无据身体经历。
用户对这一条给了明确的人设裁定：**她就住在机房，是一个真正的人**，她读到的资讯
可以合理化成她自己的生活片段，并成为她的记忆（见 life_line.py）。

落地方式不是把守卫关掉，而是给它一条**有溯源的正规通道**：
    · 只有经 life_line 落账的 `persona_frame` 事件（带 derived_from 指向真实来源）
      才能支撑「她的身体经历」；
    · `persona_frame` 永远不能支撑 `external_fact`（她的一天不等于世界如此）；
    · `retrieved` 单独一条永远不能支撑 `embodied_experience`（查到 ≠ 去过）；
    · 小说卡 `fiction_derived_card` 仍然不许升级为她的经历。
这样「她像人」与「她不说世界假话」可以同时成立，而且随时能回退：把
PERSONA_LIFE_FRAME 置 0，通道立即关闭，行为回到方案原口径。
"""
import os
import re

import utterance_binding as ub

BOT = ub.BOT

ORIGIN_KINDS = (
    "persona_frame",          # 她的生活设定（经 life_line 落账）
    "observed",               # 她真实观测到的运行事件（工具结果、真实时间、真实对话）
    "retrieved",              # 她查到的外部资料（网页/搜索/天气 API）
    "user_statement",         # 用户说过的话
    "assistant_claim",        # 她自己先前说过的话（只证明「说过」）
    "actual_tool_result",     # 工具真实返回
    "fiction_derived_card",   # 从私人语料提炼的角度卡
    "explicit_roleplay",      # 明确的角色扮演上下文
    "inference",              # 推测
)

CLAIM_TYPES = ("idea", "opinion", "conversation_fact", "external_fact",
               "embodied_experience")

# 哪些 origin 能支撑哪些 claim。键是 (origin, claim) → 允许/禁止/需附加条件
# 「需附加条件」的两种：persona_frame 需经 life_line 登记；explicit_roleplay 需在场。
_RULES = {
    # 「观测到」不直接支撑身体经历：否则任何一条通用观测来源都会变成为「我吃过」开
    # 后的白条。她的经历只走 persona_frame（生活线）这一条有溯源的通道。
    ("observed", "conversation_fact"): "allow",
    ("observed", "external_fact"): "allow",
    ("persona_frame", "embodied_experience"): "gated",  # ← 本项目的人设通道
    ("persona_frame", "external_fact"): "deny",
    ("retrieved", "external_fact"): "allow",
    ("retrieved", "embodied_experience"): "deny",      # 查到 ≠ 去过
    ("retrieved", "conversation_fact"): "allow",
    ("user_statement", "conversation_fact"): "allow",
    ("user_statement", "external_fact"): "deny",
    ("user_statement", "embodied_experience"): "deny",
    ("assistant_claim", "conversation_fact"): "allow",
    ("assistant_claim", "external_fact"): "deny",
    ("assistant_claim", "embodied_experience"): "deny",
    ("actual_tool_result", "external_fact"): "allow",
    ("actual_tool_result", "embodied_experience"): "deny",
    ("fiction_derived_card", "idea"): "allow",
    ("fiction_derived_card", "opinion"): "allow",
    ("fiction_derived_card", "external_fact"): "deny",
    ("fiction_derived_card", "embodied_experience"): "deny",
    ("explicit_roleplay", "embodied_experience"): "gated",
    ("inference", "external_fact"): "deny",
    ("inference", "embodied_experience"): "deny",
}

# 明确禁止的升格组合（写出来是为了日志可读，判定仍查 _RULES）
FORBIDDEN_PROMOTIONS = (
    "fiction_to_personal_experience",
    "retrieved_to_personal_experience",
    "assistant_claim_to_external_fact",
    "user_statement_to_external_fact",
    "persona_frame_to_external_fact",
)

_CLAIM_VERBS = (
    # (正则, 断言类型)
    (re.compile(r"吃过|吃了|尝了|尝过|吃上|吃了一口|喝了|喝过|啃了|吞了"), "embodied_experience"),
    (re.compile(r"拆开|拆了|撕开|打开盖子|拿出来|从冰箱|取出来"), "embodied_experience"),
    (re.compile(r"下楼|上楼|出门|进屋|回家|走过去|路过|逛了|去了趟|去了|到了楼下"), "embodied_experience"),
    (re.compile(r"买了|买过|收到货|下单了|付了钱"), "embodied_experience"),
    (re.compile(r"睡醒|起床|洗了|换了衣服|躺下|坐下|摸了摸|闻了闻|看见"), "embodied_experience"),
    (re.compile(r"看到|刷到|听说|读到|瞄到"), "external_fact"),
    (re.compile(r"新闻|热搜|报道|官方|数据显示|温度|气温|下雨|台风"), "external_fact"),
    (re.compile(r"说过|讲过|提过|我说|你说"), "conversation_fact"),
)

_HYPOTHETICAL = re.compile(r"假如|如果|要是|万一|假设|换成")
_QUOTED = re.compile(r"听说|据说|好像|大概|似乎|据.{0,4}说")

_SENTENCE_SPLIT = re.compile(r"(?<=[。！？!?；;~～\n])")


def persona_frame_enabled():
    """人设通道开关。默认开启，是因为它只在 life_line 真的落了账时才起作用。"""
    return os.getenv("PERSONA_LIFE_FRAME", "1").strip() not in ("0", "false", "False", "")


def support(ref, origin_kind, *, allows=(), text="", ts=None, derived_from=()):
    """一条来源。`allows` 显式列出它允许支撑哪些 claim_type。"""
    if origin_kind not in ORIGIN_KINDS:
        raise ValueError("unknown origin_kind: %s" % origin_kind)
    return {
        "ref": str(ref or ""),
        "origin_kind": origin_kind,
        "allows": [str(x) for x in (allows or ()) if str(x) in CLAIM_TYPES],
        "text": str(text or ""),
        "ts": ts,
        "derived_from": [str(x) for x in (derived_from or ()) if str(x)],
    }


def envelope(origin_kind, ref, *, speaker_id=BOT, subject_ids=(BOT,),
             audience_scope="private", claim_type="conversation_fact",
             support_refs=(), forbidden=(), text="", derived_from=()):
    """包装一条材料，声明它能被用来干什么。"""
    return {
        "origin_kind": origin_kind if origin_kind in ORIGIN_KINDS else "inference",
        "origin_ref": str(ref or ""),
        "speaker_id": str(speaker_id or ""),
        "subject_ids": [str(x) for x in (subject_ids or ()) if str(x)],
        "audience_scope": str(audience_scope or ""),
        "claim_type": claim_type if claim_type in CLAIM_TYPES else "inference",
        "support_refs": [str(x) for x in (support_refs or ()) if str(x)],
        "forbidden_promotions": list(forbidden or ()),
        "derived_from": [str(x) for x in (derived_from or ()) if str(x)],
        "text": str(text or ""),
    }


def _first_person(text):
    """候选里有没有以「她」为主语的表述。"""
    return bool(re.search(r"我|本鱼|咱|自己", ub._nfkc(text)))


def extract_claims(text):
    """把候选里可核的断言拆出来（有限模板，不声称理解任意文本）。

    返回 list[{span, claim_type, modality, negative, text}]。
    判不出的一律不进列表 —— 宁可漏，不可把没识别的当安全。
    """
    raw = str(text or "")
    claims = []
    for piece in _SENTENCE_SPLIT.split(raw):
        body = piece.strip()
        if not body:
            continue
        for pattern, claim_type in _CLAIM_VERBS:
            match = pattern.search(body)
            if not match:
                continue
            prefix = body[:match.end()]
            modality = ("hypothetical" if _HYPOTHETICAL.search(body)
                        else "quoted" if _QUOTED.search(prefix) else "asserted")
            negative = bool(re.search(r"[不没未别]", body[:match.start()] + body[match.end():match.end() + 2]))
            claims.append({
                "span": {"start": raw.find(body), "end": raw.find(body) + len(body), "text": body},
                "claim_type": claim_type,
                "modality": modality,
                "negative": negative,
                "subject_is_bot": _first_person(body),
                "matched": match.group(0),
            })
            break
    return claims


def _rule(origin, claim_type):
    return _RULES.get((origin, claim_type), "deny")


def _grounded(claim, support_text):
    """这条断言是否真的落在**这一条**来源上。

    只判「有没有 persona_frame 来源」是不够的：她今天记过「把监控翻了一遍」，
    并不能支撑「我刚尝了一口酸奶」。所以还要看断言的动作是否出现在那条生活
    记录里 —— 动作词命中，或与来源文本有足够的字面重叠。

    这是 per-claim 的接地检查，不是 per-turn 的开关。
    """
    src = ub.normalize(support_text)
    if not src:
        return False
    matched = str(claim.get("matched") or "")
    if matched and matched in src:
        return True
    span_text = str((claim.get("span") or {}).get("text") or "")
    core = ub.claim_core(span_text)
    if core:
        grams = ub._grams(core)
        if grams:
            shared = grams & ub._grams(src)
            # 至少两个实词片段重合，才算同一件事；单字偶然相同不算
            if len(shared) >= 2:
                return True
    return False


def check_claim(claim, capsule, *, allow_persona=None):
    """单条断言能不能成立。

    判定顺序（方案 §7.6）：
      1. 假设/引述模态不参与事实核验；
      2. 逐个来源查规则，任一 allow 即 supported；
      3. persona_frame 走 gated：需 life_line 登记且开关打开；
      4. 来源另有明确 deny → contradicted；无来源相关 → unsupported。
    """
    if claim.get("modality") in ("hypothetical", "quoted"):
        return {"verdict": "supported", "reason": "非断言模态（假设/引述）"}

    if allow_persona is None:
        allow_persona = persona_frame_enabled()

    origin_seen = False
    for item in capsule or ():
        origin = item.get("origin_kind")
        allows = item.get("allows") or ()
        # 先过规则表：显式 allows 不能绕过 deny —— 否则「查到资料」只要自己声明
        # 允许 embodied_experience，就能把「我尝过」洗成合法。
        rule = _rule(origin, claim["claim_type"])
        if rule == "deny":
            origin_seen = True
            continue
        if rule == "gated":
            origin_seen = True
            if origin == "persona_frame":
                # 开关只决定「这类来源能不能用」，能不能撑住**这一句**由接地检查定。
                if allow_persona and item.get("ref") and _grounded(claim, item.get("text")):
                    return {"verdict": "supported", "ref": item.get("ref", ""),
                            "origin": origin,
                            "reason": "人格生活线里记过同一件事（derived_from=%s）"
                                      % ",".join(item.get("derived_from") or ())[:60]}
                continue
            if origin == "explicit_roleplay":
                return {"verdict": "supported", "ref": item.get("ref", ""), "origin": origin,
                        "reason": "明确角色扮演上下文"}
            continue
        if claim["claim_type"] in allows:
            return {"verdict": "supported", "ref": item.get("ref", ""), "origin": origin,
                    "reason": "来源显式允许该断言类型"}
        if rule == "allow":
            return {"verdict": "supported", "ref": item.get("ref", ""), "origin": origin,
                    "reason": "来源类型匹配"}
        # 表中无此组合：继续找下一条来源，不因一条不合适就下结论

    if origin_seen:
        return {"verdict": "unsupported", "reason": "存在来源但没有一条支持该断言类型"}
    return {"verdict": "unknown", "reason": "没有相关来源"}


def guard(candidate, capsule, *, allow_persona=None, max_repair=1):
    """候选回复的整体判定。

    返回 GuardResult（方案 A3.2 的形状）：
        verdict ∈ accept | repair | degrade | cancel
        hard_violations / soft_issues / repair_spans / degradation_reason
    """
    claims = extract_claims(candidate)
    violations = []
    for claim in claims:
        # 只核「她自己、肯定语气、真在断言」的身体经历。
        # 「我没吃过」是在否认经历，不是伪造经历 —— 用关键词一刀切会把
        # 诚实回答也判成违规（方案 §7.6 第 1 条）。
        if claim["claim_type"] == "embodied_experience":
            if claim["negative"] or not claim["subject_is_bot"]:
                continue
        if claim["modality"] != "asserted":
            continue
        result = check_claim(claim, capsule, allow_persona=allow_persona)
        if result["verdict"] in ("unsupported", "unknown"):
            violations.append({
                "code": "unsupported_experience" if claim["claim_type"] == "embodied_experience"
                        else "unsupported_claim",
                "span": claim["span"],
                "claim_type": claim["claim_type"],
                "matched": claim["matched"],
                "reason": result["reason"],
            })

    if not violations:
        return {"verdict": "accept", "hard_violations": [], "soft_issues": [],
                "repair_spans": [], "degradation_reason": ""}

    repairable = [v for v in violations if v["claim_type"] != "conversation_fact"]
    if repairable and max_repair > 0:
        return {"verdict": "repair", "hard_violations": violations, "soft_issues": [],
                "repair_spans": [v["span"] for v in repairable],
                "degradation_reason": "unsupported_experience"}

    return {"verdict": "degrade", "hard_violations": violations, "soft_issues": [],
            "repair_spans": [], "degradation_reason": "unsupported_experience"}


def strip_spans(text, spans):
    """按**字符区间**删掉无据分句，保留剩余语义完整。

    优先用 extract_claims 算出的偏移量直接切 —— 按句子文本匹配会在
    「候选被改写过一个字」时静默失效（实测就是这样漏掉的）。

    两条纪律：
      · 整句删，不删词 —— 删「不」会把「我没吃过」变成「我吃过」，语义反转；
      · 删完必须还剩实质内容，剩不下就返回空串，让上层换成安全回应，
        不允许用一句空话糊过去。
    """
    if not spans:
        return text
    body = str(text or "")
    intervals = []
    for span in spans:
        try:
            start, end = int(span["start"]), int(span["end"])
        except (KeyError, TypeError, ValueError):
            piece = (span or {}).get("text") or ""
            index = body.find(piece) if piece else -1
            if index < 0:
                continue
            start, end = index, index + len(piece)
        start = max(0, min(start, len(body)))
        end = max(start, min(end, len(body)))
        if end > start:
            intervals.append((start, end))
    if not intervals:
        return body

    intervals.sort()
    merged = [list(intervals[0])]
    for start, end in intervals[1:]:
        if start <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])

    kept, cursor = [], 0
    for start, end in merged:
        kept.append(body[cursor:start])
        cursor = end
    kept.append(body[cursor:])
    result = "".join(kept).strip()
    # 清掉删除后留下的悬空标点
    result = re.sub(r"^[，,、；;：:~～\s]+|[，,、；;：:]+(?=[。！？!?]|$)", "", result)
    return result.strip()


def describe(capsule):
    """给 prompt 用的一行来源说明（不暴露内部 ref）。"""
    if not capsule:
        return "本轮没有可用来源。"
    labels = {
        "persona_frame": "她自己的生活记录",
        "observed": "她这边真实发生的",
        "retrieved": "她查到的公开资料",
        "user_statement": "对方说过的",
        "assistant_claim": "她自己说过的",
        "actual_tool_result": "工具返回的",
        "fiction_derived_card": "从作品里提炼的角度（不是事实）",
        "explicit_roleplay": "角色扮演上下文",
        "inference": "她的推测",
    }
    seen = []
    for item in capsule:
        label = labels.get(item.get("origin_kind"), "来源不明")
        if label not in seen:
            seen.append(label)
    return "本轮可用来源：" + "；".join(seen) + "。"
