"""Conservative ownership checks for explicit colour choices in Mandarin."""
import re
from dataclasses import dataclass

_COLOR = r"深蓝|浅蓝|粉红|天蓝|紫|蓝|红|绿|黄|橙|黑|白|灰"
_ACTOR = r"[我你](?:姐姐|妹妹|妈妈|爸爸|哥哥|弟弟|姐|妹|妈|爸|哥|弟)?"
_PICK = r"(?:选|挑|定)(?:的|了|的是|的是个|的是一条|的是一件)?"
_FORWARD = re.compile(fr"(?P<actor>{_ACTOR})(?P<negative>没(?:有)?|不)?{_PICK}(?:了|的是|的|是)?(?P<color>{_COLOR})色")
_REVERSE = re.compile(fr"(?P<color>{_COLOR})色(?:是|这款是)(?P<actor>{_ACTOR})(?P<negative>没(?:有)?|不)?(?:挑|选|定)的")
_UNCERTAIN = re.compile(r"是不是|可能|打算|如果|假如|还想|记不清|或许|估计|大概|说不定|我猜|猜测|好像|也许|[？?]|吗[吧呀呢]?$")
_QUOTES = re.compile(r"[“”「」『』\x22]")
_ASSERTED_STATE = re.compile(r"^(?:是)?(?P<name>[\u4e00-\u9fff]{2,5}?)(?:还|正|正在|已经)?"
                             r"(?P<state>在睡觉|睡着了?|醒着|醒了|在[纸布]袋里)$")
_SLEEP = {"在睡觉","睡着了","睡着"}
_AWAKE = {"醒着","醒了"}
_STATE_RECALL = re.compile(r"(?:你(?:还)?记得|再说一遍).{0,18}(?:谁|哪只|哪个).{0,10}(?:醒着|醒了|睡觉|睡着|袋里)")
_ASK_AWAKE = re.compile(r"(?:谁|哪只|哪个)(?:还|已经|是)?(?:醒着|醒了)")
_CLAUSE_SPLIT = re.compile(r"[，,。！？!?\n]")
_SENTENCE_RE = re.compile(r"[^。！？!?\n]+[。！？!?]?")
_WAKE_SLEEP_RE = re.compile(r"醒|睡")
_STATE_HINT_TRIGGER = re.compile(r"我说错了|我说的是|我记错了|你(?:还)?记得|哪只|哪个")


def stated_states(turns):
    """Track explicit, named states from the last contiguous exchange."""
    states = {}
    for turn in turns[-4:]:
        if _QUOTES.search(turn) or _UNCERTAIN.search(turn):
            continue
        for clause in _CLAUSE_SPLIT.split(turn):
            found = _ASSERTED_STATE.fullmatch(clause.strip())
            if not found:
                continue
            name,state = found["name"],found["state"]
            if name.startswith(("我们","你们","他们","然后","那个","这个","我说","不是")) or name.endswith(("没","没有","不")):
                continue
            relation = "awake" if state in _SLEEP or state in _AWAKE else "location"
            states[(name,relation)] = state
    return states


def contradicted_state(candidate, states):
    for (name,relation), state in states.items():
        if relation!="awake":
            continue
        opposite = r"醒着|醒了(?!吗)|在旁边偷看|(?:还|正)醒着" if state in _SLEEP else r"在睡觉|睡着了"
        for sentence in _SENTENCE_RE.findall(candidate):
            if _UNCERTAIN.search(sentence) or _QUOTES.search(sentence):
                continue
            claim = re.search(re.escape(name)+r"(?:还|也|准是|肯定|一定)?(?:"+opposite+")",sentence)
            if claim:
                return True
    return False


def inferred_wakefulness(message, candidate, states):
    if not _STATE_RECALL.search(message) or not _WAKE_SLEEP_RE.search(message):
        return False
    for (name,relation), state in states.items():
        if relation != "location" or (name,"awake") in states:
            continue
        subject = re.escape(name)
        certainty = r"(?:肯定|一定|应该|多半|大概|很可能|可能|准)"
        forward = subject + rf"(?:还|也|就|是|{certainty})*(?:醒着|醒了)"
        reverse = rf"(?:醒着|醒了)的(?:{certainty})?(?:就是|是){subject}"
        if re.search(forward + "|" + reverse,candidate):
            return True
        joined = name + state
        inference = r"[,，]\s*(?:那|所以|看来|肯定|一定|就是|可见)(?:肯定|一定)?(?:就)?(?:是)?醒着"
        if re.search(re.escape(joined)+inference,candidate):
            return True
    return False


def unproven_state_tails(message, answer, states):
    """Find removable conclusions attached to a separately grounded location."""
    if not _STATE_RECALL.search(message) or not _WAKE_SLEEP_RE.search(message) or _QUOTES.search(answer):
        return []
    edits = []
    for (name,relation), state in states.items():
        if relation!="location" or (name,"awake") in states:
            continue
        # The location remains intact. Only remove a complete unsupported
        # conclusion, so descriptions joined later in the same clause survive.
        pattern = re.escape(name + state) + (
            r"(?P<tail>[，,]\s*(?:那|所以|看来|可见)(?:肯定|一定)(?:就)?(?:是)?醒着"
            r"(?:的)?[啊啦呀呢]*[。！!])"
        )
        edits.extend(match.span("tail") for match in re.finditer(pattern,answer))
    return sorted(edits)


def state_hint(message, turns):
    if not _STATE_HINT_TRIGGER.search(message):
        return ""
    states = stated_states(turns)
    if not states:
        return ""
    hint = "对方明说过：" + "、".join(name + state for (name,_),state in states.items()) + "。"
    if _STATE_RECALL.search(message):
        hint += "只复述已知状态。只知道在哪儿时，醒没醒还是未知。"
    return hint


def grounded_state_recap(message, answer, states):
    if not states or not _STATE_RECALL.search(message) or _QUOTES.search(answer):
        return ""
    unknown_awake = _ASK_AWAKE.search(message) and not any(state in _AWAKE for state in states.values())
    if not unknown_awake and not inferred_wakefulness(message, answer, states):
        return ""
    return "我只记得" + "，".join(name + state for (name, _), state in states.items()) + "。"


def verified_recall(message, answer, user_turns):
    """Recognise an explicit recap entirely supported by the user's statements."""
    if not _STATE_RECALL.search(message) or _UNCERTAIN.search(answer) or _QUOTES.search(answer):
        return False
    supported = {name + state for (name,_),state in stated_states(user_turns).items()}
    answer = answer.removeprefix("我只记得")
    asserted = {part.strip() for part in _CLAUSE_SPLIT.split(answer) if part.strip()}
    return bool(asserted and asserted.issubset(supported))


@dataclass(frozen=True)
class Choice:
    speaker: str
    color: str
    positive: bool


def choices(text, *, assistant=False):
    for sentence in _SENTENCE_RE.findall(text):
        if _UNCERTAIN.search(sentence) or _QUOTES.search(sentence):
            continue
        matches = sorted([*_FORWARD.finditer(sentence), *_REVERSE.finditer(sentence)],key=lambda m:m.start())
        for match in matches:
            raw=match["actor"]
            person="user" if (raw[0]=="你" if assistant else raw[0]=="我") else "assistant"
            relative=raw[1:].replace("姐姐","姐").replace("妹妹","妹").replace("妈妈","妈").replace("爸爸","爸").replace("哥哥","哥").replace("弟弟","弟")
            yield Choice(person+relative,match["color"],not bool(match["negative"]))


def contradicted_choices(draft,user_turns):
    # Restrict to the latest explicit attribution. Old conversations can
    # involve other items of the same colour or shared shopping decisions.
    active={}
    for turn in reversed(user_turns[-3:]):
        batch=list(choices(turn))
        if batch:
            for claim in batch:
                active[claim.color,claim.speaker]=claim.positive
            break
    conflicts=[]
    for candidate in choices(draft,assistant=True):
        state=active.get((candidate.color,candidate.speaker))
        if state is not None and state!=candidate.positive:
            conflicts.append("negated_choice")
        elif state is None and candidate.positive and any(
                color==candidate.color and positive for (color,_),positive in active.items()):
            conflicts.append("unsupported_chooser")
    return conflicts
