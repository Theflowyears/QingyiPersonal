"""Verify scoped QQ text conversations through the Linux accessibility tree."""

from contextlib import ExitStack
from dataclasses import dataclass
import hashlib
import json
import re
import time

from .driver import DesktopError, DesktopNotInvoked
from .linux import _InvokeUncertain


_HEADER = "chat-header__contact-name"
_VIEWPORT = "chat-msg-area__vlist"
_PROFILE = "buddy-profile"
_PROFILE_ID = "buddy-profile__header-uid"
_EDITOR = "ExEditor-qq-msg-editor"
_SEND = "send-msg"
_ACCOUNT_NUMBER = re.compile(r"(?:(?:QQ\s*(?:号(?:码)?)?|群号)\s*[:：]?\s*)?([1-9][0-9]{0,15})")
_SIDES = {"container--self": "outgoing", "message-container--self": "outgoing",
          "container--others": "incoming", "message-container--others": "incoming"}
_MAX_BUBBLES = 120
_MAX_BODY = 4096


def outgoing_receipt(text):
    return hashlib.sha256(json.dumps(["outgoing", text], ensure_ascii=True).encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Bubble:
    direction: str
    text: str | None
    author_label: str
    identity: str


@dataclass
class _Control:
    pointer: int
    role: str
    classes: frozenset
    children: list

    def walk(self):
        yield self
        for child in self.children:
            yield from child.walk()


class QQHistory:
    """The profile opens only for an explicitly selected chat or message avatar."""

    def __init__(self, driver, *, settle=1.2):
        self.driver = driver
        self.settle = settle

    def _tree(self, refs, pid):
        driver = self.driver
        desktop = driver._own(refs, driver.desktop(0))
        if not desktop:
            raise DesktopError("The QQ accessibility desktop disappeared.")
        count = 0

        def read(pointer, depth):
            nonlocal count
            if depth > 90 or count >= driver.scan_limit:
                raise DesktopError("The QQ accessibility tree was incomplete.")
            count += 1
            return _Control(pointer, driver._string(driver.role, pointer),
                            frozenset(driver._public_attribute(pointer, b"class").split()),
                            [read(child, depth + 1) for child in driver._children(refs, pointer)
                             if driver._call(driver.process, child) == pid])

        return [read(root, 0) for root in driver._children(refs, desktop)
                if driver._call(driver.process, root) == pid]

    def _label(self, item):
        return self.driver._string(self.driver.control_name, item.pointer)

    def _view(self, roots, title, kind):
        windows = [item for root in roots for item in root.walk() if item.role == "frame"]
        matched = []
        for window in windows:
            controls = list(window.walk())
            headers = [item for item in controls if _HEADER in item.classes and item.role == "push button"
                       and self._label(item) == title]
            if not headers:
                continue
            histories = [item for item in controls if _VIEWPORT in item.classes]
            group = any("group-member-list__wrapper" in item.classes for item in controls)
            if len(headers) != 1 or len(histories) != 1 or group != (kind == "group"):
                raise DesktopError("The titled QQ window has an ambiguous conversation layout.")
            matched.append((headers[0], histories[0], window))
        if len(matched) != 1:
            raise DesktopError("The selected QQ conversation window is missing or ambiguous.")
        return matched[0]

    def _read(self, refs, viewport):
        driver = self.driver
        observed = []
        for message in viewport.walk():
            if "message" not in message.classes:
                continue
            nodes = list(message.walk())
            containers = [item for item in nodes if "message-container" in item.classes]
            if not containers:
                # QQ also wraps date dividers and system notices as message rows.
                if any({"message__timestamp", "gray-tip-message"} & item.classes for item in nodes):
                    continue
                raise DesktopError("An unrecognized QQ history row interrupted the visible timeline.")
            if len(containers) != 1 or len(observed) >= _MAX_BUBBLES:
                raise DesktopError("The QQ message list was incomplete or ambiguous.")
            nodes = list(containers[0].walk())
            sides = {_SIDES[cls] for item in nodes for cls in item.classes if cls in _SIDES}
            if len(sides) != 1:
                raise DesktopError("The direction of a QQ message was ambiguous.")
            avatars = [item for item in nodes if "avatar-span" in item.classes and self._label(item)]
            avatar = avatars[0] if len(avatars) == 1 else None
            label = self._label(avatar) if avatar else ""
            bodies = [item for item in nodes if "mix-message__inner" in item.classes]
            text = None
            if len(bodies) == 1:
                body = bodies[0]
                leaves = list(body.walk())
                if all(item.role in {"section", "paragraph", "static", "text"} for item in leaves):
                    value = driver._read_node(refs, body.pointer)
                    if value.strip() and 0 < len(value) <= _MAX_BODY and "\ufffc" not in value and "\x00" not in value:
                        text = value
            # Read an accessibility ID only. An absent ID is common on virtualized QQ rows.
            identity = driver._string(driver.control_id, message.pointer)
            if len(identity) > 128:
                identity = ""
            observed.append((Bubble(sides.pop(), text, label, identity), avatar))
        return observed

    def _profile_id(self, refs, roots):
        driver = self.driver
        cards = [item for root in roots for item in root.walk() if _PROFILE in item.classes]
        if len(cards) != 1:
            return None
        fields = [item for item in cards[0].walk() if _PROFILE_ID in item.classes]
        if len(fields) != 1:
            return None
        numbers = set()
        field = fields[0]
        for item in field.walk():
            if item is field or item.role in {"static", "text"}:
                matched = _ACCOUNT_NUMBER.fullmatch(driver._read_node(refs, item.pointer).strip())
                if matched:
                    numbers.add(matched[1])
        return numbers.pop() if len(numbers) == 1 else None

    def _sample(self, refs, pid, title, kind):
        roots = self._tree(refs, pid)
        header, view, _ = self._view(roots, title, kind)
        return roots, header, self._read(refs, view)

    def _wait_for_profile(self, pid, title, kind, expected, evidence):
        deadline = time.monotonic() + self.settle
        while True:
            with ExitStack() as refs:
                roots, _, messages = self._sample(refs, pid, title, kind)
                if tuple(bubble for bubble, _ in messages) != evidence:
                    raise DesktopError("QQ chat history moved during profile verification.")
                if self._profile_id(refs, roots) == expected:
                    return
            if time.monotonic() >= deadline:
                raise DesktopError("The exact QQ number was not displayed by the selected profile.")
            time.sleep(0.12)

    def verify_target(self, pid, title, kind, target):
        with ExitStack() as refs:
            _, header, messages = self._sample(refs, pid, title, kind)
            evidence = tuple(bubble for bubble, _ in messages)
            self.driver._operate(refs, header.pointer, "invoke", "")
        self._wait_for_profile(pid, title, kind, target, evidence)
        return evidence

    def snapshot(self, pid, title, kind, target):
        with ExitStack() as refs:
            roots, _, messages = self._sample(refs, pid, title, kind)
            if self._profile_id(refs, roots) != target:
                raise DesktopError("The exact conversation number is not visible in its QQ profile.")
            return tuple(bubble for bubble, _ in messages)

    def verify_group_author(self, pid, title, target, expected_history, index, expected_author):
        """Follow the selected message's avatar, then restore the verified conversation profile."""
        if expected_author == target:
            raise DesktopError("The group and author numbers overlap in the profile controls.")
        if not 0 <= index < len(expected_history):
            raise DesktopError("The expected group message is no longer in its visible history.")
        with ExitStack() as refs:
            roots, _, messages = self._sample(refs, pid, title, "group")
            if self._profile_id(refs, roots) != target or tuple(bubble for bubble, _ in messages) != expected_history:
                raise DesktopError("The group changed before its message avatar could be verified.")
            bubble, avatar = messages[index]
            if bubble.direction != "incoming" or bubble.text is None or not bubble.author_label or avatar is None:
                raise DesktopError("The group message has no unique readable sender avatar.")
            self.driver._operate(refs, avatar.pointer, "invoke", "")
        try:
            self._wait_for_profile(pid, title, "group", expected_author, expected_history)
        finally:
            if self.verify_target(pid, title, "group", target) != expected_history:
                raise DesktopError("The group changed before sender verification finished.")


class QQSendView:
    """Expose one already verified editor to the existing durable workflow."""

    editor = "class:" + _EDITOR
    send = "class:" + _SEND

    def __init__(self, history, conversation):
        self.history = history
        self.driver = history.driver
        self.conversation = conversation
        self.account = conversation.view["account"]
        self.target = conversation.view["target"]
        self.receipt = conversation.view["receipt"]

    def _check_account(self, pid):
        if self.driver.request(pid, "read", self.account["control"]) != self.account["equals"]:
            raise DesktopError("The QQ account changed during submission.")

    def _history_receipt(self, bubbles):
        parts = []
        for bubble, _ in bubbles:
            if bubble.direction == "outgoing" and bubble.text is not None:
                token = outgoing_receipt(bubble.text)
            else:
                row = [bubble.direction, bubble.text, bubble.author_label, bubble.identity]
                token = hashlib.sha256(json.dumps(row, ensure_ascii=True).encode("utf-8")).hexdigest()
            parts.append(token + "\n")
        return "".join(parts)

    def request(self, pid, operation, selector, value="", *, guards=None):
        try:
            return self._operate(pid, operation, selector, value, guards or {})
        except _InvokeUncertain:
            raise
        except DesktopError as exc:
            if operation == "invoke":
                raise DesktopNotInvoked(str(exc)) from exc
            raise

    def _operate(self, pid, operation, selector, value, guards):
        if (guards.get(self.account["control"]) != self.account["equals"]
                or guards.get(self.target["control"]) != self.target["equals"]):
            raise DesktopError("The QQ send workflow omitted its identity guards.")
        self._check_account(pid)
        with ExitStack() as refs:
            roots = self.history._tree(refs, pid)
            _, viewport, window = self.history._view(roots, self.conversation.qq_title, self.conversation.kind)
            if self.history._profile_id(refs, [window]) != self.conversation.target_id:
                raise DesktopError("The send window does not show its exact QQ conversation number.")
            if selector == self.receipt and operation == "read":
                return self._history_receipt(self.history._read(refs, viewport))
            editors = [node for node in window.walk() if _EDITOR in node.classes and node.role in {"entry", "section"}]
            if len(editors) != 1:
                raise DesktopError("The QQ editor was missing or ambiguous.")
            editor = editors[0]
            draft = self.driver._read_node(refs, editor.pointer)
            if selector == self.editor:
                if operation == "read":
                    return draft
                if operation == "write":
                    if draft.strip() or "\ufffc" in draft:
                        raise DesktopError("The QQ conversation already has an unsent draft.")
                    self._check_account(pid)
                    def check_scope():
                        self._check_account(pid)
                        with ExitStack() as latest:
                            tree = self.history._tree(latest, pid)
                            _, _, active_window = self.history._view(
                                tree, self.conversation.qq_title, self.conversation.kind)
                            if (self.history._profile_id(latest, [active_window]) != self.conversation.target_id
                                    or not any(node.pointer == editor.pointer for node in active_window.walk())):
                                raise DesktopError("The QQ editor changed while taking focus.")

                    self.driver.write_qq_editor(refs, editor.pointer, pid, value, check_scope)
                    return
            if selector != self.send or operation != "invoke":
                raise DesktopError("Unexpected QQ editor operation.")
            current = self._history_receipt(self.history._read(refs, viewport))
            if not draft or guards.get(self.editor) != draft or guards.get(self.receipt) != current:
                raise DesktopError("The QQ draft or history changed before submission.")
            buttons = [node for node in window.walk() if _SEND in node.classes and node.role == "push button"]
            if len(buttons) != 1:
                raise DesktopError("The QQ send button was missing or ambiguous.")
            self._check_account(pid)
            self.driver._operate(refs, buttons[0].pointer, "invoke", "")
