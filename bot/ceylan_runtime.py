"""Bounded concurrency and block-list safeguards for the existing bridge."""
import asyncio
from collections import OrderedDict
from contextlib import asynccontextmanager, nullcontext
from functools import wraps
import inspect
import json
import os
from pathlib import Path
import tempfile
import time
from project_config import BLOCKED_GROUP_IDS

BLOCKED = set(BLOCKED_GROUP_IDS)
NAMESPACE = {}
MODEL_LIMIT = asyncio.Semaphore(max(1,min(8,int(os.getenv('CEYLAN_MODEL_CONCURRENCY','2')))))
RECOVERY_MODEL_LIMIT = asyncio.Semaphore(1)
MAX_PENDING = max(8,min(512,int(os.getenv('CEYLAN_MAX_PENDING','128'))))
EXTRA_TASKS = set()
LOCKS = {}
SEEN = OrderedDict()
LAST_MESSAGE = None
LAST_PATROL = None
DATA_DIR = Path(os.getenv('DATA_DIR', './data'))
DATA_DIR.mkdir(parents=True, exist_ok=True)
SNAPSHOT = Path(os.getenv('CEYLAN_BOT_SNAPSHOT', str(DATA_DIR / 'runtime-status.json')))


def blocked(group):
    return str(group).strip() in BLOCKED


def purge():
    for key in ('group_message_cache','group_image_cache','group_message_seq','group_last_periodic_seq','periodic_answer_fingerprints','group_memory_summary','group_memory_last_seq','group_memory_last_update_ts'):
        mapping=NAMESPACE.get(key,{})
        for gid in list(mapping):
            if blocked(gid):mapping.pop(gid,None)
    histories=NAMESPACE.get('histories',{})
    for key in list(histories):
        if any(str(key).startswith('group-'+gid+'-') for gid in BLOCKED):histories.pop(key,None)


def guard(default=None):
    def decorate(fn):
        sig=inspect.signature(fn)
        def denied(args,kwargs):
            bound=sig.bind(*args,**kwargs).arguments
            group=bound.get('group_id')
            event=bound.get('event')
            if isinstance(event,dict):group=event.get('group_id',group)
            return group is not None and blocked(group)
        if inspect.iscoroutinefunction(fn):
            @wraps(fn)
            async def wrapper(*args,**kwargs):
                if denied(args,kwargs):return default
                return await fn(*args,**kwargs)
        else:
            @wraps(fn)
            def wrapper(*args,**kwargs):
                if denied(args,kwargs):return default
                return fn(*args,**kwargs)
        return wrapper
    return decorate


def state_io(fn):
    @wraps(fn)
    def wrapper(*args,**kwargs):
        purge()
        result=fn(*args,**kwargs)
        purge()
        return result
    return wrapper


def limit_model(fn):
    @wraps(fn)
    async def wrapper(*args,**kwargs):
        from reply_latency import current, model_timing

        timing = model_timing.get()
        started = time.monotonic() if timing is not None else None
        turn = current()
        async with (RECOVERY_MODEL_LIMIT if turn is not None and turn.recovering else nullcontext()):
            try:
                await MODEL_LIMIT.acquire()
            finally:
                if timing is not None:
                    timing.model_wait += time.monotonic() - started
            try:
                return await fn(*args,**kwargs)
            finally:
                MODEL_LIMIT.release()
    return wrapper


@asynccontextmanager
async def conversation_lock(key):
    entry=LOCKS.setdefault(key,[asyncio.Lock(),0])
    entry[1]+=1
    try:
        async with entry[0]:yield
    finally:
        entry[1]-=1
        if entry[1]==0:LOCKS.pop(key,None)


def serial_history(fn):
    @wraps(fn)
    async def wrapper(user_key,*args,**kwargs):
        async with conversation_lock(user_key):
            return await fn(user_key,*args,**kwargs)
    return wrapper


def spawn_task(coro):
    if len(EXTRA_TASKS)>=32:
        coro.close()
        return None
    task=asyncio.create_task(coro)
    EXTRA_TASKS.add(task)
    def done(t):
        EXTRA_TASKS.discard(t)
        if not t.cancelled():
            e=t.exception()
            if e:print('[后台任务失败] '+type(e).__name__,flush=True)
    task.add_done_callback(done)
    return task


def accepted(event, *, deduplicate=True):
    if not isinstance(event,dict) or event.get('post_type')!='message':return False
    if event.get('message_type') not in ('group','private'):return False
    if blocked(event.get('group_id','')):return False
    if str(event.get('user_id',''))==str(event.get('self_id','')):return False
    mid=event.get('message_id')
    if mid is None or not deduplicate:return True
    now=time.monotonic()
    while SEEN and (len(SEEN)>4096 or next(iter(SEEN.values()))<now-600):SEEN.popitem(last=False)
    key=(str(event.get('self_id')),event.get('message_type'),str(event.get('group_id')),str(event.get('user_id')),str(mid))
    if key in SEEN:return False
    SEEN[key]=now
    return True


def snapshot():
    purge()
    memory=NAMESPACE.get('group_memory_summary',{})
    data={'memory':'enabled','memory_count':sum(bool(v) for v in memory.values()),'patrol':'enabled',
          'last_message':LAST_MESSAGE,'last_patrol':LAST_PATROL,
          'snapshot_at':time.time(),'blocklist_enabled':bool(BLOCKED),
          'blocked_group_count':len(BLOCKED)}
    temp=None
    try:
        with tempfile.NamedTemporaryFile('w',dir=SNAPSHOT.parent,prefix='.runtime-',delete=False,encoding='utf-8') as f:
            temp=f.name
            json.dump(data,f,ensure_ascii=False)
        os.replace(temp,SNAPSHOT)
    except OSError as e:
        print('[状态快照失败] '+type(e).__name__,flush=True)
    finally:
        if temp and os.path.exists(temp):os.unlink(temp)


# Web 控制台直接读取的本地状态文件（与 website/app.py 的 BOT_STATUS_FILE 对齐）
WEB_STATUS_FILE = Path(os.getenv('CEYLAN_BOT_STATUS_FILE', str(DATA_DIR / 'bot_status.json')))


def write_web_status():
    """把机器人运行态写入 web 可读的 bot_status.json，让 /admin/bot 显示“已连接”。

    同机部署时 web 直接读这个共享文件即可判活，无需 HTTP 心跳回传。
    """
    from datetime import datetime, timezone
    memory = NAMESPACE.get('group_memory_summary', {})
    try:
        groups = len(NAMESPACE.get('group_message_cache', {}))
    except Exception:
        groups = 0
    try:
        import napcat_channel
        ob_metrics = napcat_channel.channel.metrics()
    except Exception:
        ob_metrics = {"connected": bool(_active_online_flag())}
    try:
        import onebot_transport
        tcfg = onebot_transport.load_config()
    except Exception:
        tcfg = {"backend_mode": "auto", "backend_name": "OneBot v11", "redacted_url": ""}
    data = {
        'received_at': datetime.now(timezone.utc).isoformat(),
        'online': bool(_active_online_flag()),
        'bridge': 'online' if _active_online_flag() else 'unknown',
        'napcat': 'online' if _active_online_flag() and tcfg.get('backend_mode') != 'native' else 'unknown',
        'direct_chat': 'online',
        'transport': {
            'mode': tcfg.get('backend_mode', 'auto'),
            'backend': tcfg.get('backend_name', 'OneBot v11'),
            'endpoint': tcfg.get('redacted_url', ''),
            'online': bool(_active_online_flag()),
            'reconnect_count': ob_metrics.get('reconnect_count', 0),
            'last_rx_age_sec': ob_metrics.get('last_rx_age_sec'),
            'version': ob_metrics.get('version_info') or {},
            'capabilities': ob_metrics.get('capabilities') or {},
        },
        'model': os.getenv('LLM_TEXT_MODEL', '') or None,
        'memory': 'enabled',
        'memory_count': sum(bool(v) for v in memory.values()),
        'patrol': 'enabled',
        'last_message': LAST_MESSAGE,
        'last_patrol': LAST_PATROL,
        'groups': groups,
    }
    if tcfg.get('backend_mode') == 'native':
        data['transport']['desktop'] = ob_metrics.get('desktop', {})
    temp = None
    try:
        WEB_STATUS_FILE.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile('w', dir=str(WEB_STATUS_FILE.parent), prefix='.bs-', delete=False, encoding='utf-8') as f:
            temp = f.name
            json.dump(data, f, ensure_ascii=False)
        os.replace(temp, WEB_STATUS_FILE)
    except OSError as e:
        print('[web状态写入失败] ' + type(e).__name__, flush=True)
    finally:
        if temp and os.path.exists(temp):
            try:
                os.unlink(temp)
            except OSError:
                pass


def _active_online_flag():
    """当前 OneBot 是否连着：用 napcat_channel.channel.connected。"""
    try:
        import napcat_channel
        return bool(napcat_channel.channel.connected)
    except Exception:
        return False


_VALENCE_DRAIN = {"running": False}
_VALENCE_TASKS = set()


async def drain_valence_candidates():
    """把新登记的效价候选交给小模型标注；一次五条，完成后同步进实时情绪内核。"""
    if _VALENCE_DRAIN["running"]:
        return
    _VALENCE_DRAIN["running"] = True
    try:
        import valence_candidates
        r = await valence_candidates.drain(limit=5)
        if r.get("judged"):
            try:
                import affect_engine
                affect_engine.current_affect(sync_candidates=True)
            except Exception:
                pass
        if r.get("judged") or r.get("errors"):
            print("[效价候选] 标注 %d 条，失败 %d，待 %d"
                  % (r.get("judged", 0), r.get("errors", 0), r.get("pending", 0)),
                  flush=True)
    except Exception as exc:
        print("[效价候选] 后台标注失败 " + type(exc).__name__ + ": "
              + str(exc)[:80], flush=True)
    finally:
        _VALENCE_DRAIN["running"] = False


async def poll_emotion_shadow():
    import emotion_shadow
    result = await asyncio.to_thread(emotion_shadow.tick)
    # 候选账本与影子状态完全分开：这里只标注、只记账，不推进效价。
    _vt = asyncio.create_task(drain_valence_candidates())
    _VALENCE_TASKS.add(_vt)
    _vt.add_done_callback(_VALENCE_TASKS.discard)
    last = getattr(poll_emotion_shadow, '_last_log', 0.0)
    now = time.time()
    if result.get('batch') or now - last >= 600 or not last:
        suffix = result.get('reason') or '不接管表达与行动'
        if not result.get('reason'):
            try:
                import expression_gate
                gate = expression_gate.gate_status()
                if gate.get('active'):
                    suffix = 'gate=%s/%s' % (gate.get('mode', 'on'), gate.get('source', 'emotion'))
            except Exception:
                pass
        print('[情感影子] mode=shadow processed=%s cursor=%s %s' % (
            result.get('processed', 0), result.get('cursor', 0), suffix), flush=True)
        poll_emotion_shadow._last_log = now
    return result


async def periodic_snapshot():
    import sys
    while True:
        # 通过模块属性调用，确保拿到被 control 层包装后的 snapshot（含 poll→inbox/state.json）
        _mod = sys.modules[__name__]
        try:
            _mod.snapshot()
        except Exception as e:
            print('[快照循环失败] ' + str(e), flush=True)
        try:
            await poll_emotion_shadow()
        except Exception as e:
            print('[情感影子] 本轮失败，保留游标与状态 ' + type(e).__name__ + ': ' + str(e)[:100],
                  flush=True)
        try:
            import sticker_store
            await sticker_store.get_qq_native_faces()
        except Exception:
            pass
        try:
            _ns = globals().get('NAMESPACE') or _mod.__dict__.get('NAMESPACE') or {}
            _pmr = _ns.get('process_memory_requests')
            if _pmr:
                await _pmr()
        except Exception as e:
            print('[记忆请求循环失败] ' + str(e)[:80], flush=True)
        try:
            write_web_status()
        except Exception as e:
            print('[web状态循环失败] ' + str(e), flush=True)
        await asyncio.sleep(20)


def mark_patrol():
    global LAST_PATROL
    LAST_PATROL=time.strftime('%Y-%m-%dT%H:%M:%S%z')


async def warm_reply_runtime():
    try:
        import text_tokens
        text_tokens.tokens("中文分词")
    except Exception as exc:
        print('[启动] 分词预热失败 ' + type(exc).__name__, flush=True)
    try:
        import llm_router
        await llm_router._client()
    except Exception as exc:
        print('[启动] 模型连接池初始化失败 ' + type(exc).__name__, flush=True)


async def run_bridge(ns):
    global LAST_MESSAGE, NAMESPACE
    NAMESPACE=ns
    from ceylan_keys_runtime import install as install_keys_v5
    install_keys_v5(ns)
    from ceylan_control_runtime import install as install_control
    install_control(ns, __import__(__name__))
    from ceylan_observer import install as install_observer
    install_observer(ns, __import__(__name__))
    from ceylan_fun_runtime import install as install_fun_v6
    install_fun_v6(ns, __import__(__name__))
    ns['load_periodic_state']()
    ns['load_group_memory_state']()
    purge()
    # Deployment backs up both state files before this filtered persistence.
    ns['save_periodic_state']()
    ns['save_group_memory_state']()
    await warm_reply_runtime()

    # 状态快照、生活线与独立常驻直连通道在 OneBot 连接之外启动，即使 QQ 断开也不停摆。
    asyncio.create_task(periodic_snapshot())
    for _indep_name in ('direct_chat_worker', 'whisper_worker', 'whisper_photo_worker'):
        _indep_fn = ns.get(_indep_name)
        if _indep_fn:
            try:
                asyncio.create_task(_indep_fn())
            except Exception as _ie:
                print('[常驻通道] %s 启动失败 %s' % (_indep_name, type(_ie).__name__), flush=True)
    _life = ns.get('life_worker')
    if _life:
        try:
            asyncio.create_task(_life(None))
        except Exception as _le:
            print('[生活线] 启动失败 ' + type(_le).__name__, flush=True)
    try:
        import cognition_runtime as _crt
        asyncio.create_task(_crt.cognition_lifecycle_worker())
    except Exception as _ce:
        print('[认知闭环] 启动失败 ' + type(_ce).__name__, flush=True)
    print('[快照循环] 已启动（独立于 OneBot/QQ 连接）', flush=True)

    # 数据库读优化：影子库仍是 journal=delete，每半分钟一写会和读互斥，切 WAL。
    # 主库的复合索引由 self_model 首次连接时补（见 db_tune），这里只处理这一个库。
    try:
        import db_tune as _dbt
        _persona = os.getenv("PERSONA_DATA_DIR") or os.path.join(
            os.getenv("DATA_DIR", "./data"), "persona")
        for _name in ("emotion_shadow_v2.db", "emotion_shadow.db"):
            _path = os.path.join(_persona, _name)
            if os.path.isfile(_path) and _dbt.enable_wal(_path):
                print('[数据库] ' + _name + ' 已确保 WAL', flush=True)
    except Exception as _dbe:
        print('[数据库] WAL 切换跳过 ' + type(_dbe).__name__, flush=True)

    # 启动时就把账本打开一次：补复合索引（8207 行上建索引是毫秒级），
    # 免得第一批查询还走在旧索引上。失败不影响启动。
    try:
        import self_model as _sm
        _warm = _sm._db()
        _warm.close()
    except Exception as _sme:
        print('[数据库] 索引预热跳过 ' + type(_sme).__name__, flush=True)

    if os.getenv("ONEBOT_ENABLED", "1").strip() == "0":
        print("[OneBot] 仅启用直连私聊", flush=True)
        await asyncio.Event().wait()
        return

    import onebot_transport
    import onebot_trace

    async def _onebot_liveness_guard(ws, cfg):
        hb = max(15, int(cfg.get('heartbeat_seconds') or 60))
        missed = 0
        while True:
            await asyncio.sleep(hb)
            try:
                import napcat_channel
                age = time.time() - float(napcat_channel.channel.last_rx_ts or 0.0)
                if age < hb * 0.9:
                    missed = 0
                    continue
                ok = await napcat_channel.channel.check_liveness(timeout=10.0)
                if ok:
                    missed = 0
                else:
                    missed += 1
                    print('[OneBot 探活] 未收到回包 miss=%d' % missed, flush=True)
                    if missed >= 2:
                        print('[OneBot 探活] 连续无响应，主动断开触发重连', flush=True)
                        await ws.close()
                        return
            except asyncio.CancelledError:
                raise
            except Exception as _he:
                print('[OneBot 探活异常] ' + type(_he).__name__, flush=True)

    _reconnect_backoff = None
    _reconnect_total = 0
    while True:
        tasks=set()
        pending=set()
        tcfg = onebot_transport.load_config()
        ws_url = str(ns.get('ONEBOT_WS') or tcfg['ws_url']).strip()
        if _reconnect_backoff is None:
            _reconnect_backoff = tcfg['reconnect_base']
        conn_started = 0.0
        try:
            native = tcfg['backend_mode'] == 'native'
            ws_label = tcfg['redacted_url'] if native else onebot_transport.redact_ws_url(ws_url)
            print('连接 %s: %s' % (tcfg['backend_name'], ws_label), flush=True)
            async with onebot_transport.connection(tcfg, ws_url, ns['websockets']) as ws:
                conn_started = time.monotonic()
                print('已连接 %s' % tcfg['backend_name'], flush=True)
                # 绑定主动接口通道（get_image/收藏/撤回等需要登录态的操作走这里）
                try:
                    import napcat_channel
                    napcat_channel.channel.reconnect_count = _reconnect_total
                    napcat_channel.channel.bind(
                        ws, ns.get('send_lock'),
                        backend_name=tcfg['backend_name'],
                        endpoint=ws_label,
                    )
                except Exception as _e:
                    print('[napcat_channel 绑定失败] '+str(_e),flush=True)
                async def _probe_caps_safe():
                    try:
                        import napcat_channel
                        await napcat_channel.channel.probe_capabilities(timeout=4.0)
                    except Exception:
                        pass

                # periodic_snapshot 与 direct_chat_worker 已在连接前独立常驻，这里只放强依赖 WS 的循环
                tasks={asyncio.create_task(_probe_caps_safe()),
                       asyncio.create_task(_onebot_liveness_guard(ws, tcfg)),
                       asyncio.create_task(ns['periodic_group_review'](ws)),
                       asyncio.create_task(ns['periodic_group_memory_compaction']()),
                       asyncio.create_task(ns['periodic_memory_usage_rollup']()),
                       asyncio.create_task(ns['periodic_memory_archive']()),
                       asyncio.create_task(ns['idle_topic_worker'](ws)),
                       asyncio.create_task(ns['periodic_persona_growth']()),
                       asyncio.create_task(ns['interest_worker']()),
                       asyncio.create_task(ns['wish_seed_worker']()),
                       asyncio.create_task(ns['wish_archive_worker']()),
                       asyncio.create_task(ns['chat_corpus_worker']()),
                       asyncio.create_task(ns['whisper_memory_worker']()),
                       asyncio.create_task(ns['bili_worker']()),
                       asyncio.create_task(ns['curiosity_worker'](ws)),
                       asyncio.create_task(ns['friend_dm_worker'](ws)),
                       asyncio.create_task(ns['ops_outbox_worker'](ws))}
                if not native:
                    tasks.update({
                        asyncio.create_task(ns['periodic_group_liveness']()),
                        asyncio.create_task(ns['signature_worker'](ws)),
                        asyncio.create_task(ns['qq_face_sync_worker']()),
                    })
                async def handle(event):
                    import reply_latency
                    scope = ("group:" + str(event.get("group_id", ""))
                             if event.get("message_type") == "group"
                             else "private:" + str(event.get("user_id", "")))
                    try:
                        with reply_latency.track(scope, event.get("_ingress_mono")):
                            await ns['handle_event'](ws,event)
                    except asyncio.CancelledError:
                        if native:
                            ws.acknowledge(event, False)
                        raise
                    except Exception as e:
                        print('[消息处理失败] '+type(e).__name__,flush=True)
                        if native: ws.acknowledge(event, False)
                    else:
                        if native: ws.acknowledge(event, True)
                async for raw in ws:
                    try:
                        import napcat_channel
                        napcat_channel.channel.mark_rx()
                    except Exception:
                        pass
                    try:event=json.loads(raw)
                    except (ValueError,TypeError):continue
                    # API 主动调用的回包（带 echo）先交给通道，不当普通事件
                    try:
                        import napcat_channel
                        if napcat_channel.channel.feed(event):
                            continue
                    except Exception:
                        pass
                    # 其余 API 回包（没有 post_type、只带 echo）交给 bridge 的等待器
                    if 'echo' in event and 'post_type' not in event:
                        try:
                            ns['_handle_api_reply'](event)
                        except Exception:
                            pass
                        continue
                    if len(pending)>=MAX_PENDING:
                        # Bound memory and model queue; do not cache or echo dropped content.
                        print('[消息队列已满] 丢弃新事件',flush=True)
                        if native: ws.acknowledge(event, False)
                        continue
                    if not accepted(event, deduplicate=not native):
                        if native: ws.acknowledge(event, True)
                        continue
                    if onebot_trace.enabled():
                        segments = onebot_transport.message_segments(event)
                        await asyncio.to_thread(onebot_trace.message, event, segments)
                    event["_ingress_mono"] = time.monotonic()
                    LAST_MESSAGE=time.strftime('%Y-%m-%dT%H:%M:%S%z')
                    # Make late-arriving images visible while a prior question waits for them.
                    if not ns['is_ignored_sender'](event):
                        _pm = ns['parse_message'](event)
                        images = _pm[2] if len(_pm) > 2 else []
                        if images and event.get('message_type')=='group':
                            ns['remember_group_images'](event['group_id'],event['user_id'],images)
                    task=asyncio.create_task(handle(event))
                    pending.add(task)
                    task.add_done_callback(pending.discard)
        except asyncio.CancelledError:raise
        except Exception as e:
            import traceback
            print('[连接断开] ' + type(e).__name__ + ': ' + str(e)[:300], flush=True)
            traceback.print_exc()
        finally:
            try:
                import napcat_channel
                napcat_channel.channel.unbind()
            except Exception:
                pass
            all_tasks=(tasks|pending|set(EXTRA_TASKS)|set(ns.get('_BG_TASKS',set()))|
                       set(ns.get('_VISION_INFLIGHT',{}).values()))
            for task in all_tasks:task.cancel()
            if all_tasks:await asyncio.gather(*all_tasks,return_exceptions=True)
            ns['save_periodic_state']()
            ns['save_group_memory_state']()
        if conn_started and (time.monotonic() - conn_started) >= 30.0:
            _reconnect_backoff = tcfg['reconnect_base']
        else:
            _reconnect_backoff = min(tcfg['reconnect_max'], max(tcfg['reconnect_base'], (_reconnect_backoff or 2.0) * 1.8))
        _reconnect_total += 1
        await asyncio.sleep(_reconnect_backoff)
