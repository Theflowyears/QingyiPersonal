"""Shared bounded command contract —— website 侧的中转壳（单一来源）。

为什么不再保存第二份实现
------------------------
2026-11-17 的线上/本地逐文件哈希比对发现：线上 `website/ceylan_control_core.py`
与本地 `bot/ceylan_control_core.py` 哈希一致（75a45d82…），而本地 website 目录里
躺着的是一份 2026-11-05 的旧副本（3,533 B），缺 8 个已在使用中的参数键：

    reply_chars_report / bubbles_report / report_max_chars
    BILI_AUTO_MAX_PER_DAY / BILI_AUTO_MIN_GAP_HOURS
    CURIOSITY_MAX_PER_DAY / CURIOSITY_SHARE_MAX_PER_DAY
    CURIOSITY_SHARE_MIN_INTERVAL_HOURS

旧版 validate() 对未登记的键是硬拒绝（`参数超出范围：<key>`），而前端
`static/console.js` 的 AD_FIELDS 会整包提交这些键 —— 只要按旧副本部署，
面板「高级设置」保存就会整页返回 400。

根因不是"忘了同步"，而是同一份契约存在两个副本。所以这里改成**按路径加载
bot/ 的实现**，website 侧不再持有第二份实现；将来只改 bot/ 一处，
两边自动一致。

契约本身（动词枚举、区间校验、revision 口径）完全不变，本壳只做转发。
"""
import importlib.util
from pathlib import Path

_BOT_CONTRACT = Path(__file__).resolve().parent.parent / "bot" / "ceylan_control_core.py"

if not _BOT_CONTRACT.is_file():           # 明确失败，不静默降级成空契约
    raise ImportError("control contract not found: %s" % _BOT_CONTRACT)

_spec = importlib.util.spec_from_file_location("_bot_ceylan_control_core", _BOT_CONTRACT)
_module = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_module)

# 与 bot/ceylan_control_core.py 的公开面逐一对应，不多不少。
DEFAULTS = _module.DEFAULTS
RANGES = _module.RANGES
FLOATS = _module.FLOATS
BOOLS = _module.BOOLS
revision = _module.revision
validate = _module.validate

__all__ = ["DEFAULTS", "RANGES", "FLOATS", "BOOLS", "revision", "validate"]

SOURCE_PATH = str(_BOT_CONTRACT)
