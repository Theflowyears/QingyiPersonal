"""回归锁：v2 外围真的接进了 ask_openclaw（热路径联调，不联网）。

为什么单独一条
--------------
前面几个模块（life_line / source_envelope / response_guards / question_debt）
各自都有单测，但单测证明不了「它们真的被主链路调用了」。而这一轮改的
`ask_openclaw` 有 1100 行、又是每句话都要走的函数 —— 只在它里面拼错一个变量名，
所有回复就全挂了，而其它测试一条都不会红。

所以这里做一次最小端到端回放：假模型、假环境、真 ask_openclaw。
断言四件事：
    1. 生活线有记录时，注入块出现，且旧的「不许说刚吃过饭」硬规则被替换；
    2. 生活线没记录时，注入块不出现，旧规则仍在（行为完全回到原样）；
    3. 提示侧去重把「刚问过的槽位」提前告诉模型；
    4. 发送前守卫把无据的身体经历删掉，有据的留下。
"""
import asyncio
import os
import shutil
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BOT = os.path.join(ROOT, "bot")
if BOT not in sys.path:
    sys.path.insert(0, BOT)


class BridgeWiring(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="bridge_v2_")
        self._saved = {k: os.environ.get(k) for k in
                       ("DATA_DIR", "PERSONA_DATA_DIR", "QQ_DRY_RUN",
                        "LIFE_LINE_ENABLED", "PERSONA_LIFE_FRAME")}
        os.environ["DATA_DIR"] = os.path.join(self.root, "data")
        os.environ["PERSONA_DATA_DIR"] = os.path.join(self.root, "data", "persona")
        os.environ["QQ_DRY_RUN"] = "1"
        os.makedirs(os.environ["PERSONA_DATA_DIR"], exist_ok=True)

        import qq_openclaw_bridge as bridge
        self.bridge = bridge
        self._orig_call = bridge.call_openclaw
        self.sent_prompts = []

        async def fake_call(messages, **kwargs):
            self.sent_prompts.append(messages)
            return self.reply

        bridge.call_openclaw = fake_call
        self.reply = "在的。"
        self.key = "private:9001"

    def tearDown(self):
        self.bridge.call_openclaw = self._orig_call
        self.bridge.histories.pop(self.key, None)
        for key, value in self._saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        shutil.rmtree(self.root, ignore_errors=True)

    def prompt_text(self):
        if not self.sent_prompts:
            return ""
        messages = self.sent_prompts[-1]
        return "\n".join(str(m.get("content")) for m in messages if isinstance(m, dict))

    async def ask(self, text="在吗"):
        return await self.bridge.ask_openclaw(
            self.key, text, speaker_id="9001", speaker_nick="阿甲")

    # ── 1. 有生活记录 ─────────────────────────
    async def test_life_block_and_rule_switch_on(self):
        import life_line
        life_line.tick()
        await self.ask()
        self.assertNotIn("【关于你自己", self.prompt_text())
        answer = await self.ask("你今天做了什么？")
        prompt = self.prompt_text()
        self.assertTrue(answer)
        self.assertIn("【关于你自己", prompt)
        self.assertIn("按这一轮给出的材料回答自己的近况", prompt)
        self.assertNotIn("你住在香港", prompt)

    # ── 2. 没有生活记录：行为必须回到原样 ─────────
    async def test_without_life_records_behaviour_is_unchanged(self):
        answer = await self.ask()
        prompt = self.prompt_text()
        self.assertTrue(answer)
        self.assertNotIn("你这一天", prompt)
        self.assertIn("玩偶是身份设定", prompt, "没有生活记录时不该改动原有边界")

    # ── 3. 提示侧去重 ──────────────────────────
    async def test_avoid_hint_reaches_the_prompt(self):
        self.bridge.histories[self.key].extend([
            ("user", "觉得有趣"),
            ("assistant", "哼，本鱼发呆当然有趣。"),
            ("user", "这样很有趣"),
            ("assistant", "那你倒是说说，哪儿有趣？"),
        ])
        await self.ask("还是觉得有趣")
        self.assertIn("别换个说法再问一遍", self.prompt_text())

    # ── 4. 守卫：无据删掉，有据留下 ───────────────
    async def test_fabricated_experience_is_stripped_end_to_end(self):
        self.reply = "本鱼刚把袋子从冰箱里拿出来，尝了一口。你吃了吗？"
        answer = await self.ask("在吗")
        self.assertNotIn("尝了一口", answer)
        self.assertIn("你吃了吗", answer)

    async def test_recorded_experience_survives_end_to_end(self):
        import life_line
        import self_model
        self_model.record_event(
            "life_event", session="self:life", source="persona_frame",
            visibility="private",
            payload={"text": "有人带了酸奶进来，分了一点给我，我尝了一口",
                     "beat": "night", "kind": "routine"},
            dedupe="life:wire:night")
        life_line._LIVE_CACHE.clear()
        self.reply = "本鱼尝了一口，还行。"
        answer = await self.ask("你今天做了什么？")
        self.assertIn("尝了一口", answer, "生活线里记过的经历不该被删")


if __name__ == "__main__":
    unittest.main()
