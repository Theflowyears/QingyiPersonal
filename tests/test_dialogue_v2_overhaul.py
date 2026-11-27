"""Regression tests for Dialogue V2 overhaul (focus grounding, speedups, telemetry)."""
import json
import os
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
BOT = ROOT / "bot"
WEB = ROOT / "website"
if str(BOT) not in sys.path:
    sys.path.insert(0, str(BOT))
if str(WEB) not in sys.path:
    sys.path.append(str(WEB))

import affection             # noqa: E402
import conversation_state    # noqa: E402
import expression_review     # noqa: E402
import memory_runtime        # noqa: E402
import vision_notes          # noqa: E402


class DialogueV2OverhaulTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="dlg_v2_")
        self._old = {
            k: os.environ.get(k)
            for k in ("DATA_DIR", "PERSONA_DATA_DIR", "BOT_QQ")
        }
        os.environ["DATA_DIR"] = self.dir
        os.environ["PERSONA_DATA_DIR"] = os.path.join(self.dir, "persona")
        os.environ["BOT_QQ"] = "3829990001"
        os.makedirs(os.environ["PERSONA_DATA_DIR"], exist_ok=True)

    def tearDown(self):
        for k, v in self._old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_1506_group_replay_prevents_self_insertion(self):
        base_ts = 1795763178.0
        rows = [
            {
                "role": "user",
                "user_id": "1000000001",
                "nick": "一缕炊烟披晚霞",
                "text": "[图片]",
                "image_summary": "照片：胖橘猫/大黄",
                "ts": base_ts,
            },
            {
                "role": "user",
                "user_id": "1000000001",
                "nick": "一缕炊烟披晚霞",
                "text": "好肥的大黄",
                "ts": base_ts + 3,
            },
            {
                "role": "user",
                "user_id": "2000111222",
                "nick": "芝士煎蛋",
                "text": "好肥好肥",
                "ts": base_ts + 17,
            },
            {
                "role": "user",
                "user_id": "2000111222",
                "nick": "芝士煎蛋",
                "text": "帮我摸摸它",
                "ts": base_ts + 20,
            },
        ]
        state = conversation_state.for_group_reply(
            "999000111",
            rows,
            "帮我摸摸它",
            speaker_id="2000111222",
            speaker_nick="芝士煎蛋",
        )
        packed = state.get("turns") or []
        self.assertGreaterEqual(len(packed), 4, packed)
        self.assertTrue(state.get("focus", {}).get("self_insert_risk"), state)
        support = conversation_state.render_support(state)
        self.assertIn("禁止对号入座", support)
        stream = conversation_state.render_dialogue_stream(state, max_turns=16)
        self.assertNotIn("[event=", stream)
        self.assertNotIn(",QQ=", stream)
        self.assertIn("胖橘猫", stream)

    def test_expression_review_suppresses_benign_master_banter(self):
        ctx = {"speaker_id": "1000000001", "is_group": False}
        need_benign, score_benign, _ = expression_review.needs_review(
            "笨蛋主人，本鱼这叫护食！", ctx
        )
        self.assertFalse(need_benign, f"unexpected review triggered: {score_benign}")

        need_sharp, score_sharp, _ = expression_review.needs_review(
            "笨蛋主人，这点小场面就慌成这样？", ctx
        )
        self.assertTrue(need_sharp, f"expected review for sharp sarcasm: {score_sharp}")

    def test_affection_does_not_misfire_on_attack_adjective(self):
        before = affection.get("u_test_1")
        ev = affection.judge_and_bump("u_test_1", "小深攻击性怎么这么强", nick="测试", turn_id="t1")
        after = affection.get("u_test_1")
        if isinstance(ev, dict):
            self.assertNotIn("夸她", str(ev.get("reason") or ""))
        self.assertLessEqual(after, before)

    def test_memory_recall_fast_path_and_vision_short_caption(self):
        seen_calls = []

        def fake_recall(ctx, **kwargs):
            seen_calls.append((ctx, kwargs))
            return {"items": [], "text": ""}

        with patch.object(memory_runtime, "recall", side_effect=fake_recall):
            memory_runtime.recall_for_turn("s1", "今天好困啊", explicit=False)
            memory_runtime.recall_for_turn("s1", "还记得上次那只橘猫吗", explicit=True)

        self.assertEqual(len(seen_calls), 2)
        casual_kw = seen_calls[0][1]
        explicit_kw = seen_calls[1][1]
        self.assertLessEqual(casual_kw.get("candidate_budget", 999), 48)
        self.assertLessEqual(casual_kw.get("max_chars", 9999), 900)
        self.assertGreater(explicit_kw.get("candidate_budget", 0), casual_kw.get("candidate_budget", 0))

        photo_cap = vision_notes.short_caption({
            "kind": "photo",
            "intent": "晒一只胖橘猫趴在阳光里睡觉",
            "raw": "橘猫睡觉",
        })
        self.assertIn("橘猫", photo_cap)
        meme_cap = vision_notes.short_caption({
            "kind": "meme",
            "intent": "无语摊手表情包",
            "raw": "表情包",
        })
        self.assertEqual(meme_cap, "")

    def test_pipeline_telemetry_endpoint(self):
        from flask import Flask
        import ceylan_dashboard

        day_key = time.strftime("%Y-%m-%d", time.gmtime(time.time() + 8 * 3600))
        Path(self.dir, "latency_stats.json").write_text(
            json.dumps({
                day_key: {
                    "n": 6,
                    "sum_s": 16.8,
                    "max_s": 4.1,
                    "over": 0,
                    "stages_avg": {"pre": 0.45, "model": 2.1, "post": 0.25},
                }
            }),
            encoding="utf-8",
        )
        Path(self.dir, "prompt_snapshot.json").write_text(
            json.dumps({
                "group": {"total_chars": 4120, "messages_count": 6, "updated_at": "15:20"},
                "dm": {"total_chars": 3250, "messages_count": 5, "updated_at": "15:21"},
            }),
            encoding="utf-8",
        )
        Path(self.dir, "life_ambient.json").write_text(
            json.dumps({
                "day": day_key,
                "city": "香港",
                "weather": {"summary": "晴朗微风", "temp_c": 24},
            }),
            encoding="utf-8",
        )

        app = Flask(__name__)
        app.config["SECRET_KEY"] = "test-secret"
        ceylan_dashboard.install(app, {})
        client = app.test_client()

        unauth = client.get("/admin/api/bot/pipeline/telemetry")
        self.assertEqual(unauth.status_code, 401)

        with client.session_transaction() as s:
            s["ceylan_admin"] = True
            s["ceylan_role"] = "admin"

        resp = client.get("/admin/api/bot/pipeline/telemetry")
        self.assertEqual(resp.status_code, 200)
        payload = json.loads(resp.get_data(as_text=True))
        self.assertTrue(payload["ok"])
        data = payload["data"]
        self.assertEqual(data["latency"]["n"], 6)
        self.assertAlmostEqual(data["latency"]["avg_s"], 2.8, places=2)
        self.assertEqual(data["prompt"]["group"]["total_chars"], 4120)
        self.assertEqual(data["ambient"]["summary"], "晴朗微风")
        self.assertEqual(data["ambient"]["temp_c"], 24)


if __name__ == "__main__":
    unittest.main()
