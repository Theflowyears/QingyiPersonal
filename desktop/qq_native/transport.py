"""In-process message transport over a scoped desktop accessibility session."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager, closing
from copy import deepcopy
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
import time

from . import inbox, workflow
from .driver import DesktopError, open_driver


_SEPARATOR = ": "
_ID = re.compile(r"[1-9][0-9]{0,15}")
_STOP = object()
_AUXILIARY_FEATURES = workflow.FEATURES - {"chat.read", "chat.private", "chat.group"}


def _digest(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _identifier(value):
    if type(value) not in (str, int) or not _ID.fullmatch(str(value)):
        raise ValueError("Expected an exact numeric QQ identifier.")
    return str(value)


class HistoryChanged(DesktopError):
    """The accessible history moved while its separate controls were being read."""


@dataclass(frozen=True)
class Conversation:
    kind: str
    target_id: str
    view: dict
    actors: dict
    author_history: str | None
    qq_title: str | None
    input_control: str
    submit_control: str
    self_label: str
    journal_scope: str

    def outgoing(self, text, operation_id):
        expected = self.self_label + _SEPARATOR + text
        if self.qq_title is not None:
            from .qq_linux import outgoing_receipt
            expected = outgoing_receipt(text)
        return {**{k: v for k, v in self.view.items() if k != "line_mode"},
                "feature": "chat." + self.kind, "operation_id": operation_id,
                "fields": {self.input_control: text}, "submit": self.submit_control,
                "expected": expected}


@dataclass(frozen=True)
class DesktopConfig:
    pid: int | None
    linux_executable: Path | None
    self_id: str
    account: dict
    allow_send: bool
    conversations: tuple
    workflows: dict


def load_config(path):
    def unique(pairs):
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError("Duplicate key in desktop transport configuration.")
        return result

    with Path(path).open("rb") as stream:
        data = stream.read(128 * 1024 + 1)
    if len(data) > 128 * 1024:
        raise ValueError("Desktop transport configuration exceeds 128 KiB.")
    return parse_config(json.loads(data.decode("utf-8-sig"), object_pairs_hook=unique))


def parse_config(data):
    if not isinstance(data, dict) or type(data.get("version")) is not int or data["version"] != 1:
        raise ValueError("Expected desktop transport configuration version 1.")
    pid, self_id = data.get("pid"), _identifier(data.get("self_id"))
    raw_executable = data.get("linux_executable")
    executable = Path(raw_executable) if isinstance(raw_executable, str) and raw_executable else None
    if raw_executable is not None and (type(raw_executable) is not str or not executable
                                      or not executable.is_absolute() or "\x00" in raw_executable):
        raise ValueError("The Linux desktop executable must be an absolute path.")
    if (pid is None) == (executable is None) or (pid is not None and (type(pid) is not int or not 0 < pid < 2**31)):
        raise ValueError("Configure exactly one desktop process ID or Linux executable.")
    account, allow_send = data.get("account"), data.get("allow_send", False)
    if type(allow_send) is not bool or not isinstance(account, dict) or account.get("equals") != self_id:
        raise ValueError("A control that displays the exact account ID is required.")
    actions = data.get("workflows", {})
    if not isinstance(actions, dict) or len(actions) > 16:
        raise ValueError("Configure up to sixteen local auxiliary workflows.")
    for key, plan in actions.items():
        if not isinstance(key, str) or not re.fullmatch(r"[a-zA-Z0-9_.-]{1,64}", key):
            raise ValueError("Invalid local workflow identifier.")
        workflow.validate(plan)
        if plan["feature"] not in _AUXILIARY_FEATURES or plan["account"] != account:
            raise ValueError("An auxiliary workflow must use the configured account and feature family.")
        if "operation_id" in plan and plan["operation_id"] != key:
            raise ValueError("An auxiliary mutation uses its registered ID as its stable operation ID.")
    rows = data.get("conversations", [])
    if not isinstance(rows, list) or len(rows) > 16 or not (rows or actions):
        raise ValueError("Configure a scoped conversation or a local auxiliary workflow.")
    conversations, keys, target_guards, qq_titles = [], set(), set(), set()
    epoch = data.get("history_epoch", "initial")
    if not isinstance(epoch, str) or not re.fullmatch(r"[a-zA-Z0-9._-]{1,48}", epoch):
        raise ValueError("Invalid history epoch.")
    for row in rows:
        kind = row.get("kind") if isinstance(row, dict) else None
        if kind not in ("private", "group"):
            raise ValueError("A desktop conversation must be private or group.")
        target_id = _identifier(row.get("target_id"))
        view = {"version": 1, "feature": "chat.read", "account": account, "target": row.get("target"),
                "receipt": row.get("history"), "line_mode": row.get("line_mode", "snapshot")}
        workflow.validate(view)
        if view["target"]["equals"] != target_id or (kind == "private" and target_id == self_id):
            raise ValueError("The target control must display the exact conversation ID.")
        target_guard = (workflow._selector_key(view["target"]["control"]), target_id)
        if (kind, target_id) in keys or target_guard in target_guards:
            raise ValueError("Desktop conversation identifiers and target guards must be unique.")
        keys.add((kind, target_id))
        target_guards.add(target_guard)

        names = row.get("actors")
        if not isinstance(names, dict) or not 2 <= len(names) <= 128:
            raise ValueError("Each conversation needs exact, verified sender labels.")
        actors = {}
        for label, actor in names.items():
            if (not isinstance(label, str) or not 1 <= len(label) <= 80 or label.strip() != label
                    or _SEPARATOR in label or workflow.LINE_BREAK.search(label) or "\x00" in label):
                raise ValueError("Invalid sender label in desktop conversation.")
            actors[label] = _identifier(actor)
        verified_ids = set(actors.values())
        if (len(actors) != len(verified_ids) or self_id not in verified_ids
                or kind == "private" and verified_ids != {self_id, target_id}):
            raise ValueError("Sender labels must identify one account each within the conversation.")
        author_history = row.get("author_history")
        qq_title = row.get("qq_title")
        input_control, submit_control = row.get("input"), row.get("send")
        if qq_title is None:
            read_controls = (author_history, view["receipt"], account["control"], view["target"]["control"])
            if not all(workflow._selector(k) for k in read_controls) or len({workflow._selector_key(k) for k in read_controls}) != 4:
                raise ValueError("Sender identifiers need a separate accessible history control.")
        else:
            if (not isinstance(qq_title, str) or not 1 <= len(qq_title) <= 80 or qq_title.strip() != qq_title
                    or workflow.LINE_BREAK.search(qq_title) or "\x00" in qq_title):
                raise ValueError("The QQ conversation title must be an exact accessibility label.")
            if (author_history is not None or view["receipt"] != "class:chat-msg-area__vlist"
                    or view["target"]["control"] != "class:buddy-profile__header-uid"
                    or workflow._selector_key(account["control"]) == workflow._selector_key(view["receipt"])):
                raise ValueError("QQ bubbles require a separate account proof and the QQ conversation profile.")
            from .qq_linux import QQSendView
            if input_control not in (None, QQSendView.editor) or submit_control not in (None, QQSendView.send):
                raise ValueError("QQ bubble sending requires the scoped QQ editor and send button.")
            if allow_send:
                input_control, submit_control = QQSendView.editor, QQSendView.send
            elif input_control is not None or submit_control is not None:
                raise ValueError("QQ bubble sending controls require explicit send authorization.")
            if qq_title in qq_titles:
                raise ValueError("An official QQ window title cannot select two authorized conversations.")
            qq_titles.add(qq_title)
            view["line_mode"] = "terminated"
        self_label = next(name for name, uid in actors.items() if uid == self_id)
        scope = [self_id, kind, target_id, epoch, view, actors, author_history]
        if qq_title is not None:
            scope.append(qq_title)
        key = _digest(json.dumps(scope, sort_keys=True))
        conversation = Conversation(kind, target_id, view, actors, author_history, qq_title, input_control,
                                    submit_control, self_label, key)
        if allow_send or conversation.input_control is not None or conversation.submit_control is not None:
            workflow.validate(conversation.outgoing("probe", "probe"))
            if author_history is not None and workflow._selector_key(author_history) in {
                    workflow._selector_key(conversation.input_control), workflow._selector_key(conversation.submit_control)}:
                raise ValueError("The independent sender history cannot be an editable or submit control.")
        conversations.append(conversation)
    return DesktopConfig(pid, executable, self_id, account, allow_send, tuple(conversations), deepcopy(actions))


def _linux_pids(executable):
    executable = os.fspath(executable.resolve(strict=True))
    uid = os.geteuid()
    for process in Path("/proc").iterdir():
        if not process.name.isdecimal():
            continue
        try:
            if process.stat().st_uid != uid or os.readlink(process / "exe") != executable:
                continue
            with (process / "cmdline").open("rb") as stream:
                args = stream.read(16385)
            if not args.endswith(b"\0") or len(args) > 16384:
                continue
            if any(arg.startswith(b"--type=") or arg == b"--type" for arg in args.split(b"\0")[1:]):
                continue
            yield int(process.name)
        except OSError:
            continue


def _result(retcode=0, data=None, wording=""):
    status = "ok" if retcode == 0 else "async" if retcode == 1 else "failed"
    return {"status": status, "retcode": retcode, "data": data, "wording": wording}


def _message_id(key):
    return int(_digest(key)[:13], 16) or 1


class DesktopSession:
    """A narrow OneBot-shaped interface backed by the native desktop, with no socket listener."""

    native_text_only = True

    def __init__(self, config, state, *, driver_factory=open_driver, interval=1.0):
        self.config = config
        self.state = Path(state).resolve()
        self.pid = config.pid
        self.driver_factory = driver_factory
        self.interval = interval
        self.driver = None
        self.qq = None
        self.qq_verified = set()
        self.qq_waiting = set()
        self.inbox_lease = None
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="qq-desktop")
        self.replies = asyncio.Queue(maxsize=64)
        self.requests = asyncio.Queue(maxsize=32)
        self.tasks = ()
        self.pending = None
        self.closed = False
        self.account_ready = False
        self.visible_scopes = set()
        self.gaps = set()
        self.failed = set()
        self.unidentified = 0
        self.conversations = {(c.kind, c.target_id): c for c in config.conversations}

    async def _background(self, fn, *args):
        return await asyncio.get_running_loop().run_in_executor(self.executor, fn, *args)

    def _open(self):
        if self.config.linux_executable is not None and (sys.platform != "linux" or os.geteuid() == 0):
            raise DesktopError("Linux process discovery requires the desktop's non-root Linux user.")
        self.driver = self.driver_factory()
        if not self._account_matches():
            raise DesktopError("The configured desktop account could not be verified.")
        if any(conversation.qq_title is not None for conversation in self.config.conversations):
            from .linux import LinuxDriver
            from .qq_linux import QQHistory
            if not isinstance(self.driver, LinuxDriver):
                raise DesktopError("QQ bubble reception requires the Linux AT-SPI driver.")
            self.qq = QQHistory(self.driver)
        self.state.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        lease = workflow._lock(self.state.with_suffix(self.state.suffix + ".inbox"))
        lease.__enter__()
        self.inbox_lease = lease
        try:
            with closing(sqlite3.connect(self.state, timeout=3)) as db, db:
                db.execute("CREATE TABLE IF NOT EXISTS desktop_cursor("
                           "scope TEXT PRIMARY KEY, cursor TEXT NOT NULL, authors TEXT)")
                if "authors" not in {col[1] for col in db.execute("PRAGMA table_info(desktop_cursor)")}:
                    db.execute("ALTER TABLE desktop_cursor ADD COLUMN authors TEXT")
        except BaseException:
            self._release_inbox()
            raise

    def _release_inbox(self):
        if self.inbox_lease is not None:
            self.inbox_lease.__exit__(None, None, None)
            self.inbox_lease = None

    async def start(self):
        await self._background(self._open)
        self.account_ready = True
        self.tasks = (asyncio.create_task(self._receive()), asyncio.create_task(self._respond()))
        return self

    async def close(self):
        if self.closed:
            return
        self.closed = True
        self.account_ready = False
        for task in self.tasks:
            task.cancel()
        await asyncio.gather(*self.tasks, return_exceptions=True)
        while not self.replies.empty():
            self.replies.get_nowait()
        self.replies.put_nowait(_STOP)
        await self._background(self._release_inbox)
        await asyncio.to_thread(self.executor.shutdown, wait=True)

    def __aiter__(self):
        return self

    async def __anext__(self):
        if self.closed and self.replies.empty():
            raise StopAsyncIteration
        packet = await self.replies.get()
        if packet is _STOP:
            raise StopAsyncIteration
        return json.dumps(packet, ensure_ascii=False)

    async def send(self, raw):
        if self.closed:
            raise ConnectionError("The desktop session is closed.")
        await self.requests.put(json.loads(raw))

    def acknowledge(self, event, success):
        if not self.pending:
            return
        message_id, completion = self.pending
        if event.get("message_id") == message_id and not completion.done():
            completion.set_result(bool(success))

    def diagnostics(self):
        return {"account_verified": self.account_ready, "ready": self.native_ready,
                "configured_scopes": len(self.conversations), "visible_scopes": len(self.visible_scopes),
                "history_gaps": len(self.gaps), "paused_scopes": len(self.failed),
                "awaiting_qq_proof": len(self.qq_waiting),
                "unidentified_lines": self.unidentified, "sending_enabled": self.config.allow_send,
                "receipt_scope": "local_client"}

    @property
    def native_ready(self):
        return not self.closed and self.account_ready and bool(self.visible_scopes)

    def _account_matches(self):
        account = self.config.account
        tested_pid = None

        def matches(pid):
            try:
                return self.driver.request(pid, "read", account["control"]) == account["equals"]
            except DesktopError:
                return False

        if self.pid is not None:
            valid_pid = self.pid
            if self.config.linux_executable is not None:
                try:
                    if os.readlink(f"/proc/{self.pid}/exe") != os.fspath(self.config.linux_executable.resolve(strict=True)):
                        valid_pid = None
                except OSError:
                    valid_pid = None
            if valid_pid is not None:
                tested_pid = valid_pid
                if matches(valid_pid):
                    return True
        if self.config.linux_executable is None:
            return False
        self.pid = None
        self.visible_scopes.clear()
        self.qq_verified.clear()
        try:
            candidates = [pid for pid in _linux_pids(self.config.linux_executable)
                          if pid != tested_pid and matches(pid)]
        except OSError:
            return False
        if len(candidates) != 1:
            return False
        self.pid = candidates[0]
        return True

    def _cursor(self, scope, value=None, authors=None):
        with closing(sqlite3.connect(self.state, timeout=3)) as db, db:
            if value is not None:
                db.execute("INSERT INTO desktop_cursor(scope, cursor, authors) VALUES(?, ?, ?) "
                           "ON CONFLICT(scope) DO UPDATE SET cursor=excluded.cursor, authors=excluded.authors",
                           (scope, value, authors))
                return
            row = db.execute("SELECT cursor, authors FROM desktop_cursor WHERE scope=?", (scope,)).fetchone()
            return row or (None, None)

    def _poll(self, conversation):
        cursor, checkpoint = self._cursor(conversation.journal_scope)
        if conversation.qq_title is not None:
            return self._poll_qq(conversation, cursor)
        visible, authors = self._snapshot(conversation)
        snapshot = inbox.poll(self.driver, self.pid, conversation.view, cursor,
                              checkpoints=True, snapshot=visible)
        if snapshot["status"] == "gap":
            return snapshot

        def author_prefix(position):
            size = int(position.split(".")[1])
            return _digest("\n".join(authors[:len(self._lines(visible[:size]))]))

        if cursor is not None:
            evidence = author_prefix(cursor)
            if checkpoint is None:
                self._cursor(conversation.journal_scope, cursor, evidence)
            elif checkpoint != evidence:
                return {"status": "gap", "cursor": cursor, "events": []}
        for entry in snapshot["events"]:
            entry["author"] = authors[entry["row"]]
            entry["authors"] = author_prefix(entry["cursor"])
        snapshot["authors"] = author_prefix(snapshot["cursor"])
        return snapshot

    def _poll_qq(self, conversation, cursor):
        pid = self.pid
        scope = conversation.journal_scope
        lookup = (pid, conversation.qq_title, conversation.kind, conversation.target_id)
        if scope in self.qq_verified:
            bubbles = self.qq.snapshot(*lookup)
        else:
            bubbles = self.qq.verify_target(*lookup)
            self.qq_verified.add(scope)
        rows = [_digest(json.dumps([bubble.direction, bubble.text, bubble.author_label, bubble.identity]))
                for bubble in bubbles]
        if len(rows) != len(set(rows)):
            raise DesktopError("The QQ viewport has indistinguishable message rows.")
        snapshot = inbox.poll(self.driver, pid, conversation.view, cursor, checkpoints=True,
                              snapshot="".join(row + "\n" for row in rows))
        if not snapshot["events"]:
            if self.driver.request(pid, "read", self.config.account["control"]) != self.config.self_id:
                raise DesktopError("The QQ account changed while reading its conversation.")
            return snapshot

        # Resolve just the next row so a later unstable profile cannot block an earlier acknowledgement.
        entry = snapshot["events"][0]
        bubble = bubbles[entry["row"]]
        if bubble.direction == "incoming" and bubble.text is not None and self.qq.verify_target(*lookup) != bubbles:
            raise DesktopError("The QQ conversation changed before dispatch.")
        if bubble.direction == "outgoing":
            author, label = self.config.self_id, conversation.self_label
        elif conversation.kind == "private":
            author = conversation.target_id
            label = next(name for name, uid in conversation.actors.items() if uid == author)
        else:
            label = bubble.author_label
            author = conversation.actors.get(label)
            if author == self.config.self_id:
                author = None
            if author is not None and bubble.text is not None:
                self.qq.verify_group_author(pid, conversation.qq_title, conversation.target_id,
                                            bubbles, entry["row"], author)
        if self.driver.request(pid, "read", self.config.account["control"]) != self.config.self_id:
            raise DesktopError("The QQ account changed during bubble verification.")
        entry["author"] = author
        entry["text"] = label + _SEPARATOR + (bubble.text or "")
        snapshot["events"] = [entry]
        snapshot["cursor"] = entry["cursor"]
        return snapshot

    @staticmethod
    def _lines(content):
        rows = workflow.LINE_BREAK.split(content)
        return rows if rows[-1] else rows[:-1]

    def _snapshot(self, conversation):
        guards = workflow.validate(conversation.view)
        receipt = conversation.view["receipt"]
        pid = self.pid
        if pid is None:
            raise DesktopError("The desktop process is not verified.")
        read_many = getattr(self.driver, "read_many", None)
        selectors = (receipt, conversation.author_history, receipt, conversation.author_history)
        if callable(read_many):
            visible, author_history, confirmed, confirmed_authors = read_many(pid, selectors, guards=guards)
        else:
            visible, author_history, confirmed, confirmed_authors = (
                self.driver.request(pid, "read", selector, guards=guards) for selector in selectors)
        authors = self._lines(author_history)
        if (confirmed != visible or confirmed_authors != author_history or len(authors) != len(self._lines(visible))
                or any(not _ID.fullmatch(author) for author in authors)):
            raise HistoryChanged("Visible history and independent author evidence disagree.")
        return visible, authors

    def _message(self, conversation, entry):
        name, sep, text = entry["text"].partition(_SEPARATOR)
        user = conversation.actors.get(name)
        if not sep or not user or entry["author"] != user or not text.strip():
            self.unidentified += 1
            return None
        if user == self.config.self_id:
            return None
        event = {"post_type": "message", "message_type": conversation.kind,
                 "sub_type": "friend" if conversation.kind == "private" else "normal",
                 "self_id": int(self.config.self_id), "user_id": int(user), "time": int(time.time()),
                 "message_id": _message_id(conversation.journal_scope + entry["id"]),
                 "message": [{"type": "text", "data": {"text": text}}], "raw_message": text,
                 "sender": {"user_id": int(user), "nickname": name},
                 "_desktop_evidence": "observed_in_local_history"}
        if conversation.kind == "group":
            event["group_id"] = int(conversation.target_id)
        return event

    async def _receive(self):
        delay = self.interval
        offline_limit = max(self.interval, min(8.0, 8 * self.interval))
        while True:
            self.account_ready = await self._background(self._account_matches)
            if not self.account_ready:
                self.visible_scopes.clear()
                self.qq_verified.clear()
                await asyncio.sleep(delay)
                delay = min(offline_limit, 2 * delay)
                continue
            delay = self.interval
            if self.account_ready:
                for conversation in self.config.conversations:
                    scope = conversation.journal_scope
                    if scope in self.gaps or scope in self.failed:
                        continue
                    try:
                        snapshot = await self._background(self._poll, conversation)
                        self.qq_waiting.discard(scope)
                        if snapshot["status"] == "gap":
                            self.gaps.add(scope)
                            self.visible_scopes.discard(scope)
                            print("[原生 QQ] 可见历史出现缺口，保留游标", flush=True)
                            continue
                        if snapshot["status"] == "anchored":
                            await self._background(self._cursor, scope, snapshot["cursor"], snapshot.get("authors"))
                            self.visible_scopes.add(scope)
                            continue
                        self.visible_scopes.add(scope)
                        for entry in snapshot["events"]:
                            event = self._message(conversation, entry)
                            if event:
                                completion = asyncio.get_running_loop().create_future()
                                self.pending = (event["message_id"], completion)
                                await self.replies.put(event)
                                applied = await completion
                                self.pending = None
                                if not applied:
                                    self.failed.add(scope)
                                    self.visible_scopes.discard(scope)
                                    print("[原生 QQ] 接收处理失败，游标保留以供复查", flush=True)
                                    break
                            await self._background(self._cursor, scope, entry["cursor"], entry.get("authors"))
                        if scope not in self.failed and snapshot["status"] != "unchanged":
                            await self._background(self._cursor, scope, snapshot["cursor"], snapshot.get("authors"))
                    except DesktopError:
                        # Other configured conversations may be closed or on a different view.
                        self.visible_scopes.discard(scope)
                        self.qq_verified.discard(scope)
                        if conversation.qq_title is not None and scope not in self.qq_waiting:
                            self.qq_waiting.add(scope)
                            print("[原生 QQ] 等待会话资料卡或逐条发言者证据，保留游标", flush=True)
                    except (OSError, sqlite3.Error, ValueError) as exc:
                        self.failed.add(scope)
                        self.visible_scopes.discard(scope)
                        print("[原生 QQ] 收件状态无法验证 " + type(exc).__name__, flush=True)
            await asyncio.sleep(self.interval)

    async def _respond(self):
        while True:
            request = await self.requests.get()
            if not isinstance(request, dict):
                continue
            try:
                result = await self._background(self._action, request)
            except (DesktopError, OSError, sqlite3.Error, ValueError) as exc:
                print("[原生 QQ] 桌面动作结果不明 " + type(exc).__name__, flush=True)
                result = _result(1, wording="desktop action needs inspection")
            await self.replies.put({**result, "echo": request.get("echo")})

    def _action(self, request):
        action = request.get("action")
        params = request.get("params") or {}
        if not isinstance(params, dict):
            return _result(1400, wording="invalid action parameters")
        if action == "get_version_info":
            return _result(data={"app_name": "Qingyi native desktop", "app_version": "1",
                                 "protocol_version": "11"})
        if action == "get_native_workflows":
            return _result(data={key: plan["feature"] for key, plan in self.config.workflows.items()})
        if action == "run_native_workflow":
            key = params.get("id")
            if set(params) != {"id"} or not isinstance(key, str):
                return _result(1400, wording="a registered workflow ID is required")
            plan = self.config.workflows.get(key)
            if plan is None or not self._account_matches():
                return _result(1403, wording="the workflow or verified account is unavailable")
            outcome = workflow.run(self.driver, self.pid, plan, apply=True, state=self.state)
            code = {"unknown": 1, "not_submitted": 1403}.get(outcome["status"], 0)
            return _result(code, data=outcome)
        if action in ("get_login_info", "get_status"):
            self.account_ready = self._account_matches()
            if not self.account_ready:
                self.visible_scopes.clear()
            if action == "get_status":
                return _result(data={"online": self.native_ready, "good": self.native_ready,
                                     **self.diagnostics()})
            if not self.account_ready:
                return _result(1403, wording="desktop account is not verified")
            return _result(data={"user_id": int(self.config.self_id)})
        if action in ("can_send_image", "can_send_record"):
            return _result(data={"yes": False})
        if action not in ("send_private_msg", "send_group_msg", "send_msg"):
            return _result(1404, wording="unknown action")
        kind = (params.get("message_type") if action == "send_msg" else
                "private" if action == "send_private_msg" else "group")
        if kind not in ("private", "group"):
            return _result(1400, wording="unknown message type")
        target = str(params.get("user_id" if kind == "private" else "group_id") or "")
        conversation = self.conversations.get((kind, target))
        if not self.config.allow_send or conversation is None:
            return _result(1403, wording="desktop sending is disabled for this scope")
        if conversation.journal_scope in self.gaps | self.failed:
            return _result(1403, wording="desktop history requires reconciliation")
        self.account_ready = self._account_matches()
        if not self.account_ready:
            self.visible_scopes.clear()
        if not self.native_ready or conversation.journal_scope not in self.visible_scopes:
            return _result(1403, wording="the desktop conversation is not ready")
        message = params.get("message")
        if isinstance(message, list) and message:
            if any(not isinstance(s, dict) or s.get("type") != "text" or not isinstance(s.get("data"), dict)
                   or not isinstance(s["data"].get("text"), str) for s in message):
                return _result(1400, wording="desktop sending requires plain text segments")
            message = "".join(s["data"]["text"] for s in message)
        if (not isinstance(message, str) or not message.strip() or workflow.LINE_BREAK.search(message)
                or len(conversation.self_label + _SEPARATOR + message) > 4096 or "\x00" in message):
            return _result(1400, wording="desktop sending requires a bounded single line")
        echo = request.get("echo")
        if not isinstance(echo, str) or not echo:
            return _result(1400, wording="desktop sending requires a request identifier")
        operation_key = request.get("operation_key")
        if operation_key is not None and (not isinstance(operation_key, str) or
                                          not re.fullmatch(r"[a-zA-Z0-9_.:-]{1,128}", operation_key)):
            return _result(1400, wording="invalid desktop operation key")
        operation = "msg-" + _digest(echo if operation_key is None else "operation:" + operation_key)
        plan = conversation.outgoing(message, operation)
        try:
            if self._poll(conversation)["status"] in {"anchored", "gap"}:
                self.visible_scopes.discard(conversation.journal_scope)
                return _result(1403, wording="desktop conversation history requires reconciliation")
            if conversation.qq_title is not None:
                self.qq.verify_target(self.pid, conversation.qq_title, kind, conversation.target_id)
        except DesktopError:
            return _result(1403, wording="desktop conversation could not be verified before submission")

        def verify_receipt(observed, baseline_size):
            try:
                visible, authors = self._snapshot(conversation)
            except HistoryChanged:
                return False
            if visible != observed:
                return False
            old_count = len(self._lines(observed[:baseline_size]))
            added = zip(self._lines(observed)[old_count:], authors[old_count:])
            return sum(line == plan["expected"] and author == self.config.self_id
                       for line, author in added) == 1

        if conversation.qq_title is None:
            receipt = workflow.run(self.driver, self.pid, plan, apply=True, state=self.state,
                                   verify_receipt=verify_receipt)
        else:
            from .qq_linux import QQSendView
            receipt = workflow.run(QQSendView(self.qq, conversation), self.pid, plan, apply=True, state=self.state)
        if receipt["status"] == "verified" and receipt.get("evidence") == "receipt_observed":
            return _result(data={"message_id": _message_id(operation), "evidence": "local_history_observed"})
        if receipt["status"] == "not_submitted":
            return _result(1403, wording="desktop submission was rejected before sending")
        return _result(1, wording="desktop submission has no verified receipt")


@asynccontextmanager
async def connect(config_path, state_path):
    session = DesktopSession(load_config(config_path), state_path)
    try:
        yield await session.start()
    finally:
        await session.close()
