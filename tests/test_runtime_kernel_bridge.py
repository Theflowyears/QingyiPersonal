# -*- coding: utf-8 -*-
"""runtime_kernel_bridge / capability_audit.confirm_release / outward auth 回归测试。"""
import gc
import json
import os
import sqlite3
import sys
import tempfile
import time
import unittest
from contextlib import closing
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
BOT = ROOT / "bot"
if str(BOT) not in sys.path:
    sys.path.insert(0, str(BOT))

import action_proposal as ap
import capability_audit as ca
import ops_channel
import runtime_kernel_bridge as rkb
import self_model as sm


class RuntimeKernelBridgeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="rkb_")
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(gc.collect)
        self.env = mock.patch.dict(
            os.environ,
            {
                "DATA_DIR": self.tmp.name,
                "PERSONA_DATA_DIR": str(Path(self.tmp.name) / "persona"),
                "QQ_DRY_RUN": "1",
            },
        )
        self.env.start()
        self.addCleanup(self.env.stop)

    def test_read_only_helpers_never_create_cognition_db_when_missing(self):
        self.assertEqual([], sm.open_commitments())
        self.assertEqual([], sm.active_goals_ro())
        self.assertEqual("", rkb.working_state_block("private:1001", now=1000.0))
        self.assertFalse((Path(self.tmp.name) / "persona" / "cognition.db").exists())

    def test_working_state_block_projects_commitments_and_excludes_invalidated(self):
        now = 4000000000.0
        cid = sm.add_commitment("1001", "记得把攻略发给主人", due_ts=now + 3600.0, ts=now - 10)
        gid = sm.add_goal("整理周末出门路线", owner_qq="1001", motive="联结", ts=now - 10)
        self.assertTrue(cid)
        self.assertTrue(gid)

        block = rkb.working_state_block("private:1001", now=now)
        self.assertIn("【当前状态】", block)
        self.assertIn("记得把攻略发给主人", block)
        self.assertIn("整理周末出门路线", block)

        # 通过 M05 object_validity_state 将该承诺标为 invalidated，读门必须立即挡下。
        db_path = Path(self.tmp.name) / "persona" / "cognition.db"
        with closing(sqlite3.connect(str(db_path))) as c:
            c.execute(
                "INSERT OR REPLACE INTO object_validity_state"
                "(object_id,status,reasons,remaining_supports,revoked_scopes,epoch,updated) "
                "VALUES(?,?,?,?,?,?,?)",
                (cid, "invalidated", '["retracted"]', "[]", "[]", 0, now),
            )
            c.commit()
        block_after = rkb.working_state_block("private:1001", now=now)
        self.assertNotIn("记得把攻略发给主人", block_after)
        self.assertIn("整理周末出门路线", block_after)

    def test_outward_authorization_gate_and_receipt_confirmation(self):
        now = 4000000000.0
        closed = rkb.outward_gate_status(now=now)
        self.assertFalse(closed["active"])

        ops_channel.set_outward_release_authorization(
            ("private_dm", "signature"),
            by="owner",
            note="unit test",
        )
        opened = rkb.outward_gate_status(now=now)
        self.assertTrue(opened["active"])
        self.assertTrue(opened["per_kind"]["private_dm"]["granted"])
        self.assertFalse(opened["per_kind"]["group_message"]["granted"])

        prop = ap.build(
            "proactive_dm",
            "private_dm",
            motive="联结",
            reason="分享攻略",
            event_ids=["evt_1"],
            topic="荒坂塔",
            topic_qq="1001",
            recipient_qq="1001",
            visibility="private",
            deadline=now + 3600.0,
            budget={"quota_key": "PROACTIVE_DM_MAX_PER_DAY", "max_per_day": 2, "cooldown_seconds": 3600.0},
            success="对方收到",
            failure="回执不明",
            abandon_when="绑定失败",
            decision="act",
        )
        sent = rkb.confirm_outward_receipt(prop, {"retcode": 0}, now=now, friends=["1001"])
        self.assertEqual("sent", sent["results"][0]["result"])
        delivered = rkb.confirm_outward_receipt(
            prop, {"retcode": 0, "delivery_confirmed": True}, now=now, friends=["1001"]
        )
        self.assertEqual("delivered", delivered["results"][0]["result"])

    def test_capability_confirm_release_requires_current_passing_eval(self):
        with self.assertRaises(ValueError):
            ca.confirm_release(by="owner")

        report = ca.evaluate()
        self.assertEqual(0, report["failed"])
        ca.confirm_release(by="owner", note="unit test release")
        caps = ca.status()["capabilities"]
        self.assertTrue(all(row["released"] for row in caps.values()))


if __name__ == "__main__":
    unittest.main()
