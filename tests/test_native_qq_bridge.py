"""Isolated acceptance of the bridge's native QQ text transport."""

import asyncio
from contextlib import closing
from dataclasses import replace
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import AsyncMock, Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "bot"), str(ROOT)]

import ceylan_runtime
import napcat_channel
import onebot_transport
import qq_openclaw_bridge as bridge
import self_model
from desktop.qq_native.driver import DesktopError
from desktop.qq_native.linux import LinuxDriver, _InvokeUncertain
from desktop.qq_native.qq_linux import Bubble, _Control
from desktop.qq_native.transport import DesktopSession, parse_config


def config(*, allow_send=True):
    return {"version": 1, "pid": 101, "self_id": "80001", "allow_send": allow_send,
            "account": {"control": "Account", "equals": "80001"}, "conversations": [
                {"kind": kind, "target_id": target,
                 "target": {"control": "Target", "equals": target}, "history": "History",
                 "author_history": "Authors", "actors": {"本机": "80001", "对端": "80002"},
                 "input": "Input", "send": "Send"}
                for kind, target in (("private", "80002"), ("group", "80003"))]}


class Fixture:
    def __init__(self):
        self.pid = 101
        self.target = "80002"
        self.history = {"80002": [("80002", "对端: 旧私聊")], "80003": [("80002", "对端: 旧群聊")]}
        self.text = ""
        self.sent = []
        self.receipt_actor = "80001"

    def request(self, pid, operation, name="", value="", *, guards=None):
        rows = self.history[self.target]
        fields = {"Account": "80001", "Target": self.target, "Input": self.text,
                  "History": "\n".join(row[1] for row in rows),
                  "Authors": "\n".join(row[0] for row in rows)}
        if pid != self.pid or any(fields[name] != expected for name, expected in (guards or {}).items()):
            raise DesktopError("wrong test scope")
        if operation == "read":
            return fields[name]
        if operation == "write" and name == "Input":
            self.text = value
        elif operation == "invoke" and name == "Send":
            self.sent.append((self.target, self.text))
            rows.append((self.receipt_actor, "本机: " + self.text))
        else:
            raise DesktopError("unexpected fixture call")


class QQSendFixture(Fixture, LinuxDriver):
    def __init__(self, target):
        super().__init__()
        self.target = target
        self.profile = target
        self.draft = ""
        self.bubbles = [Bubble("incoming", "Earlier", "对端", "old")]
        self.advance_profile_during_write = False
        self.lose_ack = False
        self.editor = _Control(100, "section", frozenset({"ExEditor-qq-msg-editor"}), [])
        self.button = _Control(101, "push button", frozenset({"send-msg"}), [])
        self.window = _Control(102, "frame", frozenset(), [self.editor, self.button])
        self.reader = Mock(driver=self)
        self.reader.verify_target.side_effect = self.reader.snapshot.side_effect = lambda *_: tuple(self.bubbles)
        self.reader._tree.return_value = [self.window]
        self.reader._view.return_value = (None, None, self.window)
        self.reader._profile_id.side_effect = lambda *_: self.profile
        self.reader._read.side_effect = lambda *_: [(bubble, None) for bubble in self.bubbles]

    def _read_node(self, _refs, pointer):
        if pointer != self.editor.pointer:
            raise DesktopError("Unexpected fake editor")
        return self.draft

    def write_qq_editor(self, _refs, pointer, pid, text, check_scope):
        if pointer != self.editor.pointer or pid != self.pid:
            raise DesktopError("Unexpected fake editor")
        check_scope()
        self.draft = text
        if self.advance_profile_during_write:
            self.profile = "80005"

    def _operate(self, _refs, pointer, operation, _value):
        if pointer != self.button.pointer or operation != "invoke":
            raise DesktopError("Unexpected fake submit")
        self.sent.append((self.target, self.draft))
        self.bubbles.append(Bubble("outgoing", self.draft, "本机", str(len(self.bubbles))))
        self.draft = ""
        if self.lose_ack:
            raise _InvokeUncertain("Fixture lost the acknowledgement after submission.")


class DesktopTransportTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.state = Path(root.name) / "native.sqlite3"
        self.driver = Fixture()

    async def test_account_probe_backs_off_and_recovers_without_reopening_the_session(self):
        parsed = replace(parse_config(config()), conversations=())
        sess = DesktopSession(parsed, self.state)
        self.addAsyncCleanup(sess.close)
        sess.visible_scopes.add("private:80002")
        sess.qq_verified.add("private:80002")
        sess._account_matches = Mock(side_effect=[False] * 6 + [True])
        with patch("desktop.qq_native.transport.asyncio.sleep", new_callable=AsyncMock) as pause:
            pause.side_effect = [None] * 6 + [asyncio.CancelledError()]
            with self.assertRaises(asyncio.CancelledError):
                await sess._receive()
        self.assertEqual([call.args[0] for call in pause.call_args_list], [1, 2, 4, 8, 8, 8, 1])
        self.assertTrue(sess.account_ready)
        self.assertEqual(sess.pid, parsed.pid)
        self.assertFalse(sess.visible_scopes)
        self.assertFalse(sess.qq_verified)

    async def test_only_locally_registered_auxiliary_plans_can_run(self):
        data = config()
        data["conversations"] = []
        plan = {
            "version": 1, "feature": "profile.signature", "operation_id": "update-signature",
            "account": data["account"], "target": {"control": "Target", "equals": "80001"},
            "fields": {"Input": "fixture text"}, "submit": "Send", "receipt": "History",
            "expected": "fixture text",
        }
        data["workflows"] = {"update-signature": plan}
        parsed = parse_config(data)
        plan["fields"]["Input"] = "external edit"
        with self.assertRaisesRegex(ValueError, "stable operation ID"):
            parse_config({**data, "workflows": {"different-id": plan}})
        sess = DesktopSession(parsed, self.state, driver_factory=lambda: self.driver, interval=0.02)
        self.addAsyncCleanup(sess.close)
        await sess.start()
        listing = await self.request(sess, "list", "get_native_workflows")
        self.assertEqual(listing["data"], {"update-signature": "profile.signature"})
        with patch("desktop.qq_native.transport.workflow.run", return_value={"status": "verified"}) as invoke:
            rejected = await self.request(sess, "unsafe", "run_native_workflow",
                                          id="update-signature", fields={"Input": "injected"})
            self.assertEqual(rejected["retcode"], 1400)
            unknown = await self.request(sess, "unregistered", "run_native_workflow", id="other")
            self.assertEqual(unknown["retcode"], 1403)
            invoke.assert_not_called()
            result = await self.request(sess, "safe", "run_native_workflow", id="update-signature")
            self.assertEqual(result["retcode"], 0)
            self.assertEqual(invoke.call_args.args[2]["fields"], {"Input": "fixture text"})
            self.assertEqual(invoke.call_args.kwargs["state"], self.state.resolve())

    async def session(self, *, allow_send=True):
        sess = DesktopSession(parse_config(config(allow_send=allow_send)), self.state,
                              driver_factory=lambda: self.driver, interval=0.02)
        self.addAsyncCleanup(sess.close)
        return await sess.start()

    async def until(self, condition):
        for _ in range(180):
            if condition():
                return
            await asyncio.sleep(0.01)
        self.fail("desktop fixture condition timed out")

    def cursor(self, scope):
        with closing(sqlite3.connect(self.state)) as db:
            row = db.execute("SELECT cursor FROM desktop_cursor WHERE scope=?", (scope,)).fetchone()
            return row[0] if row else None

    async def packet(self, sess):
        return json.loads(await asyncio.wait_for(anext(sess), 4))

    async def request(self, sess, echo, action, *, operation_key=None, **params):
        request = {"echo": echo, "action": action, "params": params}
        if operation_key is not None:
            request["operation_key"] = operation_key
        await sess.send(json.dumps(request))
        reply = await self.packet(sess)
        self.assertEqual(echo, reply.get("echo"))
        return reply

    async def test_private_and_group_dispatch_through_normal_bridge(self):
        sess = await self.session()
        channel = napcat_channel.OneBotChannel()
        channel.bind(sess)

        async def consume():
            async for raw in sess:
                event = json.loads(raw)
                if channel.feed(event):
                    continue
                handlers.add(asyncio.create_task(dispatch(event)))

        async def dispatch(event):
            try:
                if ceylan_runtime.accepted(event, deduplicate=False):
                    await bridge.handle_event(sess, event)
            except BaseException:
                sess.acknowledge(event, False)
                raise
            else:
                sess.acknowledge(event, True)

        read = []
        handlers = set()

        async def handle(_ws, event):
            self.assertEqual(event["message"][0]["type"], "text")
            kind = event["message_type"]
            target = {"user_id": event["user_id"]} if kind == "private" else {"group_id": event["group_id"]}
            key = "synthetic-native-" + kind
            sent = await bridge._submit_chat(_ws, f"send_{kind}_msg", {**target, "message": [
                {"type": "text", "data": {"text": "收到" + kind}}]}, logical_key=key)
            self.assertTrue(sent)
            receipt = self_model.get_outbox(key)["receipts"][0]
            self.assertEqual(receipt["state"], "accepted")
            read.append((kind, event["raw_message"]))

        import ops_channel
        with patch.object(bridge, "handle_private_message", side_effect=handle), \
             patch.object(bridge, "handle_group_message", side_effect=handle), \
             patch.object(bridge, "QQ_DRY_RUN", False), \
             patch.object(napcat_channel, "channel", channel), \
             patch.object(sess, "send", AsyncMock(wraps=sess.send)) as wire, \
             patch.object(ops_channel, "intercept", AsyncMock(return_value=False)):
            consumer = asyncio.create_task(consume())
            try:
                private, group = sess.config.conversations
                await self.until(lambda: bool(self.cursor(private.journal_scope)))
                self.driver.history["80002"].append(("80002", "对端: 私聊新消息"))
                await self.until(lambda: len(read) == 1 and sess.pending is None)
                self.driver.target = "80003"
                await self.until(lambda: bool(self.cursor(group.journal_scope)))
                self.driver.history["80003"].append(("80002", "对端: 群聊新消息"))
                await self.until(lambda: len(read) == 2 and sess.pending is None)
                await self.until(lambda: self.driver.sent == [("80002", "收到private"), ("80003", "收到group")])
                self.assertEqual(read, [("private", "私聊新消息"), ("group", "群聊新消息")])
                keys = [json.loads(args.args[0])["operation_key"] for args in wire.await_args_list]
                self.assertEqual(keys, [hashlib.sha256(json.dumps(["synthetic-native-" + kind, 0]).encode()).hexdigest()
                                        for kind in ("private", "group")])
            finally:
                consumer.cancel()
                await asyncio.gather(consumer, return_exceptions=True)
                if handlers:
                    await asyncio.gather(*handlers)

    async def test_cursor_waits_for_ack_author_agreement_and_history_gap(self):
        sess = await self.session(allow_send=False)
        scope = sess.config.conversations[0].journal_scope
        await self.until(lambda: bool(self.cursor(scope)))
        baseline = self.cursor(scope)
        self.driver.history["80002"] += [("80001", "对端: 作者不符"), ("80002", "对端: 第一条"),
                                         ("80002", "对端: 第二条")]
        first = await self.packet(sess)
        self.assertEqual(first["raw_message"], "第一条")
        self.assertNotEqual(self.cursor(scope), baseline)  # Only the intentionally skipped row advanced.
        sess.acknowledge(first, True)
        second = await self.packet(sess)
        checkpoint = self.cursor(scope)
        self.assertEqual(second["raw_message"], "第二条")
        sess.acknowledge(second, False)
        await self.until(lambda: scope in sess.failed)
        self.assertEqual(self.cursor(scope), checkpoint)
        await sess.close()
        restarted = await self.session(allow_send=False)
        replay = await self.packet(restarted)
        self.assertEqual(replay["message_id"], second["message_id"])
        restarted.acknowledge(replay, True)
        await self.until(lambda: self.cursor(scope) != checkpoint)
        self.driver.history["80002"][:] = [("80002", "对端: 截断后只有这行")]
        await self.until(lambda: scope in restarted.gaps)
        response = await self.request(restarted, "status", "get_status")
        self.assertEqual(response["data"]["history_gaps"], 1)
        self.assertEqual(self.driver.sent, [])

    async def test_repeated_write_and_unsupported_actions_fail_safely(self):
        sess = await self.session()
        operation = "stable-operation"
        await self.until(lambda: sess.native_ready)
        first = await self.request(sess, operation, "send_private_msg", user_id=80002, message="重复验收")
        self.assertEqual(first["retcode"], 0)
        await sess.close()
        replacement = await self.session()
        await self.until(lambda: replacement.native_ready)
        again = await self.request(replacement, operation, "send_private_msg", user_id=80002, message="重复验收")
        self.assertEqual(first, again)
        forbidden = await self.request(replacement, "unsupported", "set_qq_avatar", file="fixture")
        self.assertEqual(forbidden["retcode"], 1404)
        roster = await self.request(replacement, "roster", "get_group_list")
        self.assertEqual(roster["retcode"], 1404)
        conflict = await self.request(replacement, "wrong-target", "send_group_msg", group_id=80003, message="失败")
        self.assertNotEqual(conflict["retcode"], 0)
        self.assertEqual(self.driver.sent, [("80002", "重复验收")])

    async def test_receipt_must_belong_to_the_sending_account(self):
        sess = await self.session()
        self.driver.receipt_actor = "80002"
        await self.until(lambda: sess.native_ready)
        first = await self.request(sess, "first", "send_private_msg", user_id=80002, message="需要读回")
        self.assertEqual(first["status"], "async")
        second = await self.request(sess, "second", "send_private_msg", user_id=80002, message="不能误发")
        self.assertEqual(second["retcode"], 1403)
        self.assertEqual(self.driver.sent, [("80002", "需要读回")])

    async def test_account_login_alone_does_not_enable_delivery(self):
        self.driver.target = "80004"
        self.driver.history["80004"] = []
        sess = await self.session()
        status = (await self.request(sess, "login-only-status", "get_status"))["data"]
        self.assertTrue(status["account_verified"])
        self.assertFalse(status["online"])
        blocked = await self.request(sess, "before-baseline", "send_private_msg", user_id=80002, message="拒绝过早发送")
        self.assertEqual(blocked["retcode"], 1403)
        self.assertEqual(self.driver.sent, [])
        self.driver.target = "80002"
        await self.until(lambda: sess.native_ready)
        self.assertTrue((await self.request(sess, "verified-status", "get_status"))["data"]["online"])

    async def test_history_checkpoint_detects_author_reassignment_after_restart(self):
        sess = await self.session(allow_send=False)
        scope = sess.config.conversations[0].journal_scope
        await self.until(lambda: sess.native_ready)
        baseline = self.cursor(scope)
        await sess.close()
        self.driver.history["80002"][0] = ("80001", self.driver.history["80002"][0][1])
        resumed = await self.session(allow_send=False)
        await self.until(lambda: scope in resumed.gaps)
        self.assertEqual(self.cursor(scope), baseline)
        self.assertTrue(resumed.replies.empty())

    async def test_existing_cursor_is_upgraded_without_replaying_old_rows(self):
        sess = await self.session(allow_send=False)
        scope = sess.config.conversations[0].journal_scope
        await self.until(lambda: sess.native_ready)
        old_cursor = self.cursor(scope)
        await sess.close()
        with closing(sqlite3.connect(self.state)) as db, db:
            db.execute("DROP TABLE desktop_cursor")
            db.execute("CREATE TABLE desktop_cursor(scope TEXT PRIMARY KEY, cursor TEXT NOT NULL)")
            db.execute("INSERT INTO desktop_cursor VALUES(?, ?)", (scope, old_cursor))
        self.driver.history["80002"].append(("80002", "对端: 升级后的新消息"))
        resumed = await self.session(allow_send=False)
        event = await self.packet(resumed)
        self.assertEqual(event["raw_message"], "升级后的新消息")
        resumed.acknowledge(event, True)
        await self.until(lambda: self.cursor(scope) != old_cursor)

    async def test_second_session_cannot_consume_the_same_journal(self):
        first = await self.session(allow_send=False)
        with self.assertRaisesRegex(DesktopError, "owns this journal"):
            await self.session(allow_send=False)
        await first.close()
        second = await self.session(allow_send=False)
        await self.until(lambda: second.native_ready)

    async def test_qq_group_bubble_requires_avatar_proof_before_dispatch(self):
        class NativeFixture(Fixture, LinuxDriver):
            pass

        self.driver = NativeFixture()
        data = config(allow_send=False)
        data["conversations"] = [data["conversations"][1]]
        settings = data["conversations"][0]
        for key in ("input", "send", "author_history"):
            del settings[key]
        settings.update(qq_title="Fixture group", history="class:chat-msg-area__vlist",
                        target={"control": "class:buddy-profile__header-uid", "equals": "80003"})

        bubbles = [Bubble("incoming", "Old history", "对端", "r1")]
        reader = Mock()
        reader.snapshot.side_effect = reader.verify_target.side_effect = lambda *_: tuple(bubbles)
        reader.verify_group_author.side_effect = DesktopError("Sender profile didn't agree.")
        with patch("desktop.qq_native.qq_linux.QQHistory", return_value=reader):
            session = DesktopSession(parse_config(data), self.state, driver_factory=lambda: self.driver, interval=0.02)
            self.addAsyncCleanup(session.close)
            await session.start()
        await self.until(lambda: session.native_ready)
        scope = session.config.conversations[0].journal_scope
        anchor = self.cursor(scope)
        bubbles.append(Bubble("incoming", "第一行\n第二行", "对端", "r2"))
        await self.until(lambda: reader.verify_group_author.called and not session.native_ready)
        self.assertIsNone(session.pending)
        self.assertEqual(self.cursor(scope), anchor)
        reader.verify_group_author.side_effect = None
        event = await self.packet(session)
        self.assertEqual((event["group_id"], event["user_id"], event["raw_message"]), (80003, 80002, "第一行\n第二行"))
        self.assertEqual(reader.verify_group_author.call_args.args[-2:], (1, "80002"))
        session.acknowledge(event, True)
        await self.until(lambda: self.cursor(scope) != anchor)

    async def qq_send_session(self, kind, target):
        data = config()
        data["conversations"] = [row for row in data["conversations"] if row["kind"] == kind]
        row = data["conversations"][0]
        for key in ("input", "send", "author_history"):
            del row[key]
        row.update(qq_title="Fixture QQ", history="class:chat-msg-area__vlist",
                   target={"control": "class:buddy-profile__header-uid", "equals": target})
        with patch("desktop.qq_native.qq_linux.QQHistory", return_value=self.driver.reader):
            session = DesktopSession(parse_config(data), self.state, driver_factory=lambda: self.driver, interval=0.02)
            self.addAsyncCleanup(session.close)
            await session.start()
        await self.until(lambda: session.native_ready)
        return session

    async def test_qq_private_send_preserves_drafts_and_rechecks_the_profile(self):
        self.driver = QQSendFixture("80002")
        session = await self.qq_send_session("private", "80002")
        self.driver.draft = "Existing manual draft"
        blocked = await self.request(session, "draft", "send_private_msg", user_id=80002, message="验收")
        self.assertEqual(blocked["retcode"], 1403)
        self.assertEqual(self.driver.draft, "Existing manual draft")
        self.driver.draft = ""
        self.driver.advance_profile_during_write = True
        blocked = await self.request(session, "scope", "send_private_msg", user_id=80002, message="验收")
        self.assertEqual(blocked["retcode"], 1403)
        self.assertEqual(self.driver.sent, [])

    async def test_qq_send_rejects_a_matching_profile_outside_the_send_window(self):
        self.driver = QQSendFixture("80002")
        session = await self.qq_send_session("private", "80002")
        unrelated_window = _Control(103, "frame", frozenset(), [])
        self.driver.reader._tree.return_value = [self.driver.window, unrelated_window]
        self.driver.reader._profile_id.side_effect = (
            lambda _, windows: "80002" if unrelated_window in windows else None
        )
        result = await self.request(session, "detached", "send_private_msg", user_id=80002, message="验收")
        self.assertEqual(result["status"], "async")
        self.assertEqual(self.driver.draft, "")
        self.assertEqual(self.driver.sent, [])

    async def test_qq_group_uncertain_submission_reconciles_without_another_click(self):
        self.driver = QQSendFixture("80003")
        self.driver.lose_ack = True
        session = await self.qq_send_session("group", "80003")
        first = await self.request(session, "first-echo", "send_group_msg", operation_key="turn.1",
                                   group_id=80003, message="回复验收")
        self.assertEqual(first["status"], "async")
        await session.close()
        restarted = await self.qq_send_session("group", "80003")
        reconciled = await self.request(restarted, "new-echo", "send_group_msg", operation_key="turn.1",
                                        group_id=80003, message="回复验收")
        self.assertEqual(reconciled["retcode"], 0)
        self.assertEqual(reconciled["data"]["evidence"], "local_history_observed")
        self.assertEqual(self.driver.sent, [("80003", "回复验收")])

    async def test_pid_change_rechecks_the_account_and_preserves_the_cursor(self):
        data = config()
        del data["pid"]
        executable = self.state.with_name("qq").resolve()
        executable.touch()
        data["linux_executable"] = str(executable)
        real_readlink = os.readlink
        with patch.object(sys, "platform", "linux"), patch.object(os, "geteuid", return_value=1000, create=True), \
             patch("desktop.qq_native.transport._linux_pids", side_effect=lambda _: [self.driver.pid]), \
             patch("desktop.qq_native.transport.os.readlink",
                   side_effect=lambda path: str(executable) if path == f"/proc/{self.driver.pid}/exe"
                   else real_readlink(path)):
            sess = DesktopSession(parse_config(data), self.state, driver_factory=lambda: self.driver, interval=0.02)
            try:
                await sess.start()
                private = sess.config.conversations[0]
                await self.until(lambda: sess.native_ready)
                checkpoint = self.cursor(private.journal_scope)
                self.driver.pid = 102
                self.driver.target = "80003"
                await self.until(lambda: sess.pid == 102 and private.journal_scope not in sess.visible_scopes)
                blocked = await self.request(sess, "old-view", "send_private_msg", user_id=80002, message="旧页面")
                self.assertEqual(blocked["retcode"], 1403)
                self.driver.target = "80002"
                await self.until(lambda: private.journal_scope in sess.visible_scopes)
                self.assertEqual(self.cursor(private.journal_scope), checkpoint)
                sent = await self.request(sess, "new-process", "send_private_msg", user_id=80002, message="新进程")
                self.assertEqual(sent["retcode"], 0)
                self.assertEqual(self.driver.sent, [("80002", "新进程")])
            finally:
                await sess.close()

    def test_explicit_mode_and_separate_author_proof_are_required(self):
        data = config()
        row = data["conversations"][0]
        row["author_history"] = "name:History"
        with self.assertRaisesRegex(ValueError, "separate accessible"):
            parse_config(data)
        with patch.dict("os.environ", {"ONEBOT_BACKEND_MODE": "native"}):
            self.assertEqual(onebot_transport.load_config()["redacted_url"], "local-desktop")
