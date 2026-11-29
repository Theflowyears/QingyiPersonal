"""愿望墙 + 悄悄话：只活在控制台里，不走 QQ，但会写进她的记忆。

结构（data/persona/whisper.json）：
{
  "wishes": [{"id","text","kind":"want|know","ts","status":"open|done",
              "replies":[{"role":"father|daughter","text","ts"}]}],
  "chat":   [{"role":"father|daughter","text","ts"}],
  "requests":[{"id","kind":"chat|wish","wish_id","text","ts"}]
}
"""
import json
import os
import secrets
import threading
import time
from functools import wraps

import safe_store

_FILE = None
CHAT_LIMIT = 200
WISH_LIMIT = 60
IMAGE_LIMIT = int(os.getenv("WHISPER_IMAGE_LIMIT", "40"))

_state = threading.local()


def _path():
    return _FILE or os.path.join(os.getenv("DATA_DIR", "./data"), "persona", "whisper.json")


def _transaction(method):
    @wraps(method)
    def mutate(*args, **kwargs):
        if getattr(_state, "locked", False):
            return method(*args, **kwargs)
        with safe_store.file_transaction(_path()):
            _state.locked = True
            try:
                return method(*args, **kwargs)
            finally:
                _state.locked = False
    return mutate


def _empty():
    return {"wishes": [], "chat": [], "requests": [], "memories": [], "failed": [],
            "images": []}


@_transaction
def _load(force=False):
    data = _empty()
    path = _path()
    try:
        with open(path, encoding="utf-8") as f:
            got = json.load(f)
        if not isinstance(got, dict):
            raise ValueError("Invalid whisper store")
        # Preserve extensions during a read/modify/write, including across rollback.
        return {**got, **{k: got[k] if isinstance(got.get(k), list) else [] for k in data}}
    except FileNotFoundError:
        pass
    except (ValueError, UnicodeError) as exc:
        print("[悄悄话] 读取失败 " + type(exc).__name__, flush=True)
        if not safe_store.preserve_corrupt(path) and os.path.exists(path):
            raise OSError("Whisper data could not be preserved") from exc
    return data


@_transaction
def _save(data):
    if not safe_store.atomic_write_json(_path(), data):
        raise OSError("Whisper data could not be saved")
    return True


def snapshot():
    """给控制台看全量：活跃的 + 已归档的。"""
    d = _load(force=True)
    all_w = list(d.get("wishes") or [])
    active = [w for w in all_w if not w.get("archived")]
    archived = [w for w in all_w if w.get("archived")]
    return {
        "wishes": active[-WISH_LIMIT:],
        "archived": archived[-WISH_LIMIT:],
        "memories": list(d.get("memories") or [])[-20:],
        "chat": list(d.get("chat") or [])[-CHAT_LIMIT:],
        "pending": len(d.get("requests") or []),
        "failed": len(d.get("failed") or []),
        # 面板要能看见「发出去的图她看了没」，不然主人不知道要不要再发
        "images": list(d.get("images") or [])[-IMAGE_LIMIT:],
    }


# 说明：father/daughter 是历史协议标签（数据落盘字段），不代表内置关系；
# 实际相处方式完全由部署方的人格配置决定。
@_transaction
def add_wish(text, kind="want", by="daughter", image=""):
    """写一条愿望。image 只存 uploads 内的相对标记，且必须由调用方验证过。"""
    text = str(text or "").strip()[:300]
    if not text:
        return None
    d = _load()
    rec = {
        "id": secrets.token_hex(4),
        "text": text,
        "kind": "know" if str(kind) == "know" else "want",
        "by": by,
        "ts": time.time(),
        "status": "open",
        "replies": [],
    }
    mark = str(image or "").strip()[:80]
    if mark:
        rec["image"] = mark
    d["wishes"].append(rec)
    d["wishes"] = d["wishes"][-WISH_LIMIT:]
    _save(d)
    return rec


def _wish(data, wish_id):
    return next((w for w in data["wishes"] if str(w.get("id")) == str(wish_id)), None)


def _append_reply(wish, role, text):
    wish.setdefault("replies", []).append({"role": role, "text": text[:600], "ts": time.time()})
    if role == "father" and wish.get("status") != "done":
        wish["status"] = "answered"


@_transaction
def reply_wish(wish_id, role, text):
    text = str(text or "").strip()[:600]
    if not text:
        return False
    d = _load()
    wish = _wish(d, wish_id)
    if wish is None:
        return False
    _append_reply(wish, role, text)
    return _save(d)


@_transaction
def close_wish(wish_id):
    d = _load()
    for w in d.get("wishes") or []:
        if str(w.get("id")) == str(wish_id):
            w["status"] = "done"
            _save(d)
            return True
    return False


def _append_chat(data, role, text):
    data["chat"].append({"role": role, "text": text[:800], "ts": time.time()})
    data["chat"] = data["chat"][-CHAT_LIMIT:]


@_transaction
def add_chat(role, text):
    text = str(text or "").strip()[:800]
    if not text:
        return False
    d = _load()
    _append_chat(d, role, text)
    return _save(d)


@_transaction
def add_exchange(question, answer):
    d = _load()
    for role, text in (("father", question), ("daughter", answer)):
        if text:
            _append_chat(d, role, text)
    return _save(d)


@_transaction
def queue_request(kind, text, wish_id=""):
    """Commit the visible admin message and its pending reply together."""
    text = str(text or "").strip()[:800]
    if not text or kind not in ("chat", "wish"):
        raise ValueError("Invalid whisper request")
    d = _load()
    wish = _wish(d, wish_id) if kind == "wish" else None
    if kind == "wish" and wish is None:
        return None
    if wish is None:
        _append_chat(d, "father", text)
    else:
        text = text[:600]
        _append_reply(wish, "father", text)
    rec = {
        "id": secrets.token_hex(4),
        "kind": kind,
        "wish_id": str(wish_id or ""),
        "text": text,
        "ts": time.time(),
    }
    d["requests"].append(rec)
    _save(d)
    return rec["id"]


def pending_requests(limit=3):
    data = _load()
    ready = []
    now = time.time()
    for rec in data["requests"]:
        if float(rec.get("retry_at") or 0) > now:
            break
        wish = _wish(data, rec.get("wish_id")) if rec.get("kind") == "wish" else None
        ready.append({**rec, "wish_text": str((wish or {}).get("text") or "")[:300]})
        if len(ready) >= limit:
            break
    return ready


@_transaction
def finish_request(request_id, answer="", *, terminal=False):
    """Commit a reply and dequeue its request atomically, or schedule a retry."""
    data = _load()
    rec = next((r for r in data["requests"] if r.get("id") == request_id), None)
    if rec is None:
        return "missing"
    wish = _wish(data, rec.get("wish_id")) if rec.get("kind") == "wish" else None
    if rec.get("kind") == "wish" and wish is None:
        answer, terminal = "", True
    answer = str(answer or "").strip()
    attempts = int(rec.get("attempts") or 0) + 1
    if answer:
        if wish is None:
            _append_chat(data, "daughter", answer)
        else:
            _append_reply(wish, "daughter", answer)
        status = "replied"
    elif terminal or attempts >= 3:
        data["failed"] = (data["failed"] + [{**rec, "attempts": attempts, "failed_at": time.time()}])[-60:]
        status = "failed"
    else:
        rec.update(attempts=attempts, retry_at=time.time() + 3 * attempts)
        status = "retry"
    if status != "retry":
        data["requests"].remove(rec)
    _save(data)
    return status


def open_wishes():
    return [w for w in (_load().get("wishes") or []) if w.get("status") == "open"]


@_transaction
def add_image(path, by="father", caption=""):
    """主人从面板发进来的一张图，排队等她自己看完。

    只存路径，不存字节；路径不存在就别占位（否则队列里全是死条目）。
    """
    p_ = str(path or "").strip()
    if not p_:
        return None
    data = _load(force=True)
    rec = {"id": secrets.token_hex(5), "path": p_[:300], "by": str(by or "father")[:16],
           "caption": str(caption or "")[:120], "ts": time.time(), "seen": False,
           "note_key": "", "status": "pending"}
    imgs = data.setdefault("images", [])
    imgs.append(rec)
    if len(imgs) > IMAGE_LIMIT:
        # 先淘汰看过的，再看都没看过才丢最老的
        seen = [x for x in imgs if x.get("seen")]
        rest = [x for x in imgs if not x.get("seen")]
        drop = seen[:len(imgs) - IMAGE_LIMIT] if len(seen) >= len(imgs) - IMAGE_LIMIT             else seen + rest[:len(imgs) - IMAGE_LIMIT - len(seen)]
        for x in drop:
            try:
                imgs.remove(x)
            except Exception:
                pass
    _save(data)
    return rec


def pending_images(limit=2):
    """Read items that still need a verified visual note."""
    return [rec for rec in _load()["images"]
            if not rec.get("seen") and rec.get("status") != "failed"][:limit]


@_transaction
def note_done(image_id, note_key=""):
    """把看图结果写回队列条目，面板能看到「她已经看过了」。"""
    data = _load(force=True)
    for rec in (data.get("images") or []):
        if str(rec.get("id") or "") == str(image_id or ""):
            if note_key:
                rec.update(note_key=str(note_key)[:24], status="seen", seen=True, seen_at=time.time())
            else:
                attempts = int(rec.get("attempts") or 0) + 1
                rec.update(attempts=attempts, status="failed" if attempts >= 3 else "pending", seen=False)
            _save(data)
            return rec["status"]
    return False


@_transaction
def archive_finished():
    """把已经了却的愿望归档，并落成一条记忆。返回新归档的条目。

    「不要一直停留」——回了的愿望不该继续挂在墙上；
    「一定要写入记忆」——归档时把这段写进 memories，长期可查。
    """
    d = _load(force=True)
    now = time.time()
    done = []
    changed = False

    for w in d.get("wishes") or []:
        if w.get("archived"):
            continue
        father = [r for r in (w.get("replies") or []) if r.get("role") == "father"]
        # 只有"主人回过"或"标记已了却"的才归档，还开着的继续留在墙上
        if w.get("status") != "done" and not father:
            continue

        _wt = str(w.get("text") or "")
        line = "愿望「%s」" % (_wt if len(_wt) <= 60 else _wt[:58] + "…")
        if father:
            _fr = str(father[-1].get("text") or "")
            line += "  → 主人回「%s」" % (_fr if len(_fr) <= 80 else _fr[:78] + "…")
        daught = [r for r in (w.get("replies") or []) if r.get("role") == "daughter"]
        if daught:
            _dr = str(daught[-1].get("text") or "")
            line += "  她说「%s」" % (_dr if len(_dr) <= 60 else _dr[:58] + "…")

        w["archived"] = True
        w["archived_ts"] = now
        d.setdefault("memories", []).append(
            {"text": line[:300], "ts": now, "wish_id": w.get("id")})
        done.append(line[:300])
        changed = True

    if changed:
        d["memories"] = (d.get("memories") or [])[-200:]
        _save(d)
    return done


def self_avatar():
    """她自己长什么样（QQ 头像的样子），让她知道自己是什么形象。"""
    try:
        avatar_file = os.path.join(os.getenv("DATA_DIR", "./data"), "memory", "self_avatar.json")
        if os.path.isfile(avatar_file):
            with open(avatar_file, encoding="utf-8") as f:
                d = json.load(f) or {}
            desc = str(d.get("desc") or "").strip()
            if desc:
                return desc
    except Exception:
        pass
    return ""


# 提愿望时给她的「可以要什么」指南，避免一直小心翼翼
# 短版：只留最关键的，常驻提示词用（完整版给生成愿望时用）
_WISH_GUIDE_SHORT = (
    "（可以要实在的：东西、换头像、看视频、一起吃饭、学东西、问主人的事。别只说想多聊会儿。）\n"
)


_WISH_GUIDE = (
    "你可以要实在的东西，不用客气，也不用只说「想多聊会儿天」这种虚的。\n"
    "- 想要具体物件：一盒虾味薯片、一本小说、一个发夹、一张贴纸\n"
    "- 想换形象：把QQ头像换成别的样子（主人能在QQ上直接帮你改）\n"
    "- 想看东西：让主人拍一段下班路上的视频、找一部番、推荐一首歌\n"
    "- 想让人陪：周末一起吃个饭、深夜陪你熬一次\n"
    "- 想学：怎么画画、怎么记账、某个游戏怎么打\n"
    "- 想知道主人的事：小时候怕什么、今天怎么不开心、最喜欢哪一年\n"
)


def build_block(max_chars=1600):
    """注入提示词：让她知道自己有愿望墙，也记得最近的悄悄话。"""
    d = _load()
    wishes = [w for w in (d.get("wishes") or []) if w.get("status") != "done"][-2:]
    chat = (d.get("chat") or [])[-2:]
    _av = self_avatar()
    if not wishes and not chat:
        parts0 = ["\n\n【愿望墙 · 你和主人的悄悄话】",
                  "控制台里有一块只属于你和主人的地方，QQ 上的群友看不到。",
                  "你可以把「想要的」「想知道主人什么」写上去，主人会回你。"]
        if _av:
            parts0.append("你自己的头像长这样：" + _av)
        parts0.append(_WISH_GUIDE_SHORT)
        return "\n".join(parts0)[:max_chars]

    parts = ["\n\n【愿望墙 · 你和主人的悄悄话】",
             "这里只有你和主人看得到，群友看不见。你写的东西主人都会看到、都会回。"]
    if _av:
        parts.append("你自己的头像长这样：" + _av)
    if wishes:
        parts.append("你写在愿望墙上的：")
        for w in wishes:
            tag = "想知道" if w.get("kind") == "know" else "想要"
            line = "- [%s] %s" % (tag, str(w.get("text"))[:80])
            if w.get("replies"):
                last = w["replies"][-1]
                who = "主人" if last.get("role") == "father" else "你"
                line += "  ← %s：%s" % (who, str(last.get("text"))[:70])
            parts.append(line)
    # 归档明细已经落成长期记忆了，这里不再逐条复述（省 ~500 字/轮）
    _nmem = len(d.get("memories") or [])
    if _nmem:
        parts.append("（已经了却的愿望 %d 条，都记在心里了，不用反复提）" % _nmem)
    if chat:
        parts.append("最近的悄悄话：")
        for c in chat:
            who = "主人" if c.get("role") == "father" else "你"
            parts.append("- %s：%s" % (who, str(c.get("text"))[:80]))
    parts.append(_WISH_GUIDE_SHORT)
    txt = "\n".join(parts)
    return txt[:max_chars]
