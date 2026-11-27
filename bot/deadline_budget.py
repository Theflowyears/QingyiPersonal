# -*- coding: utf-8 -*-
"""V02 绝对截止预算：2.5 秒是一个 deadline，不是一堆 timeout 相加。

为什么单独一个对象
------------------
现在的计时是分散的：`REPLY_BUDGET_MS` 管一处、模型的 `timeout=120` 管一处、
表达复核 `timeout=12` 管一处，谁也不对「从入站到首条实质内容发出」这个整体负责。
于是仪表上看起来还行，实际每轮都在超。

这个对象把 deadline 变成**一份只能扣减的余额**：
    · 起点是 OneBot 收到消息的 monotonic 时刻，不是进 ask_openclaw 的时刻
      （排队、锁等待也算超时，不能靠晚取起点让自己免责）；
    · 任何子调用只拿 `remaining()`，不重置；
    · 连续消息合并时继承最早那一条的 deadline，不给新消息重新计 2.5 秒。

四项指标分开记，不允许互相顶替（方案 §9.1）：
    T_first_submit     入站 → 首条提交
    T_first_accepted   入站 → 首条得到明确回执（unknown 单列，不算成功）
    T_first_substantive 入站 → 首条**实质内容**（纯等候语不算）
    T_complete         入站 → 本轮全部完成

边界：纯内存对象，不写库、不发消息；恢复与幂等仍归原 outbox。
"""
import time

DEFAULT_FIRST_LIMIT = 2.5
DEFAULT_RESERVE_SEND = 0.4


class DeadlineBudget:
    """一轮的绝对时间预算。"""

    def __init__(self, ingress_mono=None, *, first_limit=DEFAULT_FIRST_LIMIT,
                 reserve_send_s=DEFAULT_RESERVE_SEND, turn_epoch=0):
        self.started_mono = float(ingress_mono if ingress_mono is not None else time.monotonic())
        self.first_limit = float(first_limit)
        self.reserve_send_s = float(reserve_send_s)
        self.turn_epoch = int(turn_epoch or 0)
        self.phase = "before_first"
        self.first_delivery_status = "none"
        self.cancelled = False
        self.marks = {}
        self.violations = []

    # ── 构造 ──
    @classmethod
    def from_ingress(cls, envelope=None, *, first_limit=DEFAULT_FIRST_LIMIT,
                     reserve_send_s=DEFAULT_RESERVE_SEND):
        if isinstance(envelope, dict):
            mono = envelope.get("received_mono")
            epoch = envelope.get("turn_epoch", 0)
        else:
            mono, epoch = envelope, 0
        return cls(mono, first_limit=first_limit, reserve_send_s=reserve_send_s,
                   turn_epoch=epoch)

    # ── 余额 ──
    def elapsed(self, now=None):
        return max(0.0, float(now if now is not None else time.monotonic()) - self.started_mono)

    def remaining(self, now=None):
        return max(0.0, self.first_limit - self.elapsed(now))

    def remaining_for_generation(self, now=None):
        """留给主模型的时间：还要扣掉发送预留，不能算满。"""
        return max(0.0, self.remaining(now) - self.reserve_send_s)

    def expired(self, now=None):
        return self.remaining(now) <= 0.0

    # ── 标记 ──
    def mark(self, phase, now=None, *, status=""):
        """记录一个里程碑的绝对耗时（秒）。`phase` 用 to_dict() 里的四个名字。"""
        at = self.elapsed(now)
        self.marks.setdefault(phase, at)
        if phase == "first_submit":
            self.phase = "after_first"
            self.first_delivery_status = status or "submitted"
        elif phase == "first_accepted":
            self.first_delivery_status = status or "accepted"
        elif phase == "first_unknown":
            # unknown 单列：既不算成功也不算失败，绝不能并进 accepted
            self.first_delivery_status = "unknown"
        return at

    def note_violation(self, reason, now=None):
        """超时/降级要**说出来**，不能沉默吞掉。"""
        item = {"reason": str(reason or "unknown"), "at": self.elapsed(now),
                "phase": self.phase}
        self.violations.append(item)
        return item

    def cancel(self, reason="cancelled"):
        self.cancelled = True
        self.note_violation(reason)

    # ── 输出 ──
    def to_dict(self):
        return {
            "first_limit_s": self.first_limit,
            "reserve_send_s": self.reserve_send_s,
            "turn_epoch": self.turn_epoch,
            "phase": self.phase,
            "first_delivery_status": self.first_delivery_status,
            "cancelled": self.cancelled,
            "t_first_submit_s": self.marks.get("first_submit"),
            "t_first_accepted_s": self.marks.get("first_accepted"),
            "t_first_substantive_s": self.marks.get("first_substantive"),
            "t_complete_s": self.marks.get("complete"),
            "violations": list(self.violations),
        }

    def honest_verdict(self):
        """这一轮到底有没有达标的**诚实**结论。

        只认「首条实质内容被 accepted ≤ first_limit」。纯确认（等候语）不算，
        unknown 不算，没有记录也不算 —— 不能因为没测就默认通过。
        """
        substantive = self.marks.get("first_substantive")
        accepted = self.marks.get("first_accepted")
        if substantive is None:
            return "unmeasured"
        if self.first_delivery_status == "unknown":
            return "unknown"
        if accepted is None:
            return "unmeasured"
        worst = max(substantive, accepted)
        return "pass" if worst <= self.first_limit else "fail"


def merge_ingress(monos):
    """连续消息合并：取**最早**那条的入站时刻，不给新消息重算 2.5 秒。"""
    values = [float(x) for x in (monos or ()) if x is not None]
    return min(values) if values else None
