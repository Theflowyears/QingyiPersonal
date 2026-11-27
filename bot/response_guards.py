# -*- coding: utf-8 -*-
"""U04 发送前表达守卫：一次修正，不反复重写。

为什么要集中在一处
------------------
现在表达后置链上有好几道各自为政的检查（复读重写、novel 重写、12 秒表达复核、
语义 review），每道都可能再调一次模型。它们的共同问题是：
  · 各自有各的预算 → 一条回复可能被改四五遍，2.5 秒永远不可能达标；
  · 都只看「像不像人话」，没人管「这句话的来源撑不撑得住」。

本模块把三类**能用代码判**的问题收进一道门，共享同一份修正预算：
    1. 归属倒转（utterance_binding）—— 她自己说的，被算到对方头上；
    2. 无据亲历（source_envelope）—— 「我尝了一口」没有任何来源；
    3. 同槽位追问（question_debt）—— 刚刚问过「哪儿有趣」又问一遍。

三条纪律（对应方案 §7.4）
1. **不编**：不为了把话说顺而补事实；删无据分句，不补新分句。
2. **不反转**：整句删，不删否定词 —— 删「不」会把「我没吃过」变成「我吃过」。
3. **不空转**：删完没内容时给一句诚实的短话，绝不用沉默吞掉这一轮，
   也不把「我说不准」演成敷衍。

最后：本模块**只改表达候选**，不写任何事实、不碰账本、不裁决行动。
"""
import re

import question_debt
import reply_policy
import source_envelope as se
import utterance_binding as ub

# 归属倒转时的最小改正：把「怀疑对方」换成「承认是自己的梗」。
# 只在整句被删空时使用，避免把人格语调换成模板。
_ATTRIBUTION_REWRITE = (
    (re.compile(r"差点.{0,2}信了?"), "又拿这个逗你了"),
    (re.compile(r"信你了?"), "又是我说的"),
    (re.compile(r"你骗"), "是我先说的"),
    (re.compile(r"糊弄"), "逗你的"),
    (re.compile(r"栽赃|别赖|赖我"), "是我说的"),
)

_FALLBACK_LINE = reply_policy.UNSUPPORTED_EXPERIENCE
_SENTENCE = re.compile(r"(?<=[。！？!?；;~～\n])")


def _drop_sentence(text, predicate):
    """按句删：predicate(句子) 为真就整句丢。返回 (新文本, 是否删过)。"""
    kept, dropped = [], False
    for piece in _SENTENCE.split(str(text or "")):
        body = piece.strip()
        if not body:
            continue
        if predicate(body):
            dropped = True
            continue
        kept.append(body)
    return "".join(kept).strip(), dropped


def _rewrite_attribution(text):
    """把「怀疑对方」的那半句改成承认自己。找不到就返回 None。"""
    body = str(text or "")
    for pattern, replacement in _ATTRIBUTION_REWRITE:
        if pattern.search(body):
            return pattern.sub(replacement, body)
    return None


def apply(answer, *, user_text="", turns=(), capsule=(), recent_replies=(),
          allow_persona=None, guard_external=False, max_repair=1):
    """对候选回复执行一次守卫。

    参数
        answer          模型刚生成的候选
        user_text       本轮用户原话（判归属用）
        turns           最近的历史 turn 列表（判「谁先说」用）
        capsule         本轮可用来源（source_envelope.support 列表）
        recent_replies  最近的已接受回复文本（判重复追问用）
        guard_external  是否也核外部事实（默认关：只核「她的身体经历」，
                        避免把正常的新闻讨论误删）

    返回 (处理后的文本, report)
        report = {verdict, repair_used, issues[], degradation_reason}
    """
    report = {"verdict": "accept", "repair_used": False, "issues": [],
              "degradation_reason": ""}
    text = str(answer or "")
    if not text.strip() or ub.normalize(text) in ("沉默",):
        return text, report

    budget = int(max_repair)

    # ① 归属倒转：最严重的一类，优先处理（方案 §7.4 第 5 条）
    issue = ub.attribution_issue(user_text, text, turns)
    if issue:
        report["issues"].append(issue)
        if budget > 0:
            rewritten = _rewrite_attribution(text)
            if rewritten and rewritten != text:
                text = rewritten
                report["repair_used"] = True
                budget -= 1
                report["verdict"] = "repair"
            else:
                text, dropped = _drop_sentence(
                    text, lambda s: bool(ub.attribution_issue(user_text, s, turns)))
                if dropped:
                    report["repair_used"] = True
                    budget -= 1
                    report["verdict"] = "repair"

    # ② 无据亲历：删分句，不补内容
    result = se.guard(text, capsule, allow_persona=allow_persona, max_repair=budget)
    if guard_external:
        pass
    else:
        # 只保留「她的身体经历」这一类违规；外部事实留给原表达复核与工具链
        result["hard_violations"] = [v for v in result.get("hard_violations") or ()
                                     if v.get("claim_type") == "embodied_experience"]
        if not result["hard_violations"]:
            result = {"verdict": "accept", "hard_violations": [], "repair_spans": [],
                      "degradation_reason": ""}
        else:
            result["repair_spans"] = [v["span"] for v in result["hard_violations"]]

    if result["verdict"] in ("repair", "degrade"):
        for violation in result["hard_violations"]:
            report["issues"].append({
                "code": violation["code"],
                "claim_type": violation["claim_type"],
                "matched": violation["matched"],
                "reason": violation["reason"],
            })
        if result["repair_spans"] and budget > 0:
            stripped = se.strip_spans(text, result["repair_spans"])
            report["repair_used"] = True
            budget -= 1
            report["verdict"] = "repair"
            text = stripped if stripped else _FALLBACK_LINE
            if not stripped:
                report["degradation_reason"] = "unsupported_experience"
        else:
            report["verdict"] = "degrade"
            report["degradation_reason"] = result.get("degradation_reason") or "unsupported_experience"
            text = _FALLBACK_LINE

    # ③ 同槽位追问：刚问过的别再问
    # 必须**逐句**判：整条回复里可能既有内容又有追问（「…确实有点东西。那你倒是
    # 说说，到底哪儿有趣？」），拿整句去抽槽位会因为前半句的实词把对象污染成
    # 另一个 key，反而判不出重复。
    sentences = [piece.strip() for piece in _SENTENCE.split(text) if piece.strip()]
    blocked = []
    for piece in sentences:
        if not question_debt.extract_question(piece):
            continue
        ok, code, detail = question_debt.may_ask(
            None, piece, recent_replies=recent_replies,
            user_turns_since=question_debt.COOLDOWN_TURNS,
            seconds_since=question_debt.COOLDOWN_SECONDS)
        if not ok:
            blocked.append((piece, code, detail))
    if blocked and budget > 0:
        kept = [piece for piece in sentences
                if piece not in [item[0] for item in blocked]]
        for piece, code, detail in blocked:
            report["issues"].append({"code": code, "detail": detail,
                                     "object": question_debt.extract_question(piece)["object_id"]})
        if kept:
            text = "".join(kept).strip()
            report["repair_used"] = True
            budget -= 1
            report["verdict"] = "repair"
        else:
            # 整条回复就只有这一句重复追问：删掉就什么都不剩。
            # 这时不换成罐头话（那会把「追问」变成「答不上来」），保留原文并把
            # 问题记进 report —— 属于软问题，交给提示层（已不再强制反问）收敛。
            report["verdict"] = "soft"
            for issue in report["issues"]:
                if issue.get("code") == "same_slot_recent":
                    issue["kept"] = True
                    issue["severity"] = "soft"

    if not text.strip():
        text = _FALLBACK_LINE
        report["degradation_reason"] = report["degradation_reason"] or "empty_after_guard"
    return text, report
