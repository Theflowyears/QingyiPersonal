"""听弦. CPU-only analysis and traceable sentence edits for Chinese chat."""
from dataclasses import asdict, dataclass
import re


@dataclass(frozen=True)
class Frame:
    act: str
    focus: str
    evidence: str
    boundaries: tuple = ()


@dataclass(frozen=True)
class Edit:
    start: int
    end: int
    before: str
    reason: str
    after: str = ""


@dataclass(frozen=True)
class Revision:
    frame: Frame
    text: str
    edits: tuple
    issues: tuple = ()

    def record(self):
        return asdict(self)


_CLOSING = re.compile(r"(?:先不聊了?|不想(?:再说|聊|说了)|不说这个了|一会儿聊|改天聊|我去忙了|我先吃|先睡了|(?:我)?先去忙了|回头聊|晚安)[哦啦啊哈呀。！!～~\s]*$")
_CORRECTION = re.compile(r"(?:我说反了|我说的是|其实是|你(?:听|记)错了|不是[^。！？\n]{1,20}[，,]\s*(?:而?是))\s*[，,:：]?\s*([^。！？\n]{1,45})")
_LITERAL = re.compile(r"翻译|照(?:着|原样)说|复述|比喻|比方|仿写|写诗|原文|代码|举例|引用")
_COMFORT = re.compile(r"(?:想|要|求|给我|能不能|可以).{0,6}(抱|安慰)|^抱抱")
_SENTENCE = re.compile(r"[^。！？!?\n]+[。！？!?]*|[。！？!?]+")
_STYLES = {
    "comfort": r"(?:来[,，]?)?(?:那就|先|再)?(?:给你(?:一?个)?(?:大大?的)?(?:拥抱|抱抱)|(?:我|让我)?抱抱你|过来(?:给我|让我)?抱一下)[吧呀啦哦~～]*",
    "reassure": r"(?:不管怎样[,，]?)?(?:我会一直陪着你|我一直都?在|有我陪着你)[的呀哦呢]*",
    "interview": r"(?:(?:你)?还想聊(?:点)?什么|(?:那)?你觉得呢|还有什么想(?:说|聊)的吗|要不要再聊聊)[呀吗呢]*",
    "stock_image": r"(?:你就像(?:我的|一颗|一个)?(?:小太阳|小星星)|(?:我)?心里(?:就)?像(?:开了(?:一朵)?花|撒了(?:一把)?糖))",
    "ack": r"(?:我(?:能|可以)?理解你的(?:感受|心情)|听起来你真的很不容易|我完全明白你的意思)[的呀呢]*",
}
_STYLES = {name: re.compile(pattern) for name, pattern in _STYLES.items()}
# A claim, a refusal, a number or a quoted utterance never enters the
# deletable set unless the *entire* sentence matches a licensed pattern.
_PUNCT = " \t\n\r。！？!?~～"
_VERBATIM = re.compile(r"""[`「」『』“”"'《》]|https?://|\[\[""")
_FOCUS_STOP = re.compile(r"[，,。！？!?\n]")
_REQUEST_PREFIX = r"(?:你)?(?:拜托|麻烦|能不能|可不可以)?(?:先)?"
_REQUEST_SUFFIX = r"(?:了|就行|就好|一下)?[啦啊哦哈呀吧嘛～~]*"
_REQUESTS = {
    "listen": r"(?:别|不要|不用)(?:再|一直)?(?:追问|问我|问下去|问了)|"
              r"(?:只要|就)?听我(?:讲|说)(?:完|就行|就好)?|让我(?:讲|说)完",
    "no_advice": r"(?:别|不要|不用)(?:急着)?(?:给我(?:出主意|建议)|教我怎么做|提建议)",
    "plain": r"(?:别|不要|不用)(?:再|老是)?(?:打比方|用比喻|打比喻|用那种比喻)",
}
_REQUESTS = {name: re.compile(_REQUEST_PREFIX + "(?:" + pattern + ")" + _REQUEST_SUFFIX)
             for name, pattern in _REQUESTS.items()}
_REQUEST_DIRECTIONS = {
    "listen": "对方想先说完，接一句陈述。",
    "no_advice": "对方想分享，先听着。",
    "plain": "对方要直说，用平常的字。",
}
_ADVICE_START = re.compile(r"^(?:你(?:可以|不妨|最好|应该|要不)|要不(?:然)?你|建议你)")
_ADVICE_CLAUSE = re.compile(r"(?:^|[,，])(?:你)?(?:最好|不妨|得先|得找|得去|可以试试|可以先)")
_NEW_TOPIC = re.compile(r"换个话题|说点别的|说个别的|说回|另外问|对了[，,]|话说回来")
_REOPEN = {
    "listen": re.compile(r"你(?:来|可以|随便)问|你问吧|问我吧"),
    "no_advice": re.compile(r"给我(?:点|个|些)?(?:建议|主意)|你(?:有(?:什么|啥)建议|觉得(?:我)?(?:该|应该)|会怎么)|怎么办|怎么(?:办才好|弄比较好)|帮我想想"),
    "plain": re.compile(r"打个比方|用个比喻|想个比喻"),
}
_COMPARISON = re.compile(r"(?:好像|仿佛|宛如|犹如|就像|像)(?:是)?(?:一[团颗片束朵只条把块锅场层阵张盏]|[只颗朵])")
_SIMPLE_QUESTION = re.compile(
    r"^(?:[嗯哼啊欸哦][，,]\s*)?"
    r"(?:(?:快说|说说|接着说)[，,]\s*)?"
    r"(?:[^，,：:；;]{2,45}[？?]|[^，,：:；;]{1,25}[，,]\s*"
    r"(?:是不是|有没有|会不会|难道)[^，,：:；;]{1,40}[？?]|(?:那|后来|最后)[^，,：:；;]{0,40}"
    r"(?:算什么|怎么了|怎么办|怎么回事)[啊呀啦]?[。！？!?]?)$"
)
_QUESTION_TAIL = re.compile(
    r"[,，]\s*(?:后来|倒是|里面|背后|然后|那你|你)"
    r"[^，,。！？!?]{0,25}(?:什么|怎么|哪[个种里只]|吗|是不是)"
    r"[^，,。！？!?]{0,10}[？?]\s*$"
)
_DEPENDENT_CLAUSE = re.compile(r"如果|要是|假如|除非|因为|虽然|既然")
_REPORT_PREFIX = re.compile(r"(?:如果|假如|要是)|[他说她妈爸姐哥](?:还|又)?(?:告诉我|跟我说|对我说|说过|说)[：:,，]?$")


def _boundaries(value):
    found = []
    for clause in re.finditer(r"[^，,。！？!?\n；;]+", value):
        # Only a direct request in the user's own voice licenses an edit.
        prefix = value[:clause.start()].rstrip("，, ")
        if any(prefix.count(left) > prefix.count(right) for left,right in (("“","”"),("「","」"),("『","』"))) or prefix.count('"') % 2:
            continue
        if _REPORT_PREFIX.search(re.split(r"[。！？!?\n]", prefix)[-1]):
            continue
        for name, pattern in _REQUESTS.items():
            if pattern.fullmatch(clause[0].strip()):
                found.append((name, clause))
    return found


def interpret(message):
    value = message.strip()
    requests = _boundaries(value)
    boundaries = tuple(dict.fromkeys(name for name, _ in requests))
    remaining = value
    for _, clause in reversed(requests):
        remaining = remaining[:clause.start()] + " " * len(clause[0]) + remaining[clause.end():]
    for act, regex in (("literal", _LITERAL), ("close", _CLOSING),
                       ("correct", _CORRECTION), ("seek_comfort", _COMFORT)):
        found = regex.search(remaining if act == "literal" else value)
        if found:
            focus = found[1] if act == "correct" else value
            return Frame(act, focus[:80], found[0], boundaries)
    focus = [part.strip() for part in _FOCUS_STOP.split(remaining) if part.strip()]
    return Frame("share", focus[-1][:80] if focus else "", requests[0][1][0] if requests else "", boundaries)


def interpret_turn(message, user_history=()):
    """A short-lived request to listen can extend into the next two user turns."""
    frame = interpret(message)
    if frame.act in ("literal", "close") or _NEW_TOPIC.search(message):
        return frame
    carry = set()
    for old in user_history[-2:]:
        prior = interpret(old)
        if prior.act in ("literal","close") or _NEW_TOPIC.search(old):
            carry.clear()
        carry.difference_update(k for k,rule in _REOPEN.items() if rule.search(old))
        carry.update(prior.boundaries)
    carry.difference_update(k for k,rule in _REOPEN.items() if rule.search(message))
    boundaries = tuple(dict.fromkeys([*frame.boundaries,*sorted(carry)]))
    if boundaries == frame.boundaries:
        return frame
    return Frame(frame.act,frame.focus,frame.evidence,boundaries)


def planning_hint(frame):
    return "".join(_REQUEST_DIRECTIONS[key] for key in frame.boundaries)


def _units(text):
    for match in _SENTENCE.finditer(text):
        bare = match[0].strip(_PUNCT)
        if bare:
            style = next((k for k, rule in _STYLES.items() if rule.fullmatch(bare)), "")
            yield match, style


_AMOUNTS = r"大半个|一大半|一小半|一半|半个|两个|三个|一个"
_RECEIVED = re.compile(r"(?:是)?(?P<amount>"+_AMOUNTS+r")(?:才|是)?(?:分|留)?给我[的啦呀。！!]*")
_DIRECT_AMOUNT = re.compile(r"(?:给你(?:留了|分了)?|你(?:收到|分到|拿到)(?:了)?)(?P<amount>"+_AMOUNTS+r")")
_IMAGINED = re.compile(r"^(?:[嗯啊哦][，,])?我(?:刚刚?|上次|之前|以前|昨天|今天早上|这会儿|正打算|正准备)"
                       r"(?:路过|坐在|躺在|出门|排队|分(?:了|蛋糕|蛋挞)|去(?:喝|吃|买)|买了|吃了|喝了|在(?:店里|路上))")
_WITNESS = re.compile(r"(?P<join>^|[,，])\s*(?:我(?:都|可|刚才)?(?:亲眼(?:看见|看到)|看着|在旁边看着)你"
                      r"(?:吃完|吃下|吃了|跑进|走进|上台|上车|摔倒|收起来|装好)|我(?:刚才)?就站在你旁边)"
                      r"[了啦呢哦呀啊的]*[。！!～~]*$")
_HEDGE = re.compile(r"如果|要是|假如|比如|举例|可能|没|不是|才怪|[？?]")
_EMOJI = re.compile(r"^[\W_]+$", re.UNICODE)


_OPENING = re.compile(r"^(哎呀|啧啧?|哼哼?|哎哟|好家伙|嘿嘿|哇塞|你这孩子)[，,。！!、]\s*")


def _stale_prefix(text, previous):
    opening = _OPENING.match(text)
    if opening and sum(bool((m := _OPENING.match(line)) and m[1] == opening[1])
                       for line in previous[-4:]) >= 2:
        return opening
    return None


def revise(message, draft, previous=(), *, self_evidence=None, frame=None):
    """self_evidence=None leaves grounding to the host. An empty list means
    that the host has supplied no evidence of physical-world activity."""
    return _revise(frame or interpret(message), draft, previous, self_evidence)


def _revise(frame, draft, previous, self_evidence):
    if frame.act == "literal" or _VERBATIM.search(draft) or len(draft) > 640:
        return Revision(frame, draft, ())
    recent = [{style for _, style in _units(line[:640]) if style} for line in previous[-4:]]
    units = list(_units(draft))
    edit_candidates = []
    issues = []
    received = _RECEIVED.fullmatch(frame.focus) if frame.act == "correct" else None
    if received and _HEDGE.search(frame.focus):
        received = None
    for match, style in units:
        segment = match[0].strip()
        witness = _WITNESS.search(match[0]) if self_evidence is not None and not _HEDGE.search(segment) else None
        followup = _QUESTION_TAIL.search(match[0]) if "listen" in frame.boundaries else None
        if witness and not any(witness[0].lstrip(",，").strip(_PUNCT) in fact for fact in self_evidence):
            prefix = match[0][:witness.start()].strip()
            if prefix:
                ending = re.search(r"[。！!～~]+$", match[0])
                edit_candidates.append(Edit(match.start()+witness.start(),match.end(),witness[0],
                                            "unsupported_witness",ending[0] if ending else "。"))
            else:
                edit_candidates.append(Edit(match.start(),match.end(),match[0],"unsupported_witness"))
        elif "plain" in frame.boundaries and _COMPARISON.search(segment):
            issues.append("unwanted_comparison")
        elif "listen" in frame.boundaries and _SIMPLE_QUESTION.fullmatch(segment):
            edit_candidates.append(Edit(match.start(), match.end(), match[0], "declined_question"))
        elif followup and len(match[0][:followup.start()].strip()) > 3 and not _DEPENDENT_CLAUSE.search(
                match[0][:followup.start()]):
            edit_candidates.append(Edit(match.start() + followup.start(), match.end(),
                                        followup[0], "declined_question", "。"))
        elif "no_advice" in frame.boundaries and _ADVICE_START.match(segment) and not re.search(r"[,，；;：:]", segment):
            edit_candidates.append(Edit(match.start(), match.end(), match[0], "declined_advice"))
        elif "no_advice" in frame.boundaries and _ADVICE_CLAUSE.search(segment):
            issues.append("declined_advice")
        elif (self_evidence is not None and _IMAGINED.match(segment) and not _HEDGE.search(segment)
                and not any(segment.strip(_PUNCT) in fact for fact in self_evidence)):
            edit_candidates.append(Edit(match.start(), match.end(), match[0], "unsupported_self_scene"))
        elif style:
            if frame.act == "seek_comfort" and style in ("comfort", "reassure"):
                continue
            repeated = sum(style in line for line in recent) >= 2
            inappropriate = style == "interview" and frame.act == "close"
            if repeated or inappropriate:
                reason = "closed_topic" if inappropriate else "repeated_" + style
                edit_candidates.append(Edit(match.start(), match.end(), match[0], reason))
        elif received and not _HEDGE.search(segment):
            # Only repair an explicit present-turn allocation to the same
            # recipient. A prior quantity or a second transaction is ambiguous.
            claim = re.fullmatch(r"(?:[嗯哦啊][，,]\s*)?(?:那|所以|原来)?(?:她|他|妈妈|你妈)?(" + _DIRECT_AMOUNT.pattern + r")[呢呀啊哦了。！!]*", match[0].strip())
            if claim and match[0] != match[0].strip():
                claim = None
            ambiguous = re.search(r"之前|上次|原来|本来|以前|再给|下次|还会|以为|想|昨天|明天|先给|之后", segment)
            if claim and not ambiguous and not segment[claim.end():].strip(_PUNCT+"了呢呀啊哦"):
                if received["amount"] != claim["amount"]:
                    start, end = claim.span("amount")
                    edit_candidates.append(Edit(match.start()+start, match.start()+end,
                                                claim["amount"], "correct_recipient_quantity", received["amount"]))
    prefix = _stale_prefix(draft, previous)
    if prefix and not any(edit.start < prefix.end() for edit in edit_candidates):
        edit_candidates.insert(0, Edit(0, prefix.end(), prefix[0], "repeated_opener"))
    text = draft
    for edit in reversed(edit_candidates):
        text = text[:edit.start] + edit.after + text[edit.end:]
    if not text.strip() or _EMOJI.fullmatch(text.strip()):
        issues.extend(e.reason for e in edit_candidates if e.reason in ("declined_advice","declined_question"))
        if any(e.reason in ("unsupported_self_scene","unsupported_witness") for e in edit_candidates):
            issues.append("needs_grounded_draft")
        return Revision(frame, draft, (), tuple(issues))
    return Revision(frame, text.strip() if edit_candidates else draft, tuple(edit_candidates), tuple(issues))

def _bigrams(value):
    return {value[i:i+2] for i in range(len(value)-1) if value[i:i+2].isalnum()}


def _candidate_rows(message, frame, drafts, previous, self_evidence):
    focus = _bigrams(frame.focus)
    old = [_bigrams(item) for item in previous[-4:]]
    for index, draft in enumerate(drafts):
        if not isinstance(draft, str) or not draft.strip():
            continue
        revision = _revise(frame, draft, previous, self_evidence)
        text = revision.text
        parts = _bigrams(text)
        overlap = max((len(parts & seen)/max(1,len(parts | seen)) for seen in old), default=0)
        same = any(text.strip(_PUNCT) == item.strip(_PUNCT) for item in previous[-4:])
        flags = list(revision.issues)
        if self_evidence is not None and revision.frame.act != "literal":
            # Detect a remaining autobiographical claim even in a draft that
            # was kept verbatim by the quote guard. Do not rewrite the quote.
            for unit, _ in _units(text):
                sentence = unit[0].strip()
                if (_IMAGINED.match(sentence) and not _HEDGE.match(sentence)
                        and not any(sentence.strip(_PUNCT) in fact for fact in self_evidence)):
                    flags.append("unsupported_self_scene")
                    break
        costs = {
            "repeat": 8 * overlap + (5 if same and revision.frame.act != "close" else 0),
            "echo": 4 if text.strip(_PUNCT)==message.strip(_PUNCT) and len(text)>8 else 0,
            "interview": 2 * max(0,text.count("？")+text.count("?") - (0 if revision.frame.act=="close" else 1)),
            "decoration": 2 if revision.frame.act!="literal" and re.search("仿佛|宛如|像是?一(?:颗|束|朵|只)",text) else 0,
            "grounding": -min(3,len(focus & parts)) * 0.35,
        }
        score = sum(costs.values())
        yield revision, {"index":index,"cost":round(score,3),"features":costs,"issues":flags}


def choose(message, drafts, previous=(), *, self_evidence=()):
    """Rank eligible drafts and return the feature-level scores for replay."""
    rows = list(_candidate_rows(message, interpret(message), drafts, previous, self_evidence))
    eligible = [(sum(row["features"].values()), row["index"], revision)
                for revision, row in rows if not row["issues"]]
    best = min(eligible, key=lambda item: item[:2])[2] if eligible else None
    return best, [row for _, row in rows]
