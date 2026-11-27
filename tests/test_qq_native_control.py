"""Cross-platform state machine tests with a synthetic driver."""

from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, call, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from desktop.qq_native.driver import DesktopError, change_field_and_verify


class NativeControlTests(unittest.TestCase):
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
