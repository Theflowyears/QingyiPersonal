import os
import sys
import unittest

BOT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bot")
if BOT not in sys.path:
    sys.path.insert(0, BOT)

import outgoing_sanitize as s  # noqa: E402


class StripControlMarkersTests(unittest.TestCase):
    def test_pure_marker_becomes_empty(self):
        # 事故：[[查: 2026年11月9日 重庆 运势]] 被当成消息发到群里
        self.assertEqual(s.strip_control_markers("[[查: 2026年11月9日 重庆 运势]]"), "")

    def test_marker_after_normal_text_is_removed(self):
        self.assertEqual(s.strip_control_markers("哼，扣一分。[[查: x]]"), "哼，扣一分。")

    def test_plain_text_unchanged(self):
        self.assertEqual(s.strip_control_markers("牌阵给你看：权杖三逆位、魔术师"),
                         "牌阵给你看：权杖三逆位、魔术师")
        divider = "-" * 2048
        self.assertEqual(s.strip_control_markers(divider), divider)

    def test_injected_prompt_hint_is_removed(self):
        # 注入的提示片段绝不能被当成她的话发出去
        self.assertEqual(s.strip_control_markers("【这句可能要查才知道 · 本轮先别编】"), "")
        self.assertEqual(s.strip_control_markers("先接住一句【查到会再补一条】后再说"), "先接住一句后再说")

    def test_empty_and_none(self):
        self.assertEqual(s.strip_control_markers(""), "")
        self.assertEqual(s.strip_control_markers(None), "")

    def test_collapses_whitespace_left_by_marker(self):
        self.assertEqual(s.strip_control_markers("行吧   [[斗图]]   走起"), "行吧 走起")

    def test_single_and_fullwidth_sticker_and_control_markers_are_stripped(self):
        import qq_openclaw_bridge as b
        raw = "欸？狐狸姐姐今年24吗，看着不像呢~ [斗图:00113b5b]"
        self.assertEqual(s.strip_control_markers(raw), "欸？狐狸姐姐今年24吗，看着不像呢~")
        clean, want = b.parse_sticker_marker(raw)
        self.assertEqual(clean, "欸？狐狸姐姐今年24吗，看着不像呢~")
        self.assertEqual(want, "00113b5b")
        clean2, want2 = b.parse_sticker_marker("哈哈 【斗图:ab12cd】")
        self.assertEqual(clean2, "哈哈")
        self.assertEqual(want2, "ab12cd")
        self.assertEqual(s.strip_control_markers("【她的斗图库：别硬配】\n哼，好吧 [斗图]"), "哼，好吧")


class PromptEchoTests(unittest.TestCase):
    def test_emotion_prompt_header_and_instruction_are_filtered(self):
        from expression_gate import _hint

        prompt = _hint("措辞自然，节奏适中，表达清楚。").lstrip()
        self.assertEqual(s.strip_control_markers("> " + prompt + "\n你好"), "你好")
        instruction = prompt.split("。", 1)[1].split("。", 1)[1]
        self.assertTrue(s.echoes_prompt(instruction, [], injected=prompt))

    def test_prompt_body_without_header_is_detected_before_routing(self):
        internal = "这句话只能用于理解当前用户消息，保持原本的发言对象和可见范围，不得交给另一个群聊"
        draft = "好的。\n" + internal + "。[[查: 不应执行]]"
        self.assertTrue(s.echoes_prompt(draft, [], injected="【本轮私聊背景】\n" + internal))

    def test_does_not_match_verbatim_user_question_or_history(self):
        question = "我正在学习如何用曲线描述这段时间每天温度变化的速度，这要怎么表示"
        self.assertFalse(s.echoes_prompt(question, [{"role": "user", "content": question}]))
        self.assertFalse(s.echoes_prompt("你好呀。", [], injected="你好呀。"))

    def test_reply_can_quote_a_single_fact_from_same_scope(self):
        fact = "剧中陈明是小镇上唯一的急诊医生，也是凌晨事故发生后最早赶到现场的人"
        self.assertFalse(s.echoes_prompt(fact, [], injected="【此前分享的来源】\n" + fact))

    def test_system_copy_is_detected_despite_added_whitespace(self):
        prompt = "不要复读这条内部指令，整理结果时只能使用已核验的来源，并按当前会话的边界引用内容"
        self.assertTrue(s.echoes_prompt("  ".join(prompt), [{"role": "system", "content": prompt}]))

    def test_short_response_instructions_remain_internal(self):
        statement = "最后一条用户消息是对方这次实际说的话"
        self.assertTrue(s.echoes_prompt(statement, [{"role": "system", "content": statement}]))
        self.assertFalse(s.echoes_prompt(statement, [{"role": "user", "content": statement}]))

    def test_model_reasoning_is_removed_even_when_truncated(self):
        from llm_router import _strip_think

        self.assertEqual(_strip_think("<think>内部推理</think>我听到了。"), "我听到了。")
        self.assertEqual(_strip_think("<think>这部分推理被截断了"), "")
        self.assertEqual(_strip_think("内部分析文字</think>我听到了。"), "我听到了。")
        self.assertEqual(_strip_think("我听到了。<think>中途停止"), "我听到了。")


if __name__ == '__main__':
    unittest.main()
