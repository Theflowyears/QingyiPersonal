"""Regression checks for the split bridge's runtime and compatibility wiring."""

import ast
from collections import defaultdict
from pathlib import Path
import unittest
from unittest.mock import AsyncMock, patch

import qq_openclaw_bridge as bridge
from qq_bridge import direct_ingress, generation, group_ingress, history, private_ingress, transport


class BridgeModulesTests(unittest.IsolatedAsyncioTestCase):
    async def test_runtime_receives_live_cache_and_all_ingress_handlers(self):
        original = history.group_message_cache
        restored = defaultdict(list, {"42": [{"text": "已恢复"}]})

        async def run_worker(bindings):
            self.assertIs(bindings["handle_event"], transport.handle_event)
            self.assertIs(bindings["handle_group_message"], group_ingress.handle_group_message)
            self.assertIs(bindings["handle_private_message"], private_ingress.handle_private_message)
            self.assertIs(bindings["direct_chat_worker"], direct_ingress.direct_chat_worker)
            self.assertIs(bindings["group_message_cache"], original)
            with patch.object(history, "group_message_cache", restored):
                self.assertIs(bindings["group_message_cache"], restored)
                self.assertIs(bridge.group_message_cache, restored)

        with (
            patch.object(history, "load_histories"),
            patch.object(history, "load_private_memory"),
            patch.object(bridge, "_load_last_talk"),
            patch.object(bridge, "_load_chat_seen"),
            patch("group_memory_store._ensure_index"),
            patch("knowledge_base.load"),
            patch.object(bridge.ceylan_runtime, "run_bridge", side_effect=run_worker) as run,
        ):
            await bridge.main()
        run.assert_awaited_once()

    async def test_dispatch_uses_distinct_qq_routes_and_intercepts_operations(self):
        socket = object()
        group = {"post_type": "message", "message_type": "group", "group_id": "42"}
        private = {"post_type": "message", "message_type": "private", "user_id": "73"}
        ops = {**private, "raw_message": "/ops"}
        with (
            patch.dict(transport._BRIDGE_WS, ws=None),
            patch.object(bridge, "handle_group_message", new_callable=AsyncMock) as on_group,
            patch.object(bridge, "handle_private_message", new_callable=AsyncMock) as on_private,
            patch("ops_channel.intercept", side_effect=[True, False]) as intercept,
        ):
            await bridge.handle_event(socket, group)
            await transport.handle_event(socket, ops)
            on_private.assert_not_awaited()
            await transport.handle_event(socket, private)
            self.assertIs(transport._BRIDGE_WS["ws"], socket)
        on_group.assert_awaited_once_with(socket, group)
        on_private.assert_awaited_once_with(socket, private)
        self.assertEqual(intercept.await_count, 2)

    async def test_direct_chat_uses_shared_generation_without_qq_socket(self):
        async def process_requests(dependencies):
            self.assertIs(dependencies["ask_openclaw"], generation.ask_openclaw)
            self.assertIs(dependencies["pending_deliveries"], bridge._PENDING_DELIVERIES)
            return "handled"

        with (
            patch.dict(transport._BRIDGE_WS, ws=None),
            patch("direct_chat_handler.process_requests", side_effect=process_requests),
        ):
            self.assertEqual(await direct_ingress.process_direct_chat_requests(), "handled")

    def test_split_modules_do_not_depend_on_entry_point(self):
        for path in Path(transport.__file__).parent.glob("*.py"):
            with self.subTest(module=path.name):
                for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                    if isinstance(node, ast.Import):
                        self.assertNotIn("qq_openclaw_bridge", {name.name for name in node.names})
                    elif isinstance(node, ast.ImportFrom):
                        self.assertNotEqual(node.module, "qq_openclaw_bridge")
