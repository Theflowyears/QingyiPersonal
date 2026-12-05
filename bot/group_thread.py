"""Resolve who is doing what in a bounded, in-room group dialogue window."""

import re
import threading
import zlib

try:
    import group_thread_store as _store
except Exception:
    _store = None

COSPLAY = re.compile(r"出\s*(?:cos(?:play)?|c)(?![a-z])", re.I)

_BASE_ACTIVITIES = (
    "逛漫展", "逛街", "逛展", "出游",
    "约饭", "吃饭", "聚餐", "喝奶茶", "喝咖啡", "吃火锅", "吃烧烤",
    "看电影", "看番", "看演出", "看演唱会",
    "散步", "压马路", "出去玩", "拍照", "拍片", "游场",
    "打本", "开黑", "打游戏", "打肉鸽", "打排位", "上分", "组队", "联机",
    "唱K", "唱歌", "剧本杀", "密室", "桌游",
)
_BASE_ACTIVITY_ALIASES = {"逛漫展": "逛展", "约饭": "吃饭", "开黑": "打游戏", "组队": "打游戏"}
_BASE_SCHEDULE_CUES = (
    "上班", "下班", "加班", "值班", "没空", "请假",
    "上课", "下课", "开会", "散会", "出差", "写作业", "赶稿",
    "忙完", "有事", "在忙", "在路上", "刚起床", "通宵", "倒班",
)
_RESUME_ACTION = {
    "上课": "下课", "还没下课": "下课",
    "开会": "散会",
    "写作业": "写完", "赶稿": "忙完", "忙完": "忙完", "有事": "忙完", "在忙": "忙完", "出差": "回来",
}

ACTIVITY = re.compile("|".join(map(re.escape, sorted(_BASE_ACTIVITIES, key=len, reverse=True))))
_ACTIVITY_ALIASES = dict(_BASE_ACTIVITY_ALIASES)
GROUP_SCHEDULE_CUE = re.compile("(" + "|".join(map(re.escape, _BASE_SCHEDULE_CUES)) + ")")

_DAY = r"(?:今天|今晚|今早|明天|明晚|明早|明儿|周末|下午|早上|上午|中午|晚上|晚点)"
_LEADING_DAY = re.compile(rf"^(?:{_DAY}[\s，,]*)+")
_LEADING_FILLER = re.compile(
    r"^(?:(?:哎呀|哎哟|哈哈+|嘿嘿|诶|欸|嗯|哦|噢|啊|那|那就|对了|话说|要不|要不然|干脆|不如|快|赶紧|顺便|先|就)"
    r"[，,\s!！~～]*)+"
)
_LEADING_AT = re.compile(r"^(?:@\S+\s*)+")
_TRAILING_MEDIA = re.compile(r"(?:\s*\[(?:图片|表情|动画表情)\])+$")

_NAME = r"[\u3400-\u9fffA-Za-z0-9_·]{2,12}"
_NAME_LAZY = r"[\u3400-\u9fffA-Za-z0-9_·]{2,12}?"
_REPLACEMENT = r"(?:改成|换成|改让|改由|换成让)"
_DEFAULT_TAIL_LOOKAHEAD = r"出\s*(?:cos|c)|去?(?:逛|约|吃|看|打|唱|聚|喝|拍|压|游|组|联|散)"
_PROPOSAL_HANDOVER = re.compile(
    rf"^(?:(?P<replacement>{_REPLACEMENT})\s*|(?:那就|就|让|让一下|叫|喊|顺便叫|顺便喊)\s*)?"
    rf"(?P<actor>我|{_NAME_LAZY})\s*(?:(?:{_DAY})[\s，,]*)*(?:来|去|再|就|顺便)?\s*(?:陪|带)\s*"
    rf"(?P<guest>你|他|她|(?:{_NAME_LAZY})?)\s*(?:去(?={_DEFAULT_TAIL_LOOKAHEAD}))?"
    rf"(?=$|\s|[呀啊吧。！!？?~～]|一起|一块|{_DEFAULT_TAIL_LOOKAHEAD})"
)
_PROPOSAL_JOINT = re.compile(
    rf"^(?:(?P<replacement>{_REPLACEMENT})\s*|(?:那就|就|让|叫|喊)\s*)?"
    rf"(?P<actor>我|{_NAME_LAZY})\s*(?:(?:{_DAY})[\s，,]*)*(?:下班(?:后|以后)?|下课(?:后|以后)?|忙完)?\s*(?:再|也|一起)?\s*"
    rf"(?:跟|和|约了?|找)\s*(?P<guest>你|他|她|{_NAME_LAZY})\s*(?:一起|一块|一块儿)?\s*(?:去|来)?"
    rf"(?=$|\s|[呀啊吧。！!？?~～]|{_DEFAULT_TAIL_LOOKAHEAD})"
)

_BASE_NOT_NAMES = {
    "自己", "我们", "你们", "他们", "她们", "大家", "可以", "有人", "和我",
    "一起", "明天", "今天", "今晚", "下班", "下课", "晚上", "顺便", "时候",
}
_QUESTION = re.compile(r"[？?]|(?:吗|么)[呀啊吧。！!~～]*$|^(?:是不是|要不要|能不能|可不可以|行不行)")
_INVITATION = re.compile(r"陪|一起|一块|你也|我也想|来不来|要不要|带上|谁来|有人.*吗")
_BOOKED_PLACE = re.compile(
    r"排(?:在|第)|(?:给你|帮你|为你)留(?:个|一个)?名额|(?:算你|有你的|你也有)名额"
    r"|给你留着|带你一个|算你一个|算上你了|也有你的份")
_SELF_JOIN = re.compile(
    r"(?:我|本[\u3400-\u9fff]{1,3})(?:来|就|也|只能|可以|干脆|要|想|会|跟着)?"
    r"(?:陪|带你|一起|过去|去(?:接|找|逛|出\s*c)|也去)"
    r"|我(?:下班(?:后|了)?|下课(?:后|了)?|忙完|晚点|等会儿|到时)(?:就|再|也|要)?"
    r"(?:(?:跟|和).{1,10})?(?:陪|去|一起|逛)"
    r"|我(?:就|也|想|要)?(?:跟|和)[^，。！？]{1,12}一起(?:去|逛|走|出|[。！!]|$)"
    r"|(?<!你们)(?:咱们|我们)(?:就|也|去|先|再|一起|下班|下课|忙完)"
    r"|带上我|算我一个|给我留个|只剩我|又剩我")
_IMPLICIT_JOIN = re.compile(r"(?:等.{0,16}?)?一起(?:去|走|逛|出\s*c|[。！？!?~～]|$)")
_JOIN_WITHOUT_ROLES = re.compile(
    r"(?:一起去吧|一起走吧|一起逛吧|(?:行|好)[，,！!\s]*那(?:就)?等.{0,14}一起"
    r"|(?:行|好)[，,！!\s]*那(?:就)?一起|那就一起|等[^，。！？]{1,14}下班(?:再|了)?一起)")
_LOGISTICS = re.compile(r"几点(?:碰头|集合|出发|见)|(?:在|去|到).{1,9}(?:集合|碰头|汇合)")
_JOINING = re.compile(r"一起|一块|同行|出\s*cos|能不能来|要不要来|(?:下班|下课|忙完).{0,8}(?:逛|去|吃|打|看)|接着逛|赶得?上|搭子", re.I)
_UNCONFIRMED_OUTCOME = re.compile(
    r"泡汤|逛不成|只能你俩|只能你们|你俩自己玩去|板上钉钉|就这么定了|已经约好了|肯定陪"
    r"|一定会(?:去|陪|来)|保证(?:陪|来|去)")
_SCHEDULE_PRESSURE = re.compile(r"更得去|非去不可|不许上班|不准上班|不许上课|(?:敢|就|干脆)(?:翘|跷|逃)(?:班|课)")
_TOPIC_CHANGE = re.compile(r"换个话题|说个别的|不说这个了|对了[，,]")
_CANCEL = re.compile(r"^(?:我)?(?:算了[，,。！!]*$|不去了|取消吧|不陪|不逛了|改天吧|先不去了)")
_NEGATED = re.compile(r"^(?:没说|不是说|别让|不让|不要让|没打算|哪有让)|陪(?:你|他|她)?(?:不了|不去)")
_TIME_ACK = re.compile(r"不用|不必|不再|没(?:有|得)?|不用去|改休|放假|不忙|忙完|下课|解放")

_INCLUSION = re.compile(
    r"^(?:那|所以)?我呢[?？。!！]*$"
    r"|^(?:(?:能|可以)?带带我|算我一个|有我的份|我也(?:能|可以)?去)吗?[?？。!！~～]*$"
)

_AMBIGUOUS_INVITE_RE = re.compile(r"陪|一起去|等.{1,12}下班一起")
_TIME_UPDATE_OLD_RE = re.compile(r"(?:下班|下课|忙完)(?:后|了)?再|等.{0,10}(?:下班|下课)")
_GROUP_PRONOUN_RE = re.compile(r"你们|他俩|她俩")
_GROUP_PRONOUN_EXT_RE = re.compile(r"你们|他俩|她俩|这俩")
_PEER_WAIT_RE = re.compile(r"陪你")
_LEADING_INVITE_FRAGMENT_RE = re.compile(r"(?:出|走|好|行|去)[呀啊吧。！!~～]*$")
_RESUMABLE_WORK_TAIL_RE = re.compile(r"^(?:下班|下课|忙完|陪)")

_LEXICON_LOCK = threading.Lock()
_LEXICON_CACHE = {"key": None, "updated_at": None, "value": None}


def _pick_fallback(plan: dict, key: str, options: tuple[str, ...]) -> str:
    if len(options) <= 1:
        return options[0]
    seed_parts = [
        *(str(eid) for eid in (plan.get("event_ids") or ())),
        str(plan.get("subject") or ""),
        str(plan.get("beneficiary") or ""),
        str(plan.get("schedule") or ""),
        key,
    ]
    idx = zlib.crc32("|".join(seed_parts).encode("utf-8")) % len(options)
    return options[idx]


def _active_lexicons():
    if _store is not None and hasattr(_store, "load_rules_with_key"):
        rules, rules_key = _store.load_rules_with_key()
    else:
        rules = _store.load_rules() if _store is not None else {}
        rules_key = None
    stamp = float(rules.get("updated_at") or 0.0)
    with _LEXICON_LOCK:
        if (
            _LEXICON_CACHE["value"] is not None
            and _LEXICON_CACHE.get("key") == rules_key
            and _LEXICON_CACHE["updated_at"] == stamp
        ):
            return _LEXICON_CACHE["value"]

    activities = list(_BASE_ACTIVITIES) + list(rules.get("extra_activities") or ())
    act_unique = sorted({a for a in activities if a}, key=len, reverse=True)
    act_pat_str = "|".join(map(re.escape, act_unique))
    act_re = re.compile(act_pat_str)

    aliases = dict(_BASE_ACTIVITY_ALIASES)
    aliases.update(rules.get("activity_aliases") or {})

    cues = list(_BASE_SCHEDULE_CUES) + list(rules.get("extra_schedule_cues") or ())
    cue_unique = sorted({c for c in cues if c}, key=len, reverse=True)
    cue_pat_str = "|".join(map(re.escape, cue_unique))
    cue_re = re.compile("(" + cue_pat_str + ")")

    schedule_re = re.compile(
        rf"^(?:{_DAY}[\s，,]*)?(?:还|又)?"
        r"(?:(?P<negation>不用|不必|不再|没有|没|不)(?:去)?|"
        r"(?:要爽|要先|得去|要|得|在|刚|已经)?(?:先|去)?)"
        rf"(?P<status>{cue_pat_str})"
        r"(?:了|去|呢|啦|啊|吧|呀|咯|呗|[，。！!]|$)"
    )

    after_work_re = re.compile(
        r"^(?:那(?:就)?[，,\s]*)?"
        r"(?:等.{1,10}?)?"
        r"(?:下班|下课|散会|忙完|写完作业|晚点|明天|明晚|周末)"
        r"(?:以后|之后|后|了)?\s*(?:(?:再|就)\s*)?(?:(?:一起|一块)\s*)?(?:去\s*)?"
        rf"(?:(?:{COSPLAY.pattern})\s*)?(?:{act_pat_str}|逛|{COSPLAY.pattern})"
        r"[呀啊吧呗。！？!?~～]*$",
        re.I,
    )

    not_names = set(_BASE_NOT_NAMES) | set(rules.get("extra_not_names") or ())
    alias_overrides = dict(rules.get("alias_overrides") or {})

    tail_lookahead = rf"{_DEFAULT_TAIL_LOOKAHEAD}|去?(?:{act_pat_str})"
    handover_re = re.compile(
        rf"^(?:(?P<replacement>{_REPLACEMENT})\s*|(?:那就|就|让|让一下|叫|喊|顺便叫|顺便喊)\s*)?"
        rf"(?P<actor>我|{_NAME_LAZY})\s*(?:(?:{_DAY})[\s，,]*)*(?:来|去|再|就|顺便)?\s*(?:陪|带)\s*"
        rf"(?P<guest>你|他|她|(?:{_NAME_LAZY})?)\s*(?:去(?={tail_lookahead}))?"
        rf"(?=$|\s|[呀啊吧。！!？?~～]|一起|一块|{tail_lookahead})",
        re.I,
    )
    joint_re = re.compile(
        rf"^(?:(?P<replacement>{_REPLACEMENT})\s*|(?:那就|就|让|叫|喊)\s*)?"
        rf"(?P<actor>我|{_NAME_LAZY})\s*(?:(?:{_DAY})[\s，,]*)*(?:下班(?:后|以后)?|下课(?:后|以后)?|忙完)?\s*(?:再|也|一起)?\s*"
        rf"(?:跟|和|约了?|找)\s*(?P<guest>你|他|她|{_NAME_LAZY})\s*(?:一起|一块|一块儿)?\s*(?:去|来)?"
        rf"(?=$|\s|[呀啊吧。！!？?~～]|{tail_lookahead})",
        re.I,
    )

    val = {
        "activity_re": act_re,
        "activity_aliases": aliases,
        "cue_re": cue_re,
        "schedule_re": schedule_re,
        "after_work_re": after_work_re,
        "handover_re": handover_re,
        "joint_re": joint_re,
        "not_names": not_names,
        "alias_overrides": alias_overrides,
    }
    with _LEXICON_LOCK:
        _LEXICON_CACHE["key"] = rules_key
        _LEXICON_CACHE["updated_at"] = stamp
        _LEXICON_CACHE["value"] = val
    return val


def _spoken(turn):
    return _TRAILING_MEDIA.sub("", turn["text"]).strip()


def _clean_proposal_text(text: str) -> str:
    s = _LEADING_AT.sub("", str(text or "").strip())
    s = _LEADING_FILLER.sub("", s).strip()
    s = _LEADING_DAY.sub("", s).strip()
    return s


def _age(later, earlier):
    return float(later.get("occurred_at") or 0) - float(earlier.get("occurred_at") or 0)


def _addresses(turn, self_id):
    return set(turn["addressee_ids"]) - {"", self_id}


def _identity_index(turns, aliases, self_id, lex=None):
    ids = {}
    display = {}
    disputed = set()
    merged_aliases = dict(aliases or {})
    if lex:
        for name, uid in (lex.get("alias_overrides") or {}).items():
            merged_aliases.setdefault(name, uid)
    for name, uid in merged_aliases.items():
        if name and uid is None:
            disputed.add(name)
        elif name and uid:
            ids.setdefault(name, set()).add(uid)
            display.setdefault(uid, name)
    for turn in turns:
        name, uid = turn["speaker_name"], turn["speaker_id"]
        if name and uid and turn["speaker_role"] == "human":
            ids.setdefault(name, set()).add(uid)
            display.setdefault(uid, name)
    disputed.update(name for name, values in ids.items() if len(values) > 1)
    unique = {name: next(iter(values)) for name, values in ids.items() if name not in disputed}
    display = {uid: name for uid, name in display.items()
               if unique.get(name) == uid and uid != self_id}
    return unique, display, disputed


def _activity(turn, lex=None):
    lex = lex or _active_lexicons()
    text = turn["text"]
    action = lex["activity_re"].search(text)
    if action:
        return lex["activity_aliases"].get(action[0], action[0])
    return "出 C" if COSPLAY.search(text) else ""


def _schedule(turn, companion, companion_id, lex=None):
    lex = lex or _active_lexicons()
    text = _LEADING_AT.sub("", _spoken(turn)).strip()
    text = _LEADING_DAY.sub("", text, count=1).strip()
    if _QUESTION.search(text):
        return None
    if companion and text.startswith(companion):
        text = text[len(companion):].lstrip(" ，,：:")
    elif companion_id and turn["speaker_id"] == companion_id:
        text = text.removeprefix("我").lstrip()
    else:
        return None
    text = _LEADING_DAY.sub("", text, count=1).strip()
    match = lex["schedule_re"].match(text)
    if not match:
        return None
    status = match["status"]
    if status in {"下班", "下课"} and match["negation"] in {"没", "没有"}:
        return "还没" + status, False
    return status, bool(match["negation"])


def _extract_proposal(text: str, lex=None):
    """Extract (replacement, actor, guest, symmetric) from directional or joint invitation text."""
    cleaned = _clean_proposal_text(text)
    if not cleaned or _NEGATED.search(cleaned) or _QUESTION.search(cleaned):
        return None
    handover_re = (lex or {}).get("handover_re") or _PROPOSAL_HANDOVER
    joint_re = (lex or {}).get("joint_re") or _PROPOSAL_JOINT
    m = handover_re.match(cleaned)
    if m:
        return {
            "replacement": m["replacement"] or "",
            "actor": m["actor"] or "",
            "guest": m["guest"] or "",
            "symmetric": False,
        }
    m = joint_re.match(cleaned)
    if m:
        return {
            "replacement": m["replacement"] or "",
            "actor": m["actor"] or "",
            "guest": m["guest"] or "",
            "symmetric": True,
        }
    return None


def _proposal_context(prior, index, anchor, self_id, guest_id, display, lex=None):
    """Follow same-author fragments and use only explicit audience anchors."""
    lex = lex or _active_lexicons()
    targets = _addresses(anchor, self_id)
    audience = anchor if targets else None
    explicit = bool(anchor["addressee_ids"])
    actor = anchor["speaker_id"]
    related_ids = targets | {actor, guest_id}
    related = [row for row in reversed(prior[:index]) if row["speaker_id"] in related_ids
               and not ((targets or guest_id) and _addresses(row, self_id) - related_ids)]
    activity = anchor if _activity(anchor, lex) else next((row for row in related if _activity(row, lex)), None)
    if activity is None:
        return None
    key = _activity(activity, lex)
    if not explicit and activity["speaker_id"] == actor:
        targets = _addresses(activity, self_id)
        audience = activity if targets else None
        if not targets and _PEER_WAIT_RE.search(activity["text"]):
            # @甲：出 / 陪你逛街. A message from another speaker cannot carry this @.
            leading = next((row for row in related
                            if row["speaker_id"] == actor and 0 <= _age(activity, row) <= 12
                            and row["event_id"] != activity["event_id"]
                            and _LEADING_INVITE_FRAGMENT_RE.fullmatch(row["text"].strip())), None)
            if leading:
                targets = _addresses(leading, self_id)
                audience = leading if targets else None
    uid = next(iter(targets)) if len(targets) == 1 else ""
    return activity, key, uid, display.get(uid, ""), audience if uid else None


def _interruption(row, chain, members, self_id, key, name, guest, proposer, explicit_thread, lex=None):
    lex = lex or _active_lexicons()
    if row["speaker_id"] not in members or _addresses(row, self_id) - members:
        return False
    cited = row.get("reply_to_event_id")
    if (cited and cited not in chain) or (row.get("reply_to_message_id") and not cited):
        return False
    text = _spoken(row)
    cancellation = _CANCEL.match(text.removeprefix(name).lstrip(" ，,：:"))
    if cancellation:
        # A cancellation naming another guest is scoped to that guest.
        mentioned = re.match(rf"^(?:我)?不陪(?P<guest>{_NAME}?)(?:了|出|逛|约|吃|看|打|[。！!]|$)",
                             text.removeprefix(name).lstrip(" ，,：:"))
        return not (guest and mentioned and mentioned["guest"] != guest)
    proposal = _extract_proposal(text, lex)
    if proposal:
        return bool(proposal["replacement"]
                    and (cited in chain or (row["speaker_id"] == proposer and _activity(row, lex) == key)))
    if explicit_thread:
        return False
    return bool(_TOPIC_CHANGE.search(text) or _activity(row, lex) not in {"", key, "出 C"})


def _resolve_companion_names(companion, ids, display, speaker_id, lex, self_id, ambiguous):
    name = companion["actor"]
    partner_id = speaker_id if name == "我" else ids.get(name, "")
    if name == "我":
        name = display.get(partner_id, "")
    if not name or name in lex["not_names"] or name in ambiguous or partner_id == self_id:
        return None
    return name, partner_id


def _bind_guest(guest, anchor, ids, display, self_id, lex, ambiguous, prior, index):
    context = _proposal_context(prior, index, anchor, self_id, ids.get(guest, ""), display, lex)
    if not context:
        return None
    activity, key, guest_id, guest_name, audience = context
    if guest not in {"你", "他", "她"}:
        if guest in lex["not_names"] or guest in ambiguous or ids.get(guest) == self_id:
            return None
        guest_id, guest_name = ids.get(guest, ""), guest
        audience = anchor
    elif guest != "你":
        guest_id, guest_name = "", ""
        audience = None
    if anchor["addressee_ids"] and not _addresses(anchor, self_id) and not guest_name:
        return None
    return activity, key, guest_id, guest_name, audience


def resolve_group_thread(turns, current, *, self_id, aliases=None):
    """Return an evidence-bound plan or an empty result when the link is weak."""
    if current["speaker_role"] != "human":
        return {}
    lex = _active_lexicons()
    text = _spoken(current)
    after_work = bool(lex["after_work_re"].fullmatch(text))
    inclusion = bool(_INCLUSION.fullmatch(text))
    has_cue = bool(lex["cue_re"].search(text))
    direct_proposal = _extract_proposal(text, lex) if not (after_work or inclusion or has_cue) else None
    if not (after_work or inclusion or has_cue or direct_proposal):
        return {}

    earlier = [row for row in turns[:-1] if row["speaker_role"] == "human"]
    prior = [row for row in earlier if 0 <= _age(current, row) <= 180]
    ids, display, ambiguous = _identity_index(turns, aliases or {}, self_id, lex)

    if inclusion:
        reference = current["reply_to_event_id"]
        activity = next((row for row in reversed(prior)
                         if _activity(row, lex) and _age(current, row) <= 45
                         and (row["event_id"] == reference if reference else (
                             _INVITATION.search(row["text"])
                             and not (_addresses(row, self_id) - {current["speaker_id"]})))), None)
        return {"kind": "inclusion", "activity": activity, "stance": "observer"} if activity else {}

    if _QUESTION.search(text) and not after_work:
        return {}
    if current["reply_to_message_id"] and not current["reply_to_event_id"]:
        return {}

    # Direct third-party invitation turn (before any schedule excuse has appeared yet).
    if direct_proposal:
        resolved = _resolve_companion_names(
            direct_proposal, ids, display, current["speaker_id"], lex, self_id, ambiguous
        )
        if not resolved:
            return {}
        name, partner_id = resolved
        bound = _bind_guest(
            direct_proposal["guest"], current, ids, display, self_id, lex, ambiguous, turns, len(turns) - 1
        )
        if not bound:
            return {}
        activity, key, guest_id, guest_name, audience = bound
        if not guest_name or guest_id == self_id or partner_id == self_id:
            return {}
        if current["speaker_id"] in {partner_id, guest_id} and len(_addresses(current, self_id) - {partner_id, guest_id}) > 0:
            return {}
        chain = {activity["event_id"], current["event_id"]}
        if audience:
            chain.add(audience["event_id"])
        cosplay = bool(COSPLAY.search(activity["text"]))
        members = {current["speaker_id"], partner_id, guest_id}
        return {
            "kind": "peer_invite",
            "stance": "observer",
            "activity": activity, "activity_name": key, "cosplay": cosplay,
            "anchor": current, "schedule_turn": current, "schedule": "",
            "subject": name, "companion_id": partner_id,
            "beneficiary": guest_name, "beneficiary_id": guest_id,
            "speaker_id": current["speaker_id"], "known_names": tuple(ids),
            "companion_names": tuple(alias for alias, uid in ids.items() if uid == partner_id),
            "beneficiary_names": tuple(alias for alias, uid in ids.items() if uid == guest_id),
            "participant_ids": sorted(uid for uid in members if uid and uid != self_id),
            "event_ids": [row["event_id"] for row in turns if row["event_id"] in chain],
        }

    candidates = {}
    updates = {}
    for index in range(len(prior) - 1, -1, -1):
        anchor = prior[index]
        anchor_text = _spoken(anchor)
        companion = _extract_proposal(anchor_text, lex)
        if not companion:
            continue
        resolved = _resolve_companion_names(
            companion, ids, display, anchor["speaker_id"], lex, self_id, ambiguous
        )
        if not resolved:
            continue
        name, partner_id = resolved
        bound = _bind_guest(
            companion["guest"], anchor, ids, display, self_id, lex, ambiguous, prior, index
        )
        if not bound:
            continue
        activity, key, guest_id, guest_name, audience = bound

        schedule_turn = current
        schedule = None
        if after_work:
            if current["speaker_id"] not in {anchor["speaker_id"], partner_id, guest_id}:
                continue
            for row in reversed(prior[index + 1:]):
                if _age(current, row) > 45:
                    break
                if _addresses(row, self_id) - {anchor["speaker_id"], partner_id, guest_id}:
                    continue
                schedule = _schedule(row, name, partner_id, lex)
                if not schedule and companion.get("symmetric") and guest_name:
                    schedule = _schedule(row, guest_name, guest_id, lex)
                    if schedule:
                        name, partner_id, guest_name, guest_id = guest_name, guest_id, name, partner_id
                if schedule:
                    schedule_turn = row
                    break
            if not schedule or _activity(current, lex) not in {"", key, "出 C"}:
                continue
        else:
            schedule = _schedule(current, name, partner_id, lex)
            if not schedule and companion.get("symmetric") and guest_name:
                schedule = _schedule(current, guest_name, guest_id, lex)
                if schedule:
                    name, partner_id, guest_name, guest_id = guest_name, guest_id, name, partner_id
        if not schedule:
            continue

        chain = {activity["event_id"], anchor["event_id"], schedule_turn["event_id"]}
        if audience:
            chain.add(audience["event_id"])
        members = {anchor["speaker_id"], partner_id, guest_id, schedule_turn["speaker_id"]}
        if current["reply_to_event_id"] and current["reply_to_event_id"] not in chain:
            continue
        if _addresses(current, self_id) - members:
            continue
        if any(_interruption(row, chain, members, self_id, key, name, guest_name, anchor["speaker_id"],
                             bool(current["reply_to_event_id"]), lex)
               for row in prior[index + 1:] if row is not schedule_turn):
            continue
        costume = activity if COSPLAY.search(activity["text"]) else next((
            row for row in reversed(earlier) if guest_id and 0 <= _age(current, row) <= 1800
            and COSPLAY.search(row["text"]) and _activity(row, lex) == key
            and guest_id in _addresses(row, self_id)
        ), None)
        cosplay = costume is not None
        if after_work and COSPLAY.search(text) and not cosplay:
            continue
        identity = (partner_id or name, guest_id or guest_name, key, cosplay)
        status, withdrawn = schedule
        table = updates if withdrawn else candidates
        if identity in table:
            continue
        evidence_ids = chain | {current["event_id"]}
        if costume:
            evidence_ids.add(costume["event_id"])
        table[identity] = {
            "kind": "time_update" if withdrawn else ("reschedule" if after_work else "schedule"),
            "stance": "observer",
            "activity": activity, "activity_name": key, "cosplay": cosplay,
            "anchor": anchor, "schedule_turn": schedule_turn, "schedule": status,
            "subject": name, "companion_id": partner_id,
            "beneficiary": guest_name, "beneficiary_id": guest_id,
            "speaker_id": current["speaker_id"], "known_names": tuple(ids),
            "companion_names": tuple(alias for alias, uid in ids.items() if uid == partner_id),
            "beneficiary_names": tuple(alias for alias, uid in ids.items() if uid == guest_id),
            "participant_ids": sorted(uid for uid in members if uid and uid != self_id),
            "event_ids": [row["event_id"] for row in turns if row["event_id"] in evidence_ids],
        }
        if len(candidates) > 1:
            break
    if len(candidates) + len(updates) > 1:
        statuses = {plan["schedule"] for plan in candidates.values()}
        return {"kind": "ambiguous", "stance": "observer", "speaker_id": current["speaker_id"],
                "schedule": next(iter(statuses)) if len(statuses) == 1 and not updates else ""}
    if candidates:
        return next(iter(candidates.values()))
    return next(iter(updates.values())) if len(updates) == 1 else {}


def conflicts(plan, answer):
    if _SELF_JOIN.search(answer):
        return True
    lex = _active_lexicons()
    act_re = lex["activity_re"]
    act_aliases = lex["activity_aliases"]
    cue_re = lex["cue_re"]

    if plan.get("kind") == "inclusion":
        return bool(_BOOKED_PLACE.search(answer) or not (_JOINING.search(answer) or _activity({"text": answer}, lex)))
    if plan.get("kind") == "ambiguous":
        schedule = plan.get("schedule", "").removeprefix("还没")
        conflicting_status = schedule and any(
            cue[0] not in {schedule, "下班", "下课"} for cue in cue_re.finditer(answer)
        )
        return bool(act_re.search(answer) or COSPLAY.search(answer) or
                    _UNCONFIRMED_OUTCOME.search(answer) or _LOGISTICS.search(answer) or
                    _AMBIGUOUS_INVITE_RE.search(answer) or conflicting_status)
    if plan.get("kind") == "time_update":
        acknowledged = (
            re.search(r"(?:不用|不必|不再|没有|没|不)(?:去)?" + re.escape(plan["schedule"]), answer)
            or (_TIME_ACK.search(answer) and (plan["subject"] in answer or _GROUP_PRONOUN_RE.search(answer)))
        )
        return not acknowledged or bool(_LOGISTICS.search(answer) or _UNCONFIRMED_OUTCOME.search(answer)
                                        or _TIME_UPDATE_OLD_RE.search(answer))

    subject, guest = plan["subject"], plan["beneficiary"]
    # Recognize a participant's verified aliases before checking role order.
    names = {alias: subject for alias in plan.get("companion_names", ()) if alias != subject}
    names.update({alias: guest for alias in plan.get("beneficiary_names", ()) if guest and alias != guest})
    if names:
        alternatives = "|".join(map(re.escape, sorted(names, key=len, reverse=True)))
        answer = re.sub(alternatives, lambda match: names[match[0]], answer)
    activities = {act_aliases.get(hit[0], hit[0]) for hit in act_re.finditer(answer)}
    if activities - {plan["activity_name"]} or (COSPLAY.search(answer) and not plan["cosplay"]):
        return True
    if _UNCONFIRMED_OUTCOME.search(answer) or _SCHEDULE_PRESSURE.search(answer):
        return True
    # A bare “那等某某下班一起” is easily read as the bot accepting an invite.
    if _JOIN_WITHOUT_ROLES.search(answer) and not _GROUP_PRONOUN_RE.search(answer):
        return True
    if _IMPLICIT_JOIN.search(answer) and not (subject in answer or _GROUP_PRONOUN_RE.search(answer)):
        return True
    if guest:
        if _LOGISTICS.search(answer) or re.search(
                re.escape(guest) + r"(?:(?:下班|下课|忙完)(?:后|了)?)?(?:就|再|要|会|去){0,2}陪"
                + re.escape(subject), answer):
            return True
        if not ((subject in answer and guest in answer) or _GROUP_PRONOUN_EXT_RE.search(answer)):
            return True
    for name in plan["known_names"]:
        if name not in {subject, guest} and re.search(re.escape(name) + r"(?:下班|下课|忙完|陪)", answer):
            return True
    if guest and re.search(re.escape(subject) + r"(?:下班|下课|忙完)?(?:就|再|去)?陪(?:我|我们|你逛|你去)", answer):
        return True
    if guest and subject not in answer and re.search(r"(?:下班|下课|忙完)[^，。！？]{0,6}陪" + re.escape(guest), answer):
        return True
    if guest and subject in answer:
        guest_match = re.search(
            re.escape(subject) + rf"[^，。！？]{{0,12}}?陪({_NAME}?)(?:{act_re.pattern}|出|逛|约|看|吃|打|去|[呀啊吧。！!]|$)",
            answer,
        )
        if guest_match and guest_match[1] and guest_match[1] != guest:
            return True
    return not (_JOINING.search(answer) or act_re.search(answer)
                or (subject in answer and cue_re.search(answer)))


def fallback(plan):
    kind = plan["kind"]
    if kind == "inclusion":
        return _pick_fallback(plan, "inclusion", (
            "你也想去呀？那问问他们能不能一起呗。",
            "哟，也想跟着凑热闹呀？快问问他们捎不捎你。",
            "哈哈，那你赶紧问问他们能不能把你加上呗。",
        ))
    if kind == "ambiguous":
        if plan.get("schedule"):
            return _pick_fallback(plan, "ambiguous_sched", (
                "先忙呗，等会儿再聊。",
                "这会儿先顾着手头的事吧。",
                "先各自弄完手头的事，回头再约也不迟。",
            ))
        return _pick_fallback(plan, "ambiguous_open", (
            "你们先把时间对一下呗。",
            "你们几个先把人和时间凑齐再说嘛。",
            "先各自对好安排，别把局凑串了呀。",
        ))
    if kind == "time_update":
        subj, sched = plan["subject"], plan["schedule"]
        return _pick_fallback(plan, "time_update", (
            f"{subj}刚说不用{sched}，那时间你们再对一下呗。",
            f"哦哦，{subj}既然不用{sched}了，那你们自己重新对个时间就行啦。",
            f"既然{subj}不用{sched}，原本卡着的时间你们重新约一下就好咯。",
        ))

    subject, guest = plan["subject"], plan["beneficiary"]
    activity = ("出 C " if plan["cosplay"] and plan["activity_name"] != "出 C" else "") + plan["activity_name"]
    resume = _RESUME_ACTION.get(plan.get("schedule") or "", "下班")

    if kind == "peer_invite":
        return _pick_fallback(plan, "peer_invite", (
            f"好耶，{subject}陪{guest}{activity}，这局听着就很热闹呀！",
            f"哟，这是要让{subject}陪{guest}去{activity}呀，你们玩开心点！",
            f"哈哈，看{subject}和{guest}什么时候把{activity}安排上咯。",
        ))
    if guest and kind == "reschedule":
        return _pick_fallback(plan, "reschedule", (
            f"好耶，{subject}{resume}再陪{guest}{activity}，这安排可以呀！",
            f"{subject}{resume}后再陪{guest}去{activity}，听起来挺稳的呀。",
            f"哈哈，那就看{subject}{resume}以后陪{guest}{activity}啦。",
        ))
    if guest and plan["schedule"] in {"下班", "下课"}:
        return _pick_fallback(plan, "schedule_free", (
            f"{plan['schedule']}啦！看{subject}这会儿想不想陪{guest}{activity}呗。",
            f"既然{subject}刚{plan['schedule']}，刚好看看要不要去陪{guest}{activity}呀。",
        ))
    if guest:
        return _pick_fallback(plan, "schedule_busy", (
            f"哈哈，就看{subject}{resume}赶不赶得上陪{guest}{activity}啦。",
            f"先让{subject}把手头的事忙完呗，{resume}再看能不能陪{guest}{activity}。",
            f"辛苦{subject}啦，忙完{resume}再看看赶不赶得上陪{guest}{activity}吧。",
        ))
    if kind == "reschedule":
        return _pick_fallback(plan, "reschedule_noguest", (
            f"好耶，你们{resume}再{activity}呗。",
            f"哈哈，那就等忙完{resume}你们再一起去{activity}啦。",
        ))
    return _pick_fallback(plan, "schedule_noguest", (
        f"就看{subject}忙完还能不能赶上你们啦。",
        f"先让{subject}把正事忙完，回头看看还赶不赶得上你们这波。",
    ))


def render_support(plan):
    if plan["kind"] == "inclusion":
        return f"用 #{plan['activity']['seq']} 的活动理解「{plan.get('anchor', {}).get('text') or '那我呢'}」。他在问自己能不能参加，让群友自己定。"
    if plan["kind"] == "ambiguous":
        status = f"明确提到的是「{plan['schedule']}」。" if plan.get("schedule") else ""
        return ("群里有几条并行邀约，这句可能接任意一条。" + status
                + "只接当前发言的时间安排，等群友自己确认人物和活动。")
    if plan["kind"] == "time_update":
        return (f"#{plan['schedule_turn']['seq']} 更新了「{plan['subject']}」的安排，"
                f"已明确否定此前的「{plan['schedule']}」。接这条更新，具体时间留给他们自己商量。")
    activity = ("出 C " if plan["cosplay"] and plan["activity_name"] != "出 C" else "") + plan["activity_name"]
    guest = f"「{plan['beneficiary']}」" if plan["beneficiary"] else "前文的人（称呼未确认）"
    if plan["kind"] == "peer_invite":
        update = "当前消息正在提议他俩一起去，还没有后续时间冲突。"
    elif plan["kind"] == "reschedule":
        resume = _RESUME_ACTION.get(plan.get("schedule") or "", "下班")
        update = f"当前发言人提议{resume}再去。"
    else:
        update = f"#{plan['schedule_turn']['seq']} 只说「{plan['subject']}」的{plan['schedule']}安排。"
    return (f"#{plan['activity']['seq']} 的话题是{activity}。#{plan['anchor']['seq']} 提议"
            f"由「{plan['subject']}」陪{guest}。{update}"
            "当前发言人、有安排的人、被陪的人各按原话。你是围观群友，可以短短起哄。"
            "只评论他们的安排；自己不加入、不代答应，也不追问碰头时间。")


def open_schedule(state):
    plan, current = state.get("group_plan") or {}, state["turn"]
    if plan.get("kind") not in {"schedule", "reschedule"} or current["addressee_ids"] or current["reply_to_message_id"]:
        return False
    lex = _active_lexicons()
    members = set(plan["participant_ids"])
    participants = members | {row["speaker_id"] for row in state["turns"]
                              if row["speaker_role"] == "human" and _activity(row, lex) == plan["activity_name"]
                              and 0 <= _age(current, row) <= 180
                              and not (_addresses(row, state["self_id"]) - members)}
    return len(participants) >= 3
