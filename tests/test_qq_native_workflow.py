"""Receipt, scope and process-restart contracts for the QQ desktop adapter."""

from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from desktop.qq_native.driver import DesktopError, DesktopNotInvoked
from desktop.qq_native.inbox import poll
from desktop.qq_native.linux_vendor import _package_url, cache_package
from desktop.qq_native.workflow import (
    EVENT_FEATURES, PRIVATE_POSTS, STATE_FEATURES, _fingerprint, _init_journal, _lock, load_plan, retire, run,
)
from verify_qq_native import _live_passed


class FixtureDriver:
    def __init__(self):
        self.controls = {"Account": "account-1", "Target": "target-1",
                         "Composer": "", "History": "older", "Result": "older"}
        self.effects = 0
        self.apply_then_disconnect = False
        self.switch_on_submit = False

    def request(self, pid, operation, name, value="", *, guards):
        if self.switch_on_submit and operation == "invoke":
            self.controls["Target"] = "target-2"
        if any(self.controls[key] != required for key, required in guards.items()):
            if operation == "invoke":
                raise DesktopNotInvoked("The account or target could not be verified.")
            raise DesktopError("The account or target could not be verified.")
        if operation == "read":
            return self.controls[name]
        if operation == "write":
            self.controls[name] = value
            return None
        if operation == "invoke":
            self.effects += 1
            if name == "Post":
                self.controls["History"] += "\n" + self.controls["Composer"]
            else:
                self.controls["Result"] = self.controls["Composer"]
            if self.apply_then_disconnect:
                raise DesktopError("The provider disappeared.")
        return None


class SpaceFixture(FixtureDriver):
    def __init__(self, feature="space.publish", *, newest_first=True):
        super().__init__()
        self.feature = feature
        self.newest_first = newest_first
        self.controls.update(Account="80001", Target="80001" if feature == "space.publish" else "post-80011",
                             Owner="80001", Audience="仅自己可见")
        self.displayed_visibility = "仅自己可见"
        self.before_submit = None

    def request(self, pid, operation, name, value="", *, guards):
        if operation != "invoke":
            return super().request(pid, operation, name, value, guards=guards)
        if self.before_submit:
            self.before_submit(self.controls)
        if any(self.controls[key] != expected for key, expected in guards.items()):
            raise DesktopNotInvoked("Guard changed before submission.")
        self.effects += 1
        row = self.displayed_visibility + "\t" + self.controls["Composer"]
        if self.feature == "space.edit":
            self.controls["Result"] = row
        elif self.newest_first:
            self.controls["History"] = row + "\n" + self.controls["History"]
        else:
            self.controls["History"] += "\n" + row
        self.controls["Composer"] = ""
        if self.apply_then_disconnect:
            raise DesktopError("Receipt disconnected after the post was accepted.")


def plan(feature="chat.private", ident="operation-1", expected="新的内容"):
    is_event = feature in EVENT_FEATURES
    document = {
        "version": 1, "operation_id": ident, "feature": feature,
        "account": {"control": "Account", "equals": "account-1"},
        "target": {"control": "Target", "equals": "target-1"},
        "fields": {"Composer": expected}, "submit": "Post" if is_event else "Apply",
        "receipt": "History" if is_event else "Result", "expected": expected,
    }
    if feature in PRIVATE_POSTS:
        document.update(
            account={"control": "Account", "equals": "80001"},
            target={"control": "Target", "equals": "80001" if is_event else "post-80011"},
            audience={"control": "Audience", "equals": "仅自己可见"},
            expected="仅自己可见\t" + expected,
        )
        if is_event:
            document["receipt_order"] = "newest_first"
        else:
            document["owner"] = {"control": "Owner", "equals": "80001"}
    return document


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.state = Path(folder.name) / "journal.sqlite3"
        self.driver = FixtureDriver()

    def apply(self, document):
        return run(self.driver, 800, document, apply=True, state=self.state)

    def test_all_command_families_use_verified_readback(self):
        for index, feature in enumerate(sorted((EVENT_FEATURES | STATE_FEATURES) - PRIVATE_POSTS)):
            self.assertEqual("verified", self.apply(plan(feature, f"job-{index}"))["status"], feature)
        for feature in ("chat.read", "space.read"):
            query = {k: v for k, v in plan().items() if k in {"version", "account", "target", "receipt"}}
            query["feature"] = feature
            self.assertIn("新的内容", run(self.driver, 800, query)["value"], feature)

    def test_default_is_read_only_and_does_not_create_journal(self):
        self.assertEqual("scope_verified", run(self.driver, 800, plan(), state=self.state)["status"])
        self.assertEqual(0, self.driver.effects)
        self.assertEqual("", self.driver.controls["Composer"])
        self.assertFalse(self.state.exists())

    def test_readback_skips_old_messages_and_replay_never_posts_again(self):
        request = plan()
        self.driver.controls["History"] = request["expected"] + "\nolder"
        self.assertEqual("verified", self.apply(request)["status"])
        replay = self.apply(request)
        self.assertTrue(replay["replay"])
        self.assertFalse(replay["submit_attempted"])
        self.assertEqual(1, self.driver.effects)

    def test_target_switch_between_prepare_and_submit_is_blocked(self):
        self.driver.switch_on_submit = True
        result = self.apply(plan())
        self.assertEqual("not_submitted", result["status"])
        self.assertEqual("submit_preflight_rejected", result["reason"])
        self.assertEqual(0, self.driver.effects)
        self.driver.switch_on_submit = False
        self.driver.controls["Target"] = "target-1"
        self.assertEqual("verified", self.apply(plan())["status"])
        self.assertEqual(1, self.driver.effects)

    def test_failed_preparation_cannot_claim_a_later_matching_history_entry(self):
        request = plan()
        driver_request = self.driver.request

        def reject_write(pid, operation, *args, **kwargs):
            if operation == "write":
                raise DesktopError("The editor is temporarily unavailable.")
            return driver_request(pid, operation, *args, **kwargs)

        with patch.object(self.driver, "request", side_effect=reject_write):
            result = self.apply(request)
        self.assertEqual("not_submitted", result["status"])
        self.assertEqual(0, self.driver.effects)
        self.driver.controls["History"] += "\n" + request["expected"]
        result = self.apply(request)
        self.assertEqual("unknown", result["status"])
        self.assertEqual("preflight_receipt_changed", result["reason"])
        self.assertFalse(result["submit_attempted"])
        self.assertEqual(0, self.driver.effects)

    def test_preflight_retry_accepts_only_a_preserved_history_without_matching_receipt(self):
        self.driver.switch_on_submit = True
        self.assertEqual("submit_preflight_rejected", self.apply(plan())["reason"])
        self.driver.switch_on_submit = False
        self.driver.controls["Target"] = "target-1"
        self.driver.controls["History"] = "rewritten history"
        self.assertEqual("preflight_receipt_changed", self.apply(plan())["reason"])
        self.assertEqual(0, self.driver.effects)
        self.driver.controls["History"] = "older\nunrelated entry"
        self.assertTrue(_live_passed(self.apply(plan())))
        self.assertEqual(1, self.driver.effects)

    def test_pending_scope_blocks_new_ids_until_the_receipt_is_reconciled(self):
        first = plan()
        other = plan(ident="another-job")
        self.driver.apply_then_disconnect = True
        self.assertEqual("unknown", self.apply(first)["status"])
        result = self.apply(other)
        self.assertEqual("pending_in_scope", result["reason"])
        self.assertEqual(1, self.driver.effects)
        history = self.driver.controls["History"]

        wrong_view = dict(other, target={"control": "Target", "equals": "target-2"})
        self.driver.apply_then_disconnect = False
        self.driver.controls["Target"] = "target-2"
        self.assertTrue(_live_passed(self.apply(wrong_view)))
        self.driver.controls["Target"] = "target-1"
        self.driver.controls["History"] = history
        result = self.apply(first)
        self.assertEqual("receipt_observed", result["evidence"])
        self.assertTrue(result["replay"])
        self.assertFalse(_live_passed(result))
        self.assertTrue(_live_passed(self.apply(dict(other, operation_id="third-job"))))
        self.assertEqual(3, self.driver.effects)

    def test_legacy_journal_preserves_history_without_promoting_an_unknown_action(self):
        old = "older"
        request = plan()
        confirmed = dict(request, operation_id="verified-legacy")
        with closing(sqlite3.connect(self.state)) as db, db:
            db.execute("""CREATE TABLE action (id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL,
                verified INTEGER NOT NULL, baseline_length INTEGER NOT NULL, baseline_digest TEXT NOT NULL)""")
            for document, verified in ((request, 0), (confirmed, 1)):
                fingerprint = hashlib.sha256(json.dumps(document, ensure_ascii=True, sort_keys=True).encode()).hexdigest()
                db.execute("INSERT INTO action VALUES (?, ?, ?, ?, ?)",
                           (document["operation_id"], fingerprint, verified, len(old), hashlib.sha256(old.encode()).hexdigest()))
        self.driver.controls["History"] = old + "\n" + request["expected"]
        uncertain = self.apply(request)
        self.assertEqual("unknown", uncertain["status"])
        self.assertEqual("submission_stage_unrecorded", uncertain["reason"])
        historical = self.apply(confirmed)
        self.assertEqual("legacy", historical["evidence"])
        self.assertFalse(_live_passed(historical))
        self.assertEqual(0, self.driver.effects)

    def test_retirement_releases_scope_and_never_reuses_the_uncertain_id(self):
        request = plan()
        self.driver.apply_then_disconnect = True
        self.assertEqual("unknown", self.apply(request)["status"])
        with self.assertRaisesRegex(ValueError, "does not match"):
            retire(dict(request, expected="different"), self.state)
        self.assertEqual("outcome_unknown", retire(request, self.state)["evidence"])
        self.assertEqual("retired", retire(request, self.state)["status"])
        self.assertEqual("retired_without_receipt", self.apply(request)["reason"])
        self.driver.apply_then_disconnect = False
        self.assertTrue(_live_passed(self.apply(dict(request, operation_id="new-intent"))))
        self.assertEqual(2, self.driver.effects)

    def test_failed_ack_reconciles_with_new_process_id_while_preserving_one_effect(self):
        self.driver = SpaceFixture()
        self.driver.apply_then_disconnect = True
        request = plan("space.publish")
        self.assertEqual("unknown", self.apply(request)["status"])
        self.assertEqual("verified", run(self.driver, 801, request, apply=True, state=self.state)["status"])
        self.assertEqual(1, self.driver.effects)

    def test_private_space_edit_verifies_its_own_receipt(self):
        self.driver = SpaceFixture("space.edit")
        request = plan("space.edit")
        self.assertTrue(_live_passed(self.apply(request)))
        self.assertEqual("仅自己可见\t新的内容", self.driver.controls["Result"])
        self.assertTrue(self.apply(request)["replay"])
        self.assertEqual(1, self.driver.effects)

    def test_space_plan_requires_self_owned_scope_and_a_matching_private_receipt(self):
        self.driver = SpaceFixture()
        request = plan("space.publish")
        for changes in ({"audience": {"control": "Audience", "equals": "公开"}},
                        {"audience": {"control": "仅自己可见", "equals": "仅自己可见"}},
                        {"target": {"control": "Target", "equals": "80002"}},
                        {"expected": "仅自己可见\t其他内容"},
                        {"audience": {"control": "name:Target", "equals": "仅自己可见"}}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.apply({**request, **changes})
        self.assertFalse(self.state.exists())

    def test_public_audience_and_existing_draft_are_left_alone(self):
        self.driver = SpaceFixture()
        request = plan("space.publish")
        self.driver.controls.update(Audience="公开", Composer="旧草稿")
        self.assertEqual("preparation_unverified", self.apply(request)["reason"])
        self.driver.controls["Audience"] = "仅自己可见"
        self.assertEqual("preparation_unverified", self.apply(request)["reason"])
        self.assertEqual("旧草稿", self.driver.controls["Composer"])
        self.assertEqual(0, self.driver.effects)

    def test_audience_change_after_draft_preparation_prevents_submission(self):
        self.driver = SpaceFixture()
        self.driver.before_submit = lambda controls: controls.update(Audience="好友可见")
        self.assertEqual("submit_preflight_rejected", self.apply(plan("space.publish"))["reason"])
        self.assertEqual(0, self.driver.effects)

    def test_same_post_text_without_its_private_badge_is_not_a_receipt(self):
        self.driver = SpaceFixture()
        self.driver.displayed_visibility = "好友可见"
        self.driver.controls["History"] = "仅自己可见\t其他内容"
        request = plan("space.publish")
        with patch("desktop.qq_native.workflow.time.monotonic", side_effect=[0, 3]):
            self.assertEqual("receipt_not_observed", self.apply(request)["reason"])
        self.assertEqual("unknown", self.apply(request)["status"])
        self.assertEqual(1, self.driver.effects)

    def test_legacy_space_plan_can_retire_but_cannot_replay_without_privacy_proof(self):
        legacy = dict(plan(), feature="space.publish")
        with closing(sqlite3.connect(self.state)) as db, db:
            _init_journal(db)
            db.execute("INSERT INTO action VALUES (?, ?, 0, 0, '', 'armed', 'scope')",
                       (legacy["operation_id"], _fingerprint(legacy)))
        with self.assertRaises(ValueError):
            self.apply(legacy)
        self.assertEqual("outcome_unknown", retire(legacy, self.state)["evidence"])
        self.assertEqual(0, self.driver.effects)

    def test_existing_state_is_satisfied_without_submitting(self):
        request = plan("profile.signature")
        self.driver.controls["Result"] = request["expected"]
        satisfied = self.apply(request)
        self.assertFalse(satisfied["submit_attempted"])
        self.assertEqual("already_satisfied", satisfied["evidence"])
        self.assertFalse(_live_passed(satisfied))
        self.assertEqual(0, self.driver.effects)

    def test_existing_operation_cannot_be_reused_for_different_intent(self):
        self.apply(plan())
        with self.assertRaisesRegex(ValueError, "different plan"):
            self.apply(plan(expected="different"))
        self.assertEqual(1, self.driver.effects)

    def test_unknown_without_readback_is_never_repeated(self):
        request = plan()
        original = self.driver.request
        with patch.object(self.driver, "request", side_effect=lambda pid, op, *a, **kw:
                          None if op == "invoke" else original(pid, op, *a, **kw)):
            with patch("desktop.qq_native.workflow.time.monotonic", side_effect=[0, 3]):
                self.assertEqual("unknown", self.apply(request)["status"])
        self.assertEqual("unknown", self.apply(request)["status"])
        self.assertEqual(0, self.driver.effects)

    def test_journal_has_no_recipient_or_chat_text(self):
        self.apply(plan())
        with closing(sqlite3.connect(self.state)) as db:
            row = db.execute("SELECT * FROM action").fetchone()
        self.assertNotIn("新的内容", repr(row))
        self.assertNotIn("target-1", repr(row))

    def test_competing_workflows_must_take_the_same_journal_lock(self):
        with _lock(self.state):
            with self.assertRaises(DesktopError):
                self.apply(plan())

    def test_duplicate_plan_keys_are_rejected(self):
        path = self.state.with_suffix(".json")
        path.write_text('{"version": 1, "version": 1}', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "repeats"):
            load_plan(path)

    def test_replayed_inbox_checkpoint_is_deterministic_and_identical_text_can_arrive_twice(self):
        view = {k: v for k, v in plan().items() if k in {"version", "account", "target", "receipt"}}
        view["feature"] = "chat.read"
        start = poll(self.driver, 800, view)
        self.assertEqual("anchored", start["status"])
        self.assertEqual([], start["events"])
        self.driver.controls["History"] += "\nsame\nsame"
        arrived = poll(self.driver, 800, view, start["cursor"])
        self.assertEqual(["same", "same"], [event["text"] for event in arrived["events"]])
        self.assertNotEqual(arrived["events"][0]["id"], arrived["events"][1]["id"])
        self.assertEqual(arrived, poll(self.driver, 800, view, start["cursor"]))
        self.assertEqual("unchanged", poll(self.driver, 800, view, arrived["cursor"])["status"])
        self.driver.controls["History"] = "different scrollback"
        gap = poll(self.driver, 800, view, arrived["cursor"])
        self.assertEqual({"status": "gap", "cursor": arrived["cursor"], "events": []}, gap)

    def test_terminated_history_retains_unfinished_record_and_unicode_content(self):
        view = {k: plan()[k] for k in ("version", "account", "target", "receipt")}
        view.update(feature="chat.read", line_mode="terminated")
        self.driver.controls["History"] = "older\r\n未"
        cursor = poll(self.driver, 800, view)["cursor"]
        self.driver.controls["History"] += "完成"
        self.assertEqual({"status": "awaiting_line", "cursor": cursor, "events": []},
                         poll(self.driver, 800, view, cursor))
        self.driver.controls["History"] += "\u2028段落\r\n下一条"
        arrived = poll(self.driver, 800, view, cursor)
        self.assertEqual(["未完成\u2028段落"], [event["text"] for event in arrived["events"]])
        self.assertEqual(arrived, poll(self.driver, 800, view, cursor))
        self.driver.controls["History"] += "\r"
        final = poll(self.driver, 800, view, arrived["cursor"])
        self.assertEqual(["下一条"], [event["text"] for event in final["events"]])
        self.driver.controls["History"] += "\n"
        self.assertEqual([], poll(self.driver, 800, view, final["cursor"])["events"])

    def test_invalid_cursor_never_reads_the_live_view(self):
        view = {k: plan()[k] for k in ("version", "account", "target", "receipt")}
        view["feature"] = "chat.read"
        with patch.object(self.driver, "request") as request:
            with self.assertRaisesRegex(ValueError, "cursor"):
                poll(self.driver, 800, view, "invalid")
            request.assert_not_called()

    def test_alternate_spelling_cannot_edit_guard_control(self):
        request = dict(plan(), fields={"name:Account": "other"})
        with self.assertRaisesRegex(ValueError, "distinct"):
            self.apply(request)
        self.assertFalse(self.state.exists())

    def test_tencent_redirect_must_retain_the_official_host_and_package(self):
        url = "https://qqdl.gtimg.cn/qqfile/QQNTV2/release/linux_amd64.deb"
        original = _package_url(url)
        self.assertEqual(original.path, _package_url(url + "?sign=sample", original).path)
        with self.assertRaises(ValueError):
            _package_url(url.replace("qqdl.gtimg.cn", "example.com"), original)
        with self.assertRaises(ValueError):
            _package_url(url.replace("linux_amd64", "different_amd64"), original)

    def test_cached_package_requires_an_exact_sha256(self):
        source = self.state.parent / "source.deb"
        source.write_bytes(b"synthetic package bytes")
        target = self.state.parent / "copied.deb"
        digest = hashlib.sha256(source.read_bytes()).hexdigest()
        with self.assertRaises(DesktopError):
            cache_package(target, source, digest)
        with patch("desktop.qq_native.linux_vendor.VERIFIED_PACKAGES", {digest: "test"}):
            proof = cache_package(target, source, digest)
            self.assertEqual(digest, proof["official_download"]["sha256"])
            self.assertEqual(source.read_bytes(), target.read_bytes())
            source.write_bytes(b"tampered")
            with self.assertRaisesRegex(DesktopError, "SHA-256"):
                cache_package(self.state.parent / "wrong.deb", source, digest)


if __name__ == "__main__":
    unittest.main()
