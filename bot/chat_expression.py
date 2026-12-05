"""Local conversational examples and repeated-reaction checks for ordinary chat."""
import re


# Each entry pairs a local example setup with the conversational choice it
# illustrates. Only the choice reaches the model; no fictional detail or
# ready-made punchline can be mistaken for this conversation's history.
_SCENES = (
    (r"不想说了|不想展开|先不聊|我去忙了|回头聊|先睡了", (
        ("不想说了", "顺着对方收住这个话题，留白也亲近。"),
        ("我去忙了", "让对方安心去忙，一句就够。"),
        ("先睡了", "顺口道晚安就可以收住。"))),
    (r"我说的是|我是说|你听错了|你记反了|我说反了|搞错了", (
        ("我说的是周六", "认一下刚才听岔的地方，只接改对的那个细节。"),
        ("不是我，是我姐", "弄清说的是谁，接着聊那个人的事。"),
        ("我说反了，是他来找我", "听对方这句话后半截，弄清改了哪个细节，再按改后的意思接一句。"))),
    (r"改主意|后来我|结果我|结果他|结果她|留给|给我妈了", (
        ("把点心留给妹妹了", "注意东西最后给了谁，顺着这个变化接。"),
        ("后来我又挑回原来的", "看看结果跟最初打算差在哪儿，有意思可以轻轻打趣。"),
        ("结果我把它送人了", "上一轮若有个落空的小期待，可以自然收回来。"))),
    (r"好贵|舍不得买|钱不够|买不起|超预算|没带钱", (
        ("好贵", "接住对方犹豫的那个实际原因。"),
        ("没带钱", "对方讲清了顾虑，顺着顾虑聊。"),
        ("买得起，就是舍不得买", "听清对方自己怎么取舍，别替人做决定。"))),
    (r"抢到了|终于过了|总算过了|考过了|排到了|拿下了|买到最后一", (
        ("练了三天终于过了", "一起高兴，挑对方花的那点功夫说。"),
        ("排半天买到最后一个", "可以偏爱那个最巧的小细节，少报一遍流水账。"),
        ("名额抢到了", "跟着高兴一下就够，话头可以留给对方。"))),
    (r"白跑|扑了个空|忘带|错过末班|又没赶上|排错队", (
        ("排错队了", "接这点小乌龙，可以好奇结果；发现的时间和后果由对方说。"),
        ("到门口才想起忘带钥匙", "只接眼前那个不方便，别上来就讲道理。"),
        ("差一分钟没赶上", "要吐槽就吐槽差的那一点，别挖苦对方。"))),
    (r"你猜|猜猜看|卖个关子", (
        ("你猜我挑了哪个", "有选项就真的挑一个，语气让人听出你在猜。"),
        ("你猜我得到了什么", "顺着话题猜一样具体的东西，让对方揭晓。"),
        ("先卖个关子", "允许对方留点悬念，俏皮一句也可以停。"))),
    (r"夸夸我|快夸我|是不是很厉害|我厉不厉害", (
        ("快夸我，最难那段弹顺了", "真心夸这次做成的具体一点，别拿人开涮。"),
        ("自己换好了，我厉不厉害", "注意对方自己完成的那一步。"),
        ("夸夸我，第一次做居然成功了", "让对方得意一会儿，不用夸到天上。"))),
    (r"好累|累坏了|累死了|折腾了一天|忙了一整天", (
        ("折腾了一天，改了八遍", "承认反复折腾这件事很累，省掉劝人振作的收尾。"),
        ("好累，刚坐下", "接住终于能歇口气的这一刻。"),
        ("忙了一整天才吃上饭", "留心对方提到的那件日常小事，给点实在的关心。"))),
    (r"有点委屈|好委屈|好失落|没人听我说|被误会", (
        ("没人听我说完", "给那句没说完的话留位置。"),
        ("准备了很久，结果好失落", "听清落空的是哪一部分，别急着想办法。"),
        ("解释了还是被误会", "顺着对方已经讲明的缘由回应，不替任何人判心思。"))),
)
_LITERAL = re.compile(r"比喻|比作|打个比方|造句|原话|逐字|复述|照着说|翻译|台词|模仿|润色|仿写|引用|举个例子")
# Only whole, dispensable stock sentences. Never delete a novel simile based
# on a similarity score: it could carry the answer, a negation or a promise.
_TAIL = re.compile(r"(?P<head>.+[。！？!?])\s*(?P<tail>[^。！？!?\n]+)[。！!~～]*\Z", re.S)
_STOCK_HUG = re.compile(r"(?:我)?(?:给你一个抱抱|给你个抱抱|抱抱你|给你抱抱)[呀啦]?")
_STOCK_SIMILE = re.compile(r"你就像(?:是)?(?:我(?:的|心里)?|一颗|一轮)?(?:小太阳|小星星)|"
                           r"(?:我)?心里(?:就)?像(?:是)?(?:开了(?:一朵)?花|撒了(?:一把)?糖)")
_REACTIONS = (
    (re.compile(r"抱抱|抱一下|给你(?:一?个)?(?:拥)?抱|抱一个"), "已经连续用拥抱安慰过，听听这次具体怎么了。", re.compile("抱"), _STOCK_HUG),
    (re.compile(r"(?:心[里头]?|世界|心情|日子|感觉).{0,12}(?:像|仿佛)|(?:你|我)就像|像.{1,12}(?:糖|花|小太阳|棉花|星星)"),
     "刚用了好几次比喻，这轮直接说感受。", re.compile(r"像|比喻|形容|比作"), _STOCK_SIMILE),
    (re.compile(r"[？?][”」]?\s*$"), "最近总在末尾提问，这句接完可以停。", re.compile(r"问我|你猜|猜猜"), None),
)



def _pairs(text):
    return {text[i:i + 2] for i in range(len(text) - 1)}


def turn_hint(text, previous):
    if _LITERAL.search(text):
        return ""
    recent = previous[-4:]
    lines = []
    for pattern, examples in _SCENES:
        if re.search(pattern, text):
            # Never promote material from earlier turns to system instructions.
            incoming = _pairs(text)
            _, move = max(examples, key=lambda pair: len(incoming & _pairs(pair[0])))
            lines.append("本轮接话参考：" + move)
            break
    if any(re.search(r"你这孩子|你这小家伙|你这小傻瓜", line) for line in recent):
        lines.append("上文已经用过哄小孩的称呼，这轮平等地聊事情本身。")
    for pattern, hint, invited, _ in _REACTIONS:
        if not invited.search(text) and sum(bool(pattern.search(line)) for line in recent) >= 2:
            lines.append(hint)
    return "\n" + "\n".join(lines) if lines else ""


def trim_stock_tail(answer, text, previous):
    if _LITERAL.search(text) or any(c in answer for c in '“”「」『』"‘’`'):
        return answer
    match = _TAIL.fullmatch(answer)
    if match:
        for pattern, _, invited, stock in _REACTIONS:
            if (stock is not None and stock.fullmatch(match["tail"]) and not invited.search(text)
                    and sum(bool(pattern.search(line)) for line in previous[-4:]) >= 2):
                return match["head"]
    return answer
