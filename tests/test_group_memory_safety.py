"""Regression tests for retaining and inspecting group memory evidence."""

from collections import deque
from contextlib import ExitStack
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import AsyncMock, patch

from flask import Flask

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "bot"), str(ROOT / "website")]

import ceylan_dashboard
import group_memory_store as facts
import llm_router
import memory_archive
import qq_openclaw_bridge as bridge


class GroupMemorySafety(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        resources = ExitStack()
        self.addCleanup(resources.close)
        directory = resources.enter_context(tempfile.TemporaryDirectory())
        self.root = Path(directory)
        resources.enter_context(patch.dict(os.environ, {"DATA_DIR": directory}))
        self.group = "940000001"

    def test_archiving_keeps_originals_and_sources(self):
        old = time.time() - 60 * 86400
        originals = {}
        for n in range(9):
            text = "同一份报告的共同前缀" * 9 + str(n)
            event = "group-event-" + str(n)
            ts = old if n < 7 else old - (n - 6) * 86400
            row = facts.add_entry(self.group, "报告", text, ts=ts, source_event_ids=[event])
            originals[row["id"]] = (text, [event])
        pending = facts.add_entry(self.group, "报告", "尚未核对的报告", ts=old,
                                  status="pending_review")
        outcome = facts.compress(self.group, days=14, keep=2)
        self.assertEqual(outcome, {"merged": 0, "archived": 5, "before": 10, "after": 10})
        rows = {row["id"]: row for row in facts.get_entries(self.group)}
        self.assertEqual(originals, {eid: (rows[eid]["text"], rows[eid]["source_event_ids"])
                                     for eid in originals})
        self.assertEqual("active", rows[next(reversed(originals))].get("status", "active"))
        self.assertTrue(memory_archive.archive_stale(group_id=self.group)["ok"])
        self.assertEqual("pending_review", next(row["status"] for row in facts.get_entries(self.group)
                                                if row["id"] == pending["id"]))
        self.assertNotIn("尚未核对的报告", facts.build_context(self.group, "报告", include_archived=True))

    def test_active_limit_preserves_the_old_record(self):
        with patch.object(facts, "MAX_ENTRIES_PER_GROUP", 1):
            first = facts.add_entry(self.group, "期末", "阿甲报名了期末志愿者活动", ts=time.time() - 100)
            facts.add_entry(self.group, "期末", "阿甲确认了期末活动时间")
        rows = facts.get_entries(self.group)
        self.assertEqual(len(rows), 2)
        self.assertEqual((first["id"], "archived"), (rows[0]["id"], rows[0]["status"]))

    async def test_cursor_uses_earliest_batch_and_conflicts_keep_original(self):
        prior = facts.add_entry(self.group, "排练", "阿甲确认每周五排练")
        cache = deque({"seq": seq, "nickname": "阿甲", "text": f"排练消息 {seq}",
                       "event_id": f"event-{seq}"} for seq in range(1, 4))
        responses = ["不是 JSON", json.dumps({
            "new": [{"topic": "排练", "text": "阿甲报名本月演出", "source_seqs": [1, 3]},
                    {"topic": "排练", "text": "阿甲预定下月演出", "source_seqs": [3]}],
            "supersede": [{"id": prior["id"], "text": "阿甲改为每周六排练", "source_seqs": [2]}],
        })]
        with patch.object(bridge, "group_message_cache", {self.group: cache}), \
             patch.object(bridge, "group_memory_last_seq", {}) as cursor, \
             patch.object(bridge, "group_memory_summary", {}), \
             patch.object(bridge, "group_memory_last_update_ts", {}), \
             patch.object(bridge, "save_group_memory_state", return_value=True), \
             patch.object(bridge, "GROUP_MEMORY_RAW_LIMIT", 2), \
             patch.object(llm_router, "get_summary_model", return_value=None), \
             patch.object(bridge, "call_openclaw", AsyncMock(side_effect=responses)):
            self.assertFalse(await bridge.compact_group_memory_once(self.group, force=True))
            self.assertNotIn(self.group, cursor)
            self.assertTrue(await bridge.compact_group_memory_once(self.group, force=True))
            self.assertEqual(cursor[self.group], 2)
        rows = {row["text"]: row for row in facts.get_entries(self.group)}
        self.assertEqual(rows[prior["text"]]["id"], prior["id"])
        self.assertEqual(rows["阿甲报名本月演出"]["source_event_ids"], ["event-1"])
        self.assertEqual(rows["阿甲改为每周六排练"]["source_event_ids"], ["event-2"])
        self.assertEqual(rows["阿甲改为每周六排练"]["status"], "pending_review")
        self.assertEqual(rows["阿甲预定下月演出"]["status"], "pending_review")

    async def test_dashboard_request_preserves_requests_enqueued_during_compaction(self):
        app = Flask(__name__)
        app.secret_key = "group-memory-test"
        ceylan_dashboard.install(app, {})
        client = app.test_client()
        with client.session_transaction() as session:
            session["ceylan_admin"] = True
        url = "/admin/api/bot/memories/rebuild"
        settings = {"key": "group-" + self.group, "kind": "group"}
        first = client.post(url, json=settings).get_json()["id"]
        path = self.root / "memory" / "rebuild_requests.json"
        result = self.root / "memory" / "rebuild_results.json"

        async def compact(group_id, *, force):
            self.assertEqual(group_id, self.group)
            self.assertTrue(force)
            self.assertEqual(client.post(url, json=settings).status_code, 200)
            return True

        with patch.object(bridge, "MEMORY_REQ_FILE", str(path)), \
             patch.object(bridge, "MEMORY_RESP_FILE", str(result)), \
             patch.object(bridge, "compact_group_memory_once", AsyncMock(side_effect=compact)):
            await bridge.process_memory_requests()
        waiting = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(len(waiting), 1)
        self.assertNotIn(first, waiting)
        self.assertTrue(json.loads(result.read_text(encoding="utf-8"))[first]["ok"])

    def test_admin_pages_show_whole_facts_and_prior_versions(self):
        store = self.root / "memory" / "group_facts.json"
        store.parent.mkdir()
        long_fact = "作为归档的完整记录" * 300
        entries = [{"topic": "活动", "text": long_fact, "ts": 0, "status": "archived",
                    "source_event_ids": ["event-a"], "superseded": [{"text": "原定消息"}]}]
        entries.extend({"topic": "活动", "text": f"近况 {n}", "ts": n} for n in range(1, 45))
        store.write_text(json.dumps({"groups": {self.group: {"entries": entries}}}), encoding="utf-8")
        app = Flask(__name__)
        app.secret_key = "group-memory-test"
        ceylan_dashboard.install(app, {})
        client = app.test_client()
        url = f"/admin/api/bot/group-memory/{self.group}"
        self.assertEqual(client.get(url).status_code, 401)
        with client.session_transaction() as session:
            session["ceylan_admin"] = True
        first = client.get(url).get_json()
        self.assertEqual((first["totals"]["facts"], len(first["rows"]), first["pages"]), (45, 40, 2))
        self.assertEqual(client.get(url, query_string={"page": 2}).get_json()["rows"][-1]["text"],
                         long_fact)
        found = client.get(url, query_string={"q": "完整记录"}).get_json()
        self.assertEqual(found["rows"][0]["prior_versions"], ["原定消息"])
        self.assertEqual(found["totals"]["source_linked"], 1)
        with patch.dict(os.environ, {"BLOCKED_GROUP_IDS": self.group}):
            self.assertEqual(client.get(url).status_code, 404)
