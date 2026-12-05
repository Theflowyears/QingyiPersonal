"""Compatibility entry point for the QQ bridge and Web/PWA worker."""

import asyncio
from collections import ChainMap
import sys
from types import ModuleType

import ceylan_runtime
import websockets
from reply_text import (
    _strip_transcript_meta, _text_is_echo, _transcript_echo, limit_tone_particles,
)

from qq_bridge import (
    autonomy, commands, delivery, direct_ingress, generation, group_activity,
    group_context, group_ingress, history, lookup, maintenance, memory_workers,
    private_ingress, prompting, recovery, settings, tool_requests, transport,
    video, vision, voice, workers,
)


# Existing callers import this module, and older integrations replace globals here.
# Keep that entry point connected to the owning module. Submodules use direct imports.
_MODULES = (
    settings, history, delivery, transport, prompting, tool_requests, vision,
    group_context, memory_workers, voice, video, group_activity, lookup, autonomy,
    generation, commands, recovery, private_ingress, group_ingress, direct_ingress,
    maintenance, workers,
)
_OWNERS = {}
for _module in _MODULES:
    for _name in vars(_module):
        if not _name.startswith(("__", "qq_")):
            _OWNERS.setdefault(_name, []).append(_module)


class _BridgeModule(ModuleType):
    def __getattr__(self, name):
        for module in _OWNERS.get(name, ()):
            if name in vars(module):
                return vars(module)[name]
        raise AttributeError(name)

    def __setattr__(self, name, value):
        if name in _OWNERS and name not in vars(self):
            for module in _OWNERS[name]:
                setattr(module, name, value)
        else:
            super().__setattr__(name, value)

    def __delattr__(self, name):
        if name in _OWNERS and name not in vars(self):
            for module in _OWNERS[name]:
                if name in vars(module):
                    delattr(module, name)
        else:
            super().__delattr__(name)


async def main():
    history.load_histories()
    prompting._load_last_talk()
    prompting._load_chat_seen()
    # 预热记忆索引，避免首轮请求等待它建好。
    try:
        import group_memory_store
        import knowledge_base
        group_memory_store._ensure_index()
        knowledge_base.load()
    except Exception as exc:
        print('[预热] 索引预热失败 ' + type(exc).__name__, flush=True)
    history.load_private_memory()
    # Keep runtime lookups live when startup or recovery rebinds a cache.
    await ceylan_runtime.run_bridge(ChainMap(globals(), *(vars(module) for module in _MODULES)))


_bridge = sys.modules[__name__]
_bridge.__class__ = _BridgeModule
if __name__ == "__main__":
    sys.modules["qq_openclaw_bridge"] = _bridge
    asyncio.run(main())
