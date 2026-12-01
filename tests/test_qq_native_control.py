"""Cross-platform state machine tests with a synthetic driver."""

from contextlib import ExitStack
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, call, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from desktop.qq_native.driver import DesktopError, change_field_and_verify
from desktop.qq_native.linux import LinuxDriver
from desktop.qq_native.qq_linux import Bubble, QQHistory, _Control


class NativeControlTests(unittest.TestCase):
    def test_linux_qq_draft_reads_the_single_accessible_paragraph(self):
        driver = LinuxDriver.__new__(LinuxDriver)
        editor, paragraph = 1, 2
        driver.release = Mock()
        driver.text = Mock(side_effect=lambda node: node)
        driver.text_count = Mock(side_effect=lambda node: 1 if node == editor else 5)
        driver.read = Mock(side_effect=lambda node, *_: "\ufffc" if node == editor else "hello")
        driver.role = Mock(return_value="paragraph")
        driver.child_count = Mock(return_value=1)
        driver.child_at = Mock(return_value=paragraph)
        driver._call = Mock(side_effect=lambda fn, *args: fn(*args))
        driver._string = driver._call
        driver._public_attribute = Mock(return_value="ProseMirror ExEditor-qq-msg-editor")
        with ExitStack() as refs:
            self.assertEqual(driver._read_node(refs, editor), "hello")
            driver.child_count.return_value = 2
            self.assertEqual(driver._read_node(refs, editor), "\ufffc")

    def test_existing_value_never_invokes(self):
        driver = Mock()
        driver.request.return_value = "current"
        self.assertFalse(change_field_and_verify(driver, 900, "current"))
        driver.request.assert_called_once_with(900, "read", "Result")

    def test_unverified_input_stops_before_invocation(self):
        driver = Mock()
        driver.request.side_effect = ["old", None, "wrong"]
        with self.assertRaisesRegex(DesktopError, "before applying"):
            change_field_and_verify(driver, 900, "new")
        self.assertEqual(driver.request.call_args_list, [
            call(900, "read", "Result"), call(900, "write", "Input", "new"),
            call(900, "read", "Input"),
        ])

    def test_missing_confirmation_never_reinvokes(self):
        driver = Mock()
        driver.request.side_effect = ["old", None, "new", None, "old"]
        with patch("desktop.qq_native.driver.time.monotonic", side_effect=[0, 3]):
            with self.assertRaisesRegex(DesktopError, "resulting value could not be verified"):
                change_field_and_verify(driver, 900, "new")
        self.assertEqual(driver.request.call_args_list.count(call(900, "invoke", "Apply")), 1)


class QQHistoryTests(unittest.TestCase):
    @staticmethod
    def node(pointer, role, classes, *children):
        return _Control(pointer, role, frozenset(classes.split()), list(children))

    def test_inbound_direction_on_body_and_system_notices(self):
        node = self.node
        notice = node(8, "section", "message", node(9, "section", "gray-tip-message"))
        body = node(5, "section", "container--others", node(6, "section", "mix-message__inner",
                                                         node(7, "static", "")))
        inbound = node(2, "section", "message", node(3, "section", "message-container",
                                    node(4, "section", "avatar-span"), body))
        attachment = node(10, "section", "message", node(11, "section", "message-container message-container--self",
                                       node(12, "image", "file-message")))
        view = node(1, "embedded", "chat-msg-area__vlist", notice, inbound, attachment)
        driver = Mock()
        driver._string.side_effect = lambda fn, pointer: fn(pointer)
        driver.control_name.side_effect = lambda pointer: "发言者" if pointer == 4 else ""
        driver.control_id.return_value = ""
        driver._read_node.return_value = "第一行\n第二行"
        with ExitStack() as refs:
            observed = QQHistory(driver)._read(refs, view)
        self.assertEqual(observed, [(Bubble("incoming", "第一行\n第二行", "发言者", ""), inbound.children[0].children[0]),
                                    (Bubble("outgoing", None, "", ""), None)])

    def test_profile_requires_one_exact_number_inside_its_uid_control(self):
        node = self.node
        field = node(3, "section", "buddy-profile__header-uid",
                     node(4, "static", ""), node(5, "static", ""))
        root = node(1, "frame", "", node(2, "section", "buddy-profile", field))
        driver = Mock()
        texts = {3: "账户 85001 其他", 4: "85001", 5: "普通标签"}
        driver._read_node.side_effect = lambda _, pointer: texts[pointer]
        with ExitStack() as refs:
            self.assertEqual(QQHistory(driver)._profile_id(refs, [root]), "85001")
            texts[5] = "85002"
            self.assertIsNone(QQHistory(driver)._profile_id(refs, [root]))
