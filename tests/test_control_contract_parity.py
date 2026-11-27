"""回归锁：面板「高级设置」提交的每个键，都必须被**上线那份**校验器接受。

为什么单独立一条
----------------
2026-11-17 的云端比对发现：本地 `website/ceylan_control_core.py` 曾是 11-05 的旧副本，
缺 8 个已在用的参数键。旧版 `validate()` 对未登记键硬拒绝，而前端
`static/console.js` 的 `AD_FIELDS` 是整包提交 —— 一旦按旧副本部署，
面板「高级设置」保存会整页 400。

当时 `test_autonomy_limits` 并没有报警，因为它把 `bot` 插在 `sys.path[0]`、
`website` 只是 `append`，`import ceylan_control_core` 命中的永远是 bot 侧那份。
换句话说：**测的是 bot 的契约，发的是 website 的文件。**

所以这条锁只做一件事：明确按**路径**加载 website 侧那个文件，
再拿前端真实提交的键集去校验。它不关心 bot 侧是不是对的（那由别的测试保证）。
"""
import importlib.util
import os
import re
import unittest

TESTS = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(TESTS)
WEB_CONTRACT = os.path.join(REPO, "website", "ceylan_control_core.py")
BOT_CONTRACT = os.path.join(REPO, "bot", "ceylan_control_core.py")
CONSOLE_JS = os.path.join(REPO, "website", "static", "console.js")

# 不进 RANGES/FLOATS/BOOLS 但允许提交的字符串型键（validate 里单独判长度）
FREE_TEXT_KEYS = {"style_note"}


def load_by_path(path, name):
    """按文件路径加载模块，绝不走 sys.path 顺序。"""
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _block(source, marker):
    """取出 `var <marker> = [ ... ];` 的方括号内容；找不到就抛，绝不静默返回空。"""
    start = source.index(marker)
    start = source.index("[", start)
    depth = 0
    for index in range(start, len(source)):
        char = source[index]
        if char == "[":
            depth += 1
        elif char == "]":
            depth -= 1
            if depth == 0:
                return source[start:index + 1]
    raise AssertionError("unbalanced array for %s" % marker)


def console_keys():
    """从 console.js 里取出前端真正会提交的键。

    只解析 AD_FIELDS / AD_BOOLS 两个数组 —— 整文件搜 `['x','y']` 会误抓
    别处的成对字面量（实测会混进 'am'/'gr'/'rd' 这类非设置键）。
    """
    with open(CONSOLE_JS, encoding="utf-8") as handle:
        source = handle.read()
    fields = _block(source, "var AD_FIELDS")
    bools = _block(source, "var AD_BOOLS")
    keys = set(re.findall(r"\[\s*'[^']*'\s*,\s*'([A-Za-z_][A-Za-z0-9_]*)'\s*,", fields))
    keys.update(re.findall(r"\[\s*'[^']*'\s*,\s*'([A-Za-z_][A-Za-z0-9_]*)'\s*\]", bools))
    return keys


class ControlContractParity(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.web = load_by_path(WEB_CONTRACT, "web_control_contract_parity")
        cls.bot = load_by_path(BOT_CONTRACT, "bot_control_contract_parity")
        cls.keys = console_keys()

    def test_console_keys_are_parseable(self):
        """夹具自检：解析不到键说明正则或前端结构变了，不能静默通过。"""
        self.assertGreaterEqual(len(self.keys), 20, "console.js 键集解析异常")
        self.assertIn("reply_chars_report", self.keys)

    def test_every_console_key_is_accepted_by_website_validator(self):
        """核心断言：前端提交的键必须全部被 website 侧校验器认识。"""
        known = set(self.web.RANGES) | set(self.web.FLOATS) | set(self.web.BOOLS)
        known |= FREE_TEXT_KEYS
        missing = sorted(self.keys - known)
        self.assertEqual(
            [], missing,
            "面板会提交但校验器不认识这些键（保存会 400）：%s" % missing)

    def test_every_console_key_passes_validate(self):
        """不仅认识，还得真的能过校验（值落在区间内）。"""
        payload = {}
        for key in sorted(self.keys):
            if key in FREE_TEXT_KEYS:
                payload[key] = "自然一点"
            elif key in self.web.FLOATS:
                low, high = self.web.FLOATS[key]
                payload[key] = round((low + high) / 2.0, 2)
            elif key in self.web.BOOLS:
                payload[key] = True
            else:
                low, high = self.web.RANGES[key]
                payload[key] = int((low + high) // 2)
        data = {"action": "settings", "revision": "0" * 64, "values": payload}
        result = self.web.validate(data)
        self.assertEqual(payload, result["values"])

    def test_website_delegates_to_single_source(self):
        """website 侧不应再持有第二份实现，必须转发到 bot/ 那一份。"""
        self.assertTrue(hasattr(self.web, "SOURCE_PATH"),
                        "website 契约应是从 bot/ 加载的中转壳，而不是独立副本")
        self.assertEqual(
            os.path.normcase(os.path.abspath(self.web.SOURCE_PATH)),
            os.path.normcase(os.path.abspath(BOT_CONTRACT)))

    def test_key_sets_stay_identical(self):
        """中转壳与 bot 原件的键集必须完全一致（防止壳里写死旧表）。"""
        for attr in ("RANGES", "FLOATS", "BOOLS", "DEFAULTS"):
            self.assertEqual(getattr(self.bot, attr), getattr(self.web, attr), attr)


if __name__ == "__main__":
    unittest.main()
