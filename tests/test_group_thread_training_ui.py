# -*- coding: utf-8 -*-
"""API, RBAC, CSRF, and UI wiring regression tests for the group-thread training console."""
import json
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WEB = os.path.join(ROOT, "website")

SCRIPT = textwrap.dedent('''
    import json, os, sys
    sys.path.insert(0, os.environ["WEB_DIR"])
    import app

    sys.path.append(os.environ["BOT_DIR"])
    import conversation_state as cs
    import group_thread_store as gts

    admin = app.app.test_client()
    obs = app.app.test_client()
    anon = app.app.test_client()

    assert admin.post("/admin/login", data={"username": os.environ["CEYLAN_ADMIN_USER"], "password": "admin-pass"}).status_code in (200, 302)
    assert obs.post("/admin/login", data={"username": os.environ["CEYLAN_OBSERVER_USER"], "password": "watch-pass"}).status_code in (200, 302)

    cfg = admin.get("/admin/api/bot/effective-config").get_json()
    csrf = cfg["control_csrf"]
    headers = {"X-CSRF-Token": csrf}

    # Seed one flagged trace
    rows = [
        {"seq": 1, "event_id": "e1", "message_id": "1", "ts": 100, "user_id": "u1", "nickname": "团长", "text": "阿芽陪小柚吃火锅", "at_targets": []},
        {"seq": 2, "event_id": "e2", "message_id": "2", "ts": 110, "user_id": "u2", "nickname": "阿芽", "text": "我得上班", "at_targets": []},
    ]
    st = cs.for_group_reply("99", rows, "我得上班", speaker_id="u2", speaker_nick="阿芽", seq=2, aliases={"阿芽": "u2", "小柚": "u3"})
    tid = gts.record_trace(group_id="99", dialogue_state=st, aliases={"阿芽": "u2", "小柚": "u3"},
                           final_reply="测试", guards=["group_plan_conflict"], repaired=True, elapsed_ms=1.1)

    out = {}
    out["anon_overview"] = anon.get("/admin/api/bot/group-thread/overview").status_code
    out["obs_overview"] = obs.get("/admin/api/bot/group-thread/overview").status_code
    out["obs_post_ann"] = obs.post("/admin/api/bot/group-thread/annotations", json={"raw_text": "a: hi"}).status_code
    out["obs_post_rules"] = obs.post("/admin/api/bot/group-thread/rules", json={"extra_activities": ["测试"]}).status_code
    out["no_csrf_ann"] = admin.post("/admin/api/bot/group-thread/annotations", json={"raw_text": "a: hi"}).status_code

    r_prev = admin.post("/admin/api/bot/group-thread/preview", headers=headers, json={
        "raw_text": "[1] 团长: 让阿芽陪小柚吃火锅\\n[2] 阿芽(回#1): 我得加班\\n[3] 团长: 下班再吃火锅",
        "draft": "阿芽下班再去陪小柚吃火锅呀！",
    })
    out["preview_code"] = r_prev.status_code
    out["preview"] = r_prev.get_json()

    r_ann = admin.post("/admin/api/bot/group-thread/annotations", headers=headers, json={
        "title": "火锅下班再约",
        "trace_id": tid,
        "raw_text": "[1] 团长: 让阿芽陪小柚吃火锅\\n[2] 阿芽(回#1): 我得加班\\n[3] 团长: 下班再吃火锅",
        "expected": {"kind": "reschedule", "subject": "阿芽", "beneficiary": "小柚", "activity_name": "吃火锅", "schedule": "加班", "cosplay": False},
        "draft_checks": [
            {"draft": "阿芽下班再去陪小柚吃火锅呀！", "should_conflict": False},
            {"draft": "小柚下班陪阿芽吃火锅吧。", "should_conflict": True},
        ],
    })
    out["ann_code"] = r_ann.status_code
    ann_id = r_ann.get_json()["annotation"]["id"]

    r_eval = admin.post("/admin/api/bot/group-thread/evaluate", headers=headers)
    out["eval"] = r_eval.get_json()

    r_rules = admin.post("/admin/api/bot/group-thread/rules", headers=headers, json={
        "extra_activities": ["拼豆"],
        "extra_schedule_cues": ["值守"],
        "activity_aliases": {"做拼豆": "拼豆"},
        "extra_not_names": ["楼上"],
    })
    out["rules_code"] = r_rules.status_code
    out["rules_preview"] = admin.post("/admin/api/bot/group-thread/preview", headers=headers, json={
        "raw_text": "团长: 阿芽陪小柚做拼豆\\n阿芽: 我在值守",
    }).get_json()

    r_tr = admin.get("/admin/api/bot/group-thread/traces?flagged=1")
    out["traces"] = r_tr.get_json()
    r_tr_mark = admin.post(f"/admin/api/bot/group-thread/traces/{tid}/status", headers=headers, json={"status": "verified"})
    out["trace_mark_code"] = r_tr_mark.status_code

    r_del = admin.delete(f"/admin/api/bot/group-thread/annotations/{ann_id}", headers=headers)
    out["del_code"] = r_del.status_code
    out["overview_after"] = admin.get("/admin/api/bot/group-thread/overview").get_json()
    print(json.dumps(out, ensure_ascii=False))
''')


class GroupThreadTrainingUiTests(unittest.TestCase):
    def test_api_rbac_csrf_and_training_roundtrip(self):
        from werkzeug.security import generate_password_hash
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            env = dict(
                os.environ,
                WEB_DIR=WEB,
                BOT_DIR=os.path.join(ROOT, "bot"),
                PYTHONPATH=WEB,
                WEB_HOST="127.0.0.1",
                DATA_DIR=os.path.join(tmp, "data"),
                QQ_DRY_RUN="1",
                PYTHONUTF8="1",
                PYTHONIOENCODING="utf-8",
                CEYLAN_SECRET_KEY="test-only",
                CEYLAN_ADMIN_USER="boss",
                CEYLAN_ADMIN_HASH=generate_password_hash("admin-pass"),
                CEYLAN_OBSERVER_USER="watcher",
                CEYLAN_OBSERVER_HASH=generate_password_hash("watch-pass"),
                CEYLAN_DB_PATH=os.path.join(tmp, "visitors.db"),
                CEYLAN_TELEMETRY_DB=os.path.join(tmp, "telemetry.db"),
                CEYLAN_CONTROL_DB=os.path.join(tmp, "control.db"),
                CEYLAN_KEYS_DB=os.path.join(tmp, "keys.db"),
                CEYLAN_CLIPBOARD_DB=os.path.join(tmp, "clipboard.db"),
                CEYLAN_CONTROL_DIR=os.path.join(tmp, "control-v4"),
            )
            proc = subprocess.run(
                [sys.executable, "-c", SCRIPT],
                env=env,
                cwd=WEB,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
            )
            self.assertEqual(0, proc.returncode, proc.stderr or proc.stdout)
            data = json.loads(proc.stdout.strip().splitlines()[-1])
            self.assertEqual(401, data["anon_overview"])
            self.assertEqual(200, data["obs_overview"])
            self.assertEqual(403, data["obs_post_ann"])
            self.assertEqual(403, data["obs_post_rules"])
            self.assertEqual(403, data["no_csrf_ann"])

            self.assertEqual(200, data["preview_code"])
            self.assertEqual("reschedule", data["preview"]["plan"]["kind"])
            self.assertFalse(data["preview"]["draft_conflict"])

            self.assertEqual(200, data["ann_code"])
            self.assertEqual(1, data["eval"]["total"])
            self.assertEqual(1, data["eval"]["passed"])
            self.assertEqual(1.0, data["eval"]["accuracy"])

            self.assertEqual(200, data["rules_code"])
            self.assertEqual("拼豆", data["rules_preview"]["plan"]["activity_name"])
            self.assertEqual("值守", data["rules_preview"]["plan"]["schedule"])

            self.assertEqual(1, len(data["traces"]["traces"]))
            self.assertEqual(200, data["trace_mark_code"])
            self.assertEqual(200, data["del_code"])
            self.assertEqual(1, data["overview_after"]["rules_counts"]["extra_activities"])


if __name__ == "__main__":
    unittest.main()
