"""自定义记忆：主人在后台亲手写下的、要求她一定记住的事。

与自动记忆的区别：
- 自动记忆（member_profiles / group_memory）由对话提炼，会变动；
- 这里的内容是主人直接写的，优先级最高，原样注入提示词，不参与压缩。

文件：data/memory/custom_memory.json
    {"entries": [{"id": "ab12cd34", "text": "...", "ts": 1730...}]}
"""
from contextlib import contextmanager
import json
import os
import secrets
import time

import memory_sqlite

_DEFAULT_ROOT = os.getenv("DATA_DIR", "./data")
_DEFAULT_FILE = os.path.join(_DEFAULT_ROOT, "memory", "custom_memory.json")
_ROOT = _DEFAULT_ROOT
_FILE = _DEFAULT_FILE
MAX_ENTRIES = int(os.getenv("CUSTOM_MEMORY_MAX", "60"))
MAX_CHARS = int(os.getenv("CUSTOM_MEMORY_MAX_CHARS", "1200"))
BLOCK_LIMIT = int(os.getenv("CUSTOM_MEMORY_BLOCK_CHARS", "900"))


def _file():
    if _FILE != _DEFAULT_FILE:
        return _FILE
    if _ROOT != _DEFAULT_ROOT:
        return os.path.join(_ROOT, "memory", "custom_memory.json")
    return os.path.join(os.getenv("DATA_DIR", "./data"), "memory", "custom_memory.json")


def _ensure():
    try:
        os.makedirs(os.path.dirname(_file()), exist_ok=True)
    except Exception:
        pass


@contextmanager
def _sync_conn():
    path = _file()
    with memory_sqlite.rw_conn(memory_sqlite.db_path_for(path)) as conn:
        if memory_sqlite.legacy_is_newer(conn, "custom_memory", path):
            try:
                with open(path, encoding="utf-8") as f:
                    data = json.load(f) or {}
                items = data.get("entries")
                if isinstance(items, list):
                    conn.execute("DELETE FROM custom_memory")
                    for it in items:
                        if not isinstance(it, dict):
                            continue
                        txt = str(it.get("text") or "").strip()
                        if not txt:
                            continue
                        conn.execute(
                            "INSERT OR REPLACE INTO custom_memory(id, text, ts) VALUES(?,?,?)",
                            (
                                str(it.get("id") or secrets.token_hex(4)),
                                txt[:300],
                                float(it.get("ts") or 0),
                            ),
                        )
                memory_sqlite.record_legacy_sync(conn, "custom_memory", path)
                conn.commit()
            except Exception as e:
                print("[自定义记忆] 读取失败 " + str(e)[:80], flush=True)
                try:
                    import safe_store
                    safe_store.preserve_corrupt(path)
                except Exception:
                    pass
        yield conn


def load():
    """返回条目列表 [{"id","text","ts"}]。"""
    try:
        with _sync_conn() as conn:
            rows = conn.execute(
                "SELECT id, text, ts FROM custom_memory ORDER BY seq ASC LIMIT ?",
                (int(MAX_ENTRIES),),
            ).fetchall()
            return [
                {"id": str(r["id"]), "text": str(r["text"]), "ts": float(r["ts"] or 0)}
                for r in rows
            ]
    except Exception as e:
        print("[自定义记忆] 读取失败 " + str(e)[:80], flush=True)
    return []


def save(entries):
    clean = []
    for it in entries or []:
        txt = str((it or {}).get("text") or "").strip()
        if not txt:
            continue
        clean.append({
            "id": str((it or {}).get("id") or secrets.token_hex(4)),
            "text": txt[:300],
            "ts": float((it or {}).get("ts") or time.time()),
        })
    clean = clean[-MAX_ENTRIES:]
    try:
        with _sync_conn() as conn:
            conn.execute("DELETE FROM custom_memory")
            conn.executemany(
                "INSERT OR REPLACE INTO custom_memory(id, text, ts) VALUES(?,?,?)",
                [(x["id"], x["text"], x["ts"]) for x in clean],
            )
            conn.commit()
        return True
    except Exception as e:
        print("[自定义记忆] 保存失败 " + str(e)[:80], flush=True)
        return False


def add(text):
    txt = str(text or "").strip()
    if not txt:
        return None
    rec = {"id": secrets.token_hex(4), "text": txt[:300], "ts": time.time()}
    try:
        with _sync_conn() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO custom_memory(id, text, ts) VALUES(?,?,?)",
                (rec["id"], rec["text"], rec["ts"]),
            )
            conn.execute(
                "DELETE FROM custom_memory WHERE seq NOT IN "
                "(SELECT seq FROM custom_memory ORDER BY seq DESC LIMIT ?)",
                (int(MAX_ENTRIES),),
            )
            conn.commit()
        return rec
    except Exception as e:
        print("[自定义记忆] 保存失败 " + str(e)[:80], flush=True)
        return None


def remove(entry_id):
    try:
        with _sync_conn() as conn:
            cur = conn.execute("DELETE FROM custom_memory WHERE id=?", (str(entry_id),))
            conn.commit()
            return cur.rowcount > 0
    except Exception as e:
        print("[自定义记忆] 删除失败 " + str(e)[:80], flush=True)
        return False


def build_block(max_chars=None):
    """注入提示词用。"""
    entries = load()
    if not entries:
        return ""
    limit = int(max_chars or BLOCK_LIMIT)
    lines = []
    used = 0
    for it in entries:
        row = "- " + str(it.get("text"))
        if used + len(row) > limit:
            break
        lines.append(row)
        used += len(row)
    if not lines:
        return ""
    return ("\n\n【主人亲口要你记住的事 · 最高优先级，必须遵守】\n"
            + "\n".join(lines)
            + "\n（这些是主人直接交代的，比你自己提炼的记忆更权威；自然遵守，别逐条背诵。）")
