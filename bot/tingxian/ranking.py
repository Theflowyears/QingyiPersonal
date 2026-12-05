"""Compare alternate replies against user-provided evidence and dialogue usage."""
import re
from . import Edit, Revision, _candidate_rows, interpret_turn
from .evidence import (contradicted_choices, contradicted_state, inferred_wakefulness, stated_states,
                       unproven_state_tails, verified_recall)

# A small, transparent set of visually checkable attributes. An unknown slot
# costs a candidate only when it is asserted. A guess invited this turn is valid.
_VISUAL = re.compile(r"猫爪印|蝴蝶结|(?:那抹|那片|那一抹|是|选了)(深蓝|浅蓝|粉红|紫红|天蓝|蓝|红|黄|紫|绿|橙)色?|(?:深蓝|浅蓝|粉红|紫红|天蓝|红|黄|蓝|绿|紫|橙)色")
_PROFESSION = re.compile(r"你(?:原来|果然|竟然)?是(?:个|一名|一个)?([\u4e00-\u9fff]{0,5}(?:设计师|摄影师|画家|老师|导演))")
_MIND = re.compile(r"(?:你|她|他|你妈|你爸|奶奶|爷爷)(?:肯定|一定|绝对|准(?:是|会|得))"
                   r"(?:特别|很|高兴得|激动得)?(?:开心|感动|难受|失落|手抖|兴奋|紧张|笑得合不拢嘴|乐开花|眼眶红)")
_INVITE_GUESS = re.compile(r"你猜|猜猜|猜一[下猜]|想象|你觉得是什么")
_QUESTION = re.compile(r"[？?][啦哦～~！!\s]*$")
_DISTANT = re.compile(r"(?:上次|以前|昨天|刚才)(?:还|也|曾经)?(?:和|跟|在|去|排|买|吃|分|摔|穿|拍|练|学)")


_PHYSICAL_OFFER = re.compile(r"(?:我(?:这就|去|来|帮你|给你|可以帮你|待会儿给你)|我替你)"
                             r"(?:补光|拧螺丝|扛行李|开门|搬箱子|送到家|撑伞|按快门|扶着梯子)")
_VISIBLE_ITEM = re.compile(r"(?:那件|那条|那双|那顶|那幅|那张)(灰|蓝|红|紫|绿|黄|黑|白|粉)(?:色)?"
                           r"(?:毛衣|外套|围巾|手套|帽子|海报|照片)")
_VISUAL_JUDGMENT = re.compile(r"(?:这|你(?:挑|选)的)(?:个)?(?:颜色|款式)(?:真的?|看起来)?(?:太|挺|很)?(?:好看|衬你|有质感)")
_SIMILE = re.compile(r"(?:好像|活像|宛如|犹如|仿佛|像)(?:是)?(?:一)?(?:只|颗|团|朵|束|盏|头|匹|片|艘)"
                     r"(?P<vehicle>[^，,。？！!?；;\s]{1,15})")
_COLORFUL = re.compile(r"偷懒|躲懒|撒娇|害羞|闹脾气|赌气|迷路|打瞌睡|星星|流星|小太阳|棉花糖|小宇宙")
_FIGURATIVE_INVITE = re.compile(r"猜猜|想象|开个脑洞|拟人|讲个笑话|编个故事|打个比方")
_MODEL_CONTROL = re.compile(r"/(?:no_)?think\b|</?think>|<\|(?:im_start|im_end|endoftext)\|>", re.I)
_MODEL_FILLER = re.compile(r"\s*(?:default|none|null|n/a|unknown|answer|assistant|user)[.!?。！？\s]*",re.I)
_QUOTED_SPEECH = re.compile(r'''“[^”]*”|「[^」]*」|『[^』]*』|"[^"]*"|'[^']*' ''', re.X)
_PAST_PHYSICAL = re.compile(r"我(?:去年|前年|前几天|小时候|上(?:次|回|周|个月)|昨天|以前)"
                            r"(?:也|还|就|曾经|又)?(?:排练|忘词|摔|撞|扭伤|断了|丢了|迟到|上台|登台|拍照|坐车|乘车|搭车|撑伞)")
_FIRST_EVER = re.compile(r"(?:算是|就是|是)(?:你|她|他)(?:人生|这辈子|生平)(?:中|里|的)?第一")
_UNIVERSAL = re.compile(r"每(?:一)?[张首件条份把本个][^，,。！？!?]{0,8}都")
_CERTAIN_PLAN = re.compile(r"(?:肯定|一定|绝对)(?:是你(?:留着|特意|打算|准备)|要拿去|是要拿去)")
_QUESTIONS = re.compile(r"[？?]|(?:你是不是|你有没有|你打算(?:去哪|怎么))")
_GENERIC_PRAISE = re.compile(r"^(?:哇|哈哈|哎呀|不愧是)?[，,\s]*(?:你|可)?(?:真(?:的)?|好|太)(?:厉害|棒|有创意|勤快|细心|贴心|能干|会照顾人)[呀啦啊呢哦了～~。！!]*$")
_SAME_AGAIN = re.compile(r"你(?:是不是|怎么|这次)?又(?:是|在)?(迷路|迟到|走反|忘词|弄丢|排错队)")
_GENERIC_CARE = re.compile(r"(?:我会一直陪着你|别怕[，,]?有我呢|我一直都?在[这里]*[呀呢。！!]*$)")
_REOPENING = re.compile(r"(?:后来呢|接着呢|然后呢|怎么回事|再跟我说说)")
_INTRUSIVE_HISTORY = re.compile(r"(?:你(?:可|以前可)?老爱|我记得你)[^，。！？!?]{2,22}(?:每次都|还总|总会|老是)")
_PRESCRIPTIVE = re.compile(r"(?:^|[,，]|那么?|那就)(?:你)?(?:可|还|就)?得(?:好好|赶快|多|先|想想)|"
                           r"(?:^|[,，]|那么?|那就)(?:你)?(?:该|应该|最好)(?:换|想|试|去|好好)")
_CLOSING_ROLE = re.compile(r"^(?:好[呀啦啊哦]?[，,。]?\s*)?(?:那)?我先(?:去|吃|睡|寄|挂)")
_MIXED_SPEECH = re.compile(r"\b(?:probably|actually|maybe|definitely|basically|yeah|yep)\b",re.I)
_RECALL_TAIL = re.compile(r"[,，](?:那还记什么|(?:记)?你问得(?:真|也太)奇怪)(?:了)?[。！？!?]*$")
_ASK_OPINION_RE = re.compile(r"你猜|问我|你怎么想|你觉得")
_RECALL_QUERY_RE = re.compile(r"你(?:还)?记得|哪只")
_ASCII_WORD_RE = re.compile(r"[a-zA-Z]{4}")
_FIRST_HINT_RE = re.compile(r"第一|头一|第一次")
_UNIVERSAL_HINT_RE = re.compile(r"每|全都|全是|都是")
_PLAN_HINT_RE = re.compile(r"留着|特意|打算|准备|要拿去")
_HISTORY_HINT_RE = re.compile(r"每次|总是|总爱|老是")
_APPEARANCE_HINT_RE = re.compile(r"好看|衬我|很美|有质感")
_SELF_PAST_RE = re.compile(r"我(?:上次|以前|昨天|刚才)")


def rhythm_costs(message, candidate, previous, user_history, frame):
    """Score what the utterance asks of the other person, across phrasing."""
    result = {}
    if frame.act == "literal":
        return result
    question = bool(_QUESTION.search(candidate))
    if question and not _ASK_OPINION_RE.search(message):
        prior_questions = sum(bool(_QUESTION.search(turn)) for turn in previous[-3:])
        result["repeated_question"] = prior_questions * .85
        if frame.act == "close":
            result["reopens_turn"] = 2
    if _GENERIC_PRAISE.fullmatch(candidate.strip()) and any(
            _GENERIC_PRAISE.fullmatch(turn.strip()) for turn in previous[-3:]):
        result["recycled_praise"] = 2
    if _GENERIC_CARE.search(candidate) and frame.act != "seek_comfort" and any(
            _GENERIC_CARE.search(turn) for turn in previous[-3:]):
        result["recycled_reassurance"] = 2
    if question and _REOPENING.search(candidate) and any(_QUESTIONS.search(turn) for turn in previous[-2:]):
        result["generic_followup"] = 1
    if any(again[1] not in " ".join(user_history[-4:]) for again in _SAME_AGAIN.finditer(candidate)):
        result["unconfirmed_recurrence"] = 2.5
    return result


def _utterance_key(text):
    return "".join(c for c in text.casefold() if c.isalnum())


def _surface_issues(text, message, previous, history, frame):
    if frame.act == "literal":
        return []
    if _MODEL_CONTROL.search(text) and not _MODEL_CONTROL.search(message):
        return ["model_control_in_reply"]
    if _MODEL_FILLER.fullmatch(text) and not _MODEL_FILLER.fullmatch(message):
        return ["model_placeholder_in_reply"]
    key = _utterance_key(text)
    if len(key) < 5 or frame.act == "close":
        return []
    if any(key == _utterance_key(turn) for turn in [*history[-4:], message]):
        return ["verbatim_user_echo"]
    if any(key == _utterance_key(turn) for turn in previous[-4:]) and not verified_recall(message,text,history):
        return ["verbatim_self_repeat"]
    return []


def imagery_cost(message, candidate, previous, user_history):
    if _FIGURATIVE_INVITE.search(message):
        return 0
    images = list(_SIMILE.finditer(candidate))
    if not images:
        return 0
    source = " ".join([*user_history[-2:], message])
    cost = 0
    for image in images:
        # A metaphor introduced by the user is a shared reference. A recognisable
        # physical comparison may also be informative without a prior reference.
        colorful = _COLORFUL.search(image["vehicle"])
        if colorful and colorful[0] not in source:
            cost += 3
    if any(_SIMILE.search(response) for response in previous[-2:]):
        cost += 2
    return cost


def select(message,drafts,previous,history,index=None):
    user_facts = " ".join([*history[-8:],message])
    frame = interpret_turn(message,history)
    states = stated_states([*history,message])
    trace=[]
    options=[]
    for revision, row in _candidate_rows(message, frame, drafts, previous, ()):
        trace.append(row)
        txt=revision.text
        if states and frame.act != "literal" and not revision.edits and _RECALL_QUERY_RE.search(message):
            tail = _RECALL_TAIL.search(txt)
            edits = [Edit(start,end,txt[start:end],"unsupported_state_inference","。")
                     for start,end in unproven_state_tails(message,txt,states)]
            if tail and any(name + state in txt[:tail.start()] for (name,_),state in states.items()):
                edits.append(Edit(tail.start(),tail.end(),tail[0],"unsupported_judgment_tail","。"))
            if edits:
                for edit in reversed(edits):
                    txt = txt[:edit.start] + edit.after + txt[edit.end:]
                revision = Revision(frame,txt,tuple(edits),revision.issues)
        row["issues"].extend(_surface_issues(txt,message,previous,history,frame))
        features=row["features"]
        costs=[]
        if frame.act != "literal":
            ordinary_text = _QUOTED_SPEECH.sub("",txt)
            if _PAST_PHYSICAL.search(ordinary_text):
                row["issues"].append("unsupported_autobiography")
            if _PHYSICAL_OFFER.search(ordinary_text):
                row["issues"].append("unavailable_physical_action")
            if contradicted_state(ordinary_text,states) and not _INVITE_GUESS.search(message):
                row["issues"].append("contradicted_state")
            if inferred_wakefulness(message,ordinary_text,states):
                costs.append("inferred_state_without_evidence")
            if "no_advice" in frame.boundaries and _PRESCRIPTIVE.search(ordinary_text):
                row["issues"].append("declined_advice")
            if _MIXED_SPEECH.search(ordinary_text) and not _ASCII_WORD_RE.search(message):
                costs.append("involuntary_code_switch")
            if frame.act=="close" and _CLOSING_ROLE.search(message) and _CLOSING_ROLE.search(ordinary_text):
                row["issues"].append("echoed_speaker_action")
        if frame.act!="literal" and not _INVITE_GUESS.search(message):
            features["figurative_detail"]=imagery_cost(message,txt,previous,history)
            costs.extend(contradicted_choices(txt,[*history,message]))
            if _FIRST_EVER.search(txt) and not _FIRST_HINT_RE.search(user_facts):
                costs.append("invented_first")
            if _UNIVERSAL.search(txt) and not _UNIVERSAL_HINT_RE.search(user_facts):
                costs.append("invented_universal")
            if _CERTAIN_PLAN.search(txt) and not _PLAN_HINT_RE.search(message):
                costs.append("presumed_plan")
            if _INTRUSIVE_HISTORY.search(txt) and not _HISTORY_HINT_RE.search(user_facts):
                costs.append("invented_shared_history")
            if any(m[0][2:] not in user_facts for m in _VISIBLE_ITEM.finditer(txt)):
                costs.append("unseen_item")
            if _VISUAL_JUDGMENT.search(txt) and not _APPEARANCE_HINT_RE.search(user_facts):
                costs.append("unseen_appearance")
            for attr in _VISUAL.finditer(txt):
                term=(attr[1] or attr[0]).rstrip("色")
                if term not in user_facts:
                    costs.append("visual_attribute")
            for role in _PROFESSION.finditer(txt):
                if role[1] not in user_facts:
                    costs.append("profession")
            if _MIND.search(txt):
                costs.append("presumed_feeling")
            if _SELF_PAST_RE.search(txt) and _DISTANT.search(txt):
                costs.append("autobiography")
        features.update(rhythm_costs(message,txt,previous,history,frame))
        if frame.act=="close":
            features["closing_length"]=max(0,len(txt)-12)*.15
        features["unconfirmed_details"]=3*len(costs)
        if index is not None:
            features["corpus_pair"]=-.65*index.score(message,txt)
        row["unconfirmed"]=costs
        row["cost"]=round(sum(features.values()),4)
        if not row["issues"]:
            options.append((row["cost"],row["index"],revision))
    return (min(options,key=lambda x:x[:2])[2] if options else None),trace
