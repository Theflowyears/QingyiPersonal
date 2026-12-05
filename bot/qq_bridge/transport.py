"""OneBot event dispatch, API receipts and connection-bound tasks."""

import asyncio
import conversation_delivery
import json
import os
import uuid
from . import history as qq_history
from . import settings as qq_settings


# 后台任务池：asyncio.create_task 的返回值必须留个引用，
# 否则任务可能在跑到一半时被垃圾回收，表现就是"说了要唱，然后没了"。
_BG_TASKS = set()


def _spawn(coro):
    """安全地起一个后台任务，跑完自动从池里移除。"""
    if len(_BG_TASKS) >= 32:
        coro.close()
        print("[后台任务] 等待任务达到上限，本轮不调度", flush=True)
        return None
    t = asyncio.create_task(coro)
    _BG_TASKS.add(t)
    def finished(task):
        _BG_TASKS.discard(task)
        if not task.cancelled() and task.exception():
            print("[后台任务失败] " + type(task.exception()).__name__, flush=True)
    t.add_done_callback(finished)
    return t


# 忽略这些群成员/系统机器人，避免 @ Q群管家


def is_ignored_sender(event):
    user_id = str(event.get("user_id", ""))

    if user_id in qq_settings.IGNORE_USER_IDS:
        return True

    sender = event.get("sender") or {}
    nickname = ""
    card = ""

    if isinstance(sender, dict):
        nickname = str(sender.get("nickname") or "")
        card = str(sender.get("card") or "")

    display = nickname + " " + card

    for name in qq_settings.IGNORE_SENDER_NAMES:
        if name and name in display:
            return True

    return False


AUTO_QUOTE_REPLY = os.getenv("AUTO_QUOTE_REPLY", "1").strip() != "0"


async def get_onebot_msg(ws, message_id, send_lock=None):
    """主动读取某条消息详情（get_msg）。返回 data dict 或 None。

    WS 是单工双向，这里发命令后短暂等待匹配 echo 的回包；主事件循环也在读同一 socket，
    为避免抢读，用极短超时且只在指令场景调用。
    """
    import asyncio
    echo = str(uuid.uuid4())
    payload = {"action": "get_msg", "params": {"message_id": int(message_id)}, "echo": echo}
    try:
        async with (send_lock or asyncio.Lock()):
            await ws.send(json.dumps(payload, ensure_ascii=False))
        # 回包由 runtime 的接收循环处理，这里不阻塞抢读；NapCat 对 get_msg 的响应会作为普通帧到达。
        return echo
    except Exception as e:
        print(f"[get_msg 发送失败] {e}", flush=True)
        return None


# ===== 群存活检测：群没了就把它的数据清干净 =====
_API_WAIT = {}      # echo -> asyncio.Future
_SELF_QQ_ID = None
_BRIDGE_WS = {"ws": None}   # 当前连接，给后台巡检用


def _handle_api_reply(event):
    """接管 OneBot 的 API 回包（没有 post_type 的那种）。"""
    echo = str(event.get("echo") or "")
    # 我们自己发的消息带 act-<id>：这里才是「Bot 真的接受了」的唯一证据。
    # 它依然不等于「对方看到了」——那个状态保持 unknown，不替她编。
    if echo.startswith("act-"):
        try:
            import self_model as _sm
            _sm.mark_action(
                echo[4:], conversation_delivery.receipt_status(event),
                result=str(event.get("wording") or event.get("message") or event.get("retcode"))[:80])
        except Exception:
            pass
    fut = _API_WAIT.pop(echo, None)
    if fut and not fut.done():
        try:
            fut.set_result(event)
        except Exception:
            pass


async def onebot_call(ws, action, params=None, timeout=15, *, operation_key=None):
    """发一条 API 命令并等回包。拿不到就返回 None。"""
    import asyncio
    echo = "api-" + str(uuid.uuid4())
    loop = asyncio.get_event_loop()
    fut = loop.create_future()
    _API_WAIT[echo] = fut
    try:
        payload = {"action": action, "params": params or {}, "echo": echo}
        if operation_key is not None:
            payload["operation_key"] = operation_key
        async with qq_history.send_lock:
            await ws.send(json.dumps(payload, ensure_ascii=False))
        reply = await asyncio.wait_for(fut, timeout=timeout)
        return reply
    except Exception as e:
        print("[API] %s 失败 %s" % (action, type(e).__name__), flush=True)
        return None
    finally:
        _API_WAIT.pop(echo, None)


async def handle_event(ws, event):
    from . import group_ingress as qq_group_ingress
    from . import private_ingress as qq_private_ingress

    _BRIDGE_WS["ws"] = ws

    # OneBot 的 API 回包没有 post_type，先在这里截住
    if "post_type" not in event and "echo" in event:
        _handle_api_reply(event)
        return

    if event.get("post_type") != "message":
        return

    message_type = event.get("message_type")

    if message_type == "group":
        await qq_group_ingress.handle_group_message(ws, event)
        return

    if message_type == "private":
        # 运维通道必须在 handle_private_message 之前截：那之后就会写
        # self_model/trigger_ledger/proactive_dm，主人的 /ops 指令会变成
        # 她记忆里"主人对我说的话"。这条顺序有回归锁钉着。
        import ops_channel
        if await ops_channel.intercept(ws, event):
            return
        await qq_private_ingress.handle_private_message(ws, event)
        return
