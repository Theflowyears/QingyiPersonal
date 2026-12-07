# -*- coding: utf-8 -*-
"""Tests for unified SQLite memory engine (`memory.db`) & upgraded token indexes."""

import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BOT = os.path.join(ROOT, "bot")
DEPLOY = os.path.join(ROOT, "deploy", "ha")
for p in (BOT, DEPLOY):
    if p not in sys.path:
        sys.path.insert(0, p)


class MemorySqliteContractTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="msql_")
        self.dir = self.tmp.name
        self.env_patch = patch.dict(
            os.environ,
            {
                "DATA_DIR": self.dir,
                "PERSONA_DATA_DIR": os.path.join(self.dir, "persona"),
            },
        )
        self.env_patch.start()

    def tearDown(self):
        try:
            import persona_store as ps
            ps._close_conn()
        except Exception:
            pass
        self.env_patch.stop()
        self.tmp.cleanup()

    def test_ro_path_creates_nothing_on_empty_data_dir(self):
        import memory_sqlite as ms
        import retrieval_objects as ro

        with ms.ro_session():
            data_g, err_g = ms.ro_group_facts(self.dir, candidate_query="测试")
            data_k, err_k = ms.ro_world_knowledge(self.dir, candidate_query="测试")
            data_v, err_v = ms.ro_vision_notes(self.dir, candidate_query="测试")
            self.assertIsNone(data_g)
            self.assertEqual(err_g, "absent")
            self.assertIsNone(data_k)
            self.assertEqual(err_k, "absent")
            self.assertIsNone(data_v)
            self.assertEqual(err_v, "absent")
            self.assertIsNone(ms.ro_session_histories(self.dir))
            self.assertEqual(ms.ro_private_memories(self.dir), {})

        ctx = ro.query_context(
            query_text="测试查询",
            recipient_scope="private:user:100",
            allowed_source_scopes=["private:user:100", "group:100", "public:knowledge"],
        )
        res = ro.fetch_retrieval_items(ctx, candidate_query="测试查询")
        self.assertEqual(res["items"], [])
        self.assertEqual(os.listdir(self.dir), [], "只读路径在空目录创建了文件")

    def test_auto_migration_preserves_originals_and_detects_external_edits(self):
        import custom_memory as cm
        import group_memory_store as gms
        import history_log as hl
        import knowledge_base as kb
        import member_memory as mm
        import memory_sqlite as ms
        import qq_bridge.history as qhist
        import vision_notes as vn

        mem_dir = Path(self.dir) / "memory"
        mem_dir.mkdir(parents=True, exist_ok=True)
        now = time.time()

        (mem_dir / "group_facts.json").write_text(
            json.dumps({
                "groups": {
                    "g1": {
                        "entries": [
                            {"id": "gf1", "topic": "咖啡", "text": "主人清晨喜欢喝手冲黑咖啡", "ts": now, "hits": 1}
                        ],
                        "updated": now,
                    }
                }
            }, ensure_ascii=False),
            encoding="utf-8",
        )
        (mem_dir / "world_knowledge.json").write_text(
            json.dumps({
                "topics": [
                    {
                        "key": "荒坂塔",
                        "title": "赛博朋克2077 荒坂塔",
                        "summary": "荒坂塔是夜之城中心的荒坂公司总部大楼，剧情核心地标。",
                        "ts": now,
                        "source": "bing",
                    }
                ]
            }, ensure_ascii=False),
            encoding="utf-8",
        )
        (mem_dir / "member_profiles.json").write_text(
            json.dumps({"g1": {"1001": {"nick": "白子", "call": "白子", "count": 3}}}, ensure_ascii=False),
            encoding="utf-8",
        )
        (mem_dir / "custom_memory.json").write_text(
            json.dumps({"entries": [{"id": "cm1", "text": "叫主人老板", "ts": now}]}, ensure_ascii=False),
            encoding="utf-8",
        )
        (mem_dir / "vision_notes.json").write_text(
            json.dumps({
                "vn1": {"key": "vn1", "intent": "一只橘猫晒太阳", "mood": "慵懒", "ts": now, "sha": "abc123", "visibility": "group"}
            }, ensure_ascii=False),
            encoding="utf-8",
        )
        (mem_dir / "histories.json").write_text(
            json.dumps({
                "private-user-1001": {
                    "kind": "private",
                    "user_id": "1001",
                    "group_id": None,
                    "turns": [{"role": "user", "content": "你好"}],
                    "updated": now,
                }
            }, ensure_ascii=False),
            encoding="utf-8",
        )
        (mem_dir / "private_memory.json").write_text(
            json.dumps({"private-user-1001": "用户养了一只橘猫"}, ensure_ascii=False),
            encoding="utf-8",
        )
        (mem_dir / "history_log.jsonl").write_text(
            json.dumps({"key": "private-user-1001", "role": "user", "content": "你好", "ts": now}, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )

        report = ms.migrate_all(self.dir)
        self.assertEqual(report["quick_check"], "ok")
        self.assertEqual(report["stores"]["group_facts"], 1)
        self.assertEqual(report["stores"]["world_knowledge"], 1)
        self.assertEqual(report["stores"]["member_profiles"], 1)
        self.assertEqual(report["stores"]["custom_memory"], 1)
        self.assertEqual(report["stores"]["vision_notes"], 1)
        self.assertEqual(report["stores"]["session_histories"], 1)
        self.assertEqual(report["stores"]["private_memories"], 1)
        self.assertEqual(report["stores"]["history_turns"], 1)

        # Originals must stay intact on disk
        self.assertTrue((mem_dir / "group_facts.json").is_file())
        self.assertTrue((mem_dir / "world_knowledge.json").is_file())
        self.assertTrue((mem_dir / "custom_memory.json").is_file())
        self.assertEqual(mm.get("g1", "1001").get("call"), "白子")
        self.assertEqual(len(cm.load()), 1)
        self.assertEqual(kb.get("荒坂塔")["title"], "赛博朋克2077 荒坂塔")
        self.assertIsNotNone(vn.note_by_sha("abc123", scene="group"))
        self.assertGreater(hl.last_ts("private-user-1001"), 0.0)
        qhist.histories.clear()
        qhist.load_histories()
        self.assertIn("private-user-1001", qhist.histories)

        # Simulate external edit to custom_memory.json (new mtime/size)
        time.sleep(0.02)
        (mem_dir / "custom_memory.json").write_text(
            json.dumps({
                "entries": [
                    {"id": "cm1", "text": "叫主人老板", "ts": now},
                    {"id": "cm2", "text": "晚上十点提醒休息", "ts": now + 1},
                ]
            }, ensure_ascii=False),
            encoding="utf-8",
        )
        self.assertEqual(len(cm.load()), 2)
        self.assertEqual(len(gms.get_entries("g1")), 1)

    def test_buried_old_multiterm_accuracy_recall_at_1(self):
        import group_memory_store as gms
        import memory_sqlite as ms
        import persona_store as ps
        import self_model as sm

        t_old = 1_700_000_000.0
        target_ev = sm.record_event(
            "private_message",
            ts=t_old,
            session="private:user:777",
            actor_qq="777",
            visibility="private",
            payload={"text": "主人喜欢清晨喝手冲黑咖啡配可颂"},
            dedupe="target-ev-1",
        )
        self.assertTrue(target_ev)
        target_bel = sm.add_belief(
            "主人喜欢清晨喝手冲黑咖啡配可颂",
            subject_qq="777",
            source="explicit_self_report",
            evidence=[target_ev],
            ts=t_old,
        )
        self.assertTrue(target_bel)

        # Bury old 3-term target under 200 newer single-term ("喜欢") distractors
        for i in range(200):
            ts_i = t_old + 1000 + i
            sm.record_event(
                "private_message",
                ts=ts_i,
                session="private:user:777",
                actor_qq="777",
                visibility="private",
                payload={"text": f"我今天特别喜欢第{i}首轻音乐旋律"},
                dedupe=f"noise-ev-{i}",
            )
            sm.add_belief(
                f"他今天喜欢第{i}首纯音乐",
                subject_qq="777",
                source="explicit_self_report",
                evidence=[target_ev],
                ts=ts_i,
            )

        with sm.ro_session():
            evs = sm.retrieval_events("清晨 手冲 黑咖啡 喜欢", ["private:user:777"], limit=5)
            bels = sm.retrieval_beliefs(limit=5, query="清晨 手冲 黑咖啡 喜欢")
        self.assertEqual(evs[0]["id"], target_ev)
        self.assertEqual(bels[0]["id"], target_bel)

        # Persona store & Group facts buried accuracy
        ps.add("facts", "她以前养过一只三花猫叫橘子，最爱晒太阳打呼噜", ts=t_old)
        for i in range(150):
            ps.add("facts", f"她最近喜欢看第{i}部动漫新番剧集", ts=t_old + 100 + i)
        res_p = ps.search("三花猫 橘子 喜欢 晒太阳", kinds=("facts",), limit=3)
        self.assertTrue(res_p and "三花猫" in res_p[0], res_p)

        with ms.rw_session():
            gms.add_entry("g9", "习惯", "老张每周五晚固定和大家打羽毛球双打", ts=t_old)
            for i in range(150):
                gms.add_entry("g9", "闲聊", f"大家周五大概率聊聊第{i}号奶茶优惠", ts=t_old + 100 + i)
        ctx = gms.build_context("g9", query="老张 周五 打羽毛球 双打", budget=300)
        self.assertIn("打羽毛球", ctx)

    def test_ha_snapshot_backs_up_memory_db(self):
        import custom_memory as cm
        import sync_backup

        src_root = Path(self.dir) / "proj"
        data_root = src_root / "data"
        data_root.mkdir(parents=True, exist_ok=True)
        dest_root = Path(self.dir) / "snap_out"
        with patch.dict(os.environ, {"DATA_DIR": str(data_root)}):
            cm.add("备份验证条目")
        res = sync_backup.stage_snapshot(str(src_root), str(dest_root), napcat_root="")
        self.assertGreaterEqual(res["db_count"], 1)
        self.assertIn("data/memory/memory.db", res["db_hashes"])
        backed = dest_root / "data" / "memory" / "memory.db"
        self.assertTrue(backed.is_file(), "stage_snapshot 未备份 data/memory/memory.db")
        conn = sqlite3.connect(str(backed))
        try:
            cnt = conn.execute("SELECT COUNT(*) FROM custom_memory").fetchone()[0]
        finally:
            conn.close()
        self.assertEqual(cnt, 1)


if __name__ == "__main__":
    unittest.main()
