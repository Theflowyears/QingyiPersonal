# -*- coding: utf-8 -*-
"""Tests for group_thread_store: traces, annotations, hot-reloadable lexicons, and evaluation."""
import os
from pathlib import Path
import sys
import tempfile
import unittest

BOT = Path(__file__).resolve().parents[1] / "bot"
if str(BOT) not in sys.path:
    sys.path.insert(0, str(BOT))

import conversation_state as cs
import group_thread as gt
import group_thread_store as gts


class GroupThreadStoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        self._old_data = os.environ.get("DATA_DIR")
        os.environ["DATA_DIR"] = self.tmp.name

    def tearDown(self):
        if self._old_data is None:
            os.environ.pop("DATA_DIR", None)
        else:
            os.environ["DATA_DIR"] = self._old_data
        gt._LEXICON_CACHE["key"] = None
        gt._LEXICON_CACHE["updated_at"] = None
        gt._LEXICON_CACHE["value"] = None
        gts._RULES_CACHE["key"] = None
        gts._RULES_CACHE["data"] = None
        gts._invalidate_eval_cache()
        gts._TRACE_APPEND_COUNTS.clear()

    def test_paste_parser_preview_annotate_and_evaluate(self):
        raw = "\n".join([
            "[1] 团长: 让阿芽陪小柚喝奶茶",
            "[2] 阿芽(回#1): 我得加班",
            "[3] 团长: 下班再喝奶茶",
        ])
        preview = gts.preview_dialogue(raw_text=raw, draft="阿芽下班陪小柚喝奶茶挺好的呀！")
        self.assertTrue(preview["ok"])
        self.assertEqual("reschedule", preview["plan"]["kind"])
        self.assertEqual("阿芽", preview["plan"]["subject"])
        self.assertEqual("小柚", preview["plan"]["beneficiary"])
        self.assertEqual("喝奶茶", preview["plan"]["activity_name"])
        self.assertFalse(preview["draft_conflict"])

        ann = gts.save_annotation({
            "title": "下班喝奶茶样本",
            "raw_text": raw,
            "expected": {
                "kind": "reschedule",
                "subject": "阿芽",
                "beneficiary": "小柚",
                "activity_name": "喝奶茶",
                "cosplay": False,
                "schedule": "加班",
            },
            "draft_checks": [
                {"draft": "阿芽下班陪小柚喝奶茶挺好的呀！", "should_conflict": False},
                {"draft": "小柚下班陪阿芽喝奶茶吧。", "should_conflict": True},
            ],
            "ideal_reply": "好耶，阿芽忙完加班再去陪小柚喝奶茶～",
        })
        self.assertEqual(1, len(gts.list_annotations()))

        ev = gts.evaluate_annotations()
        self.assertEqual(1, ev["total"])
        self.assertEqual(1, ev["passed"])
        self.assertEqual(1.0, ev["accuracy"])

        self.assertTrue(gts.delete_annotation(ann["id"]))
        self.assertEqual(0, len(gts.list_annotations()))

    def test_hot_reload_rules_add_custom_activity_and_schedule(self):
        turns, aliases = gts.parse_pasted_dialogue("\n".join([
            "团长: 让阿芽陪小柚撸猫",
            "阿芽: 我还在值守",
        ]))
        before = gts.preview_dialogue(turns=turns, aliases=aliases)
        self.assertEqual({}, before["plan"])

        saved = gts.save_rules({
            "extra_activities": ["撸猫"],
            "extra_schedule_cues": ["值守"],
        })
        self.assertIn("撸猫", saved["extra_activities"])
        self.assertIn("值守", saved["extra_schedule_cues"])

        after = gts.preview_dialogue(turns=turns, aliases=aliases)
        self.assertEqual("schedule", after["plan"]["kind"])
        self.assertEqual("撸猫", after["plan"]["activity_name"])
        self.assertEqual("值守", after["plan"]["schedule"])

    def test_trace_capture_is_bounded_and_reviewable(self):
        rows = [
            {"seq": 1, "event_id": "e1", "message_id": "1", "ts": 100, "user_id": "u1", "nickname": "团长", "text": "阿芽陪小柚打肉鸽", "at_targets": []},
            {"seq": 2, "event_id": "e2", "message_id": "2", "ts": 110, "user_id": "u2", "nickname": "阿芽", "text": "我得上班", "at_targets": []},
        ]
        state = cs.for_group_reply("99", rows, "我得上班", speaker_id="u2", speaker_nick="阿芽", seq=2, aliases={"阿芽": "u2", "小柚": "u3"})
        tid = gts.record_trace(group_id="99", dialogue_state=state, aliases={"阿芽": "u2"}, final_reply="测试回复", guards=["group_plan_conflict"], repaired=True, elapsed_ms=1.2)
        self.assertTrue(tid.startswith("tr_"))
        traces = gts.list_traces(only_flagged=True)
        self.assertEqual(1, len(traces))
        self.assertEqual(tid, traces[0]["id"])
        updated = gts.mark_trace_status(tid, "verified")
        self.assertEqual("verified", updated["review_status"])

    def test_trace_compaction_and_lexicon_delete_invalidation_and_eval_cache(self):
        old_max = gts.MAX_TRACES
        gts.MAX_TRACES = 5
        try:
            rows = [
                {"seq": 1, "event_id": "e1", "message_id": "1", "ts": 100, "user_id": "u1", "nickname": "团长", "text": "阿芽陪小柚喝奶茶", "at_targets": []},
                {"seq": 2, "event_id": "e2", "message_id": "2", "ts": 110, "user_id": "u2", "nickname": "阿芽", "text": "我得上班", "at_targets": []},
            ]
            state = cs.for_group_reply("99", rows, "我得上班", speaker_id="u2", speaker_nick="阿芽", seq=2, aliases={"阿芽": "u2", "小柚": "u3"})
            ids = [
                gts.record_trace(group_id="99", dialogue_state=state, aliases={"阿芽": "u2"}, final_reply=f"r{i}", elapsed_ms=0.5)
                for i in range(10)
            ]
            self.assertTrue(all(tid.startswith("tr_") for tid in ids))
            # Compaction runs at MAX_TRACES appends, capping file lines to <= MAX_TRACES
            raw_lines = [ln for ln in gts._traces_path().read_text(encoding="utf-8").splitlines() if ln.strip()]
            self.assertLessEqual(len(raw_lines), 5)
            extra = gts.record_trace(group_id="99", dialogue_state=state, aliases={"阿芽": "u2"}, final_reply="r10", elapsed_ms=0.5)
            self.assertTrue(extra.startswith("tr_"))
            traces = gts.list_traces(limit=10)
            self.assertEqual(5, len(traces))
            self.assertEqual(extra, traces[0]["id"])
        finally:
            gts.MAX_TRACES = old_max

        # Deleting rules_override.json must immediately invalidate gt._active_lexicons()
        turns, aliases = gts.parse_pasted_dialogue("团长: 让阿芽陪小柚撸猫\n阿芽: 我还在值守")
        gts.save_rules({"extra_activities": ["撸猫"], "extra_schedule_cues": ["值守"]})
        self.assertEqual("schedule", gts.preview_dialogue(turns=turns, aliases=aliases)["plan"]["kind"])
        gts._rules_path().unlink()
        self.assertEqual({}, gts.preview_dialogue(turns=turns, aliases=aliases)["plan"])

        # evaluate_annotations cache hit and invalidation
        gts.save_annotation({
            "title": "缓存验证",
            "raw_text": "[1] 团长: 让阿芽陪小柚喝奶茶\n[2] 阿芽(回#1): 我得上班",
            "expected": {"kind": "schedule", "subject": "阿芽", "beneficiary": "小柚", "activity_name": "喝奶茶", "schedule": "上班", "cosplay": False},
        })
        ev1 = gts.evaluate_annotations()
        self.assertEqual(1, ev1["passed"])
        from unittest.mock import patch
        with patch.object(gts, "_preview_with_state", side_effect=AssertionError("should use eval cache")):
            ev2 = gts.evaluate_annotations()
        self.assertEqual(ev1, ev2)
        gts.save_rules({"extra_activities": ["桌游"]})
        ev3 = gts.evaluate_annotations()
        self.assertEqual(1, ev3["passed"])

    def test_parse_pasted_dialogue_uses_configured_bot_name(self):
        old_disp = os.environ.get("BOT_DISPLAY_NAME")
        os.environ["BOT_DISPLAY_NAME"] = "星野测试号"
        try:
            turns, _ = gts.parse_pasted_dialogue("团长: 嗨\n星野测试号: 在呢")
            self.assertFalse(turns[0]["is_bot"])
            self.assertTrue(turns[1]["is_bot"])
            self.assertEqual("bot", turns[1]["user_id"])
        finally:
            if old_disp is None:
                os.environ.pop("BOT_DISPLAY_NAME", None)
            else:
                os.environ["BOT_DISPLAY_NAME"] = old_disp


if __name__ == "__main__":
    unittest.main()
