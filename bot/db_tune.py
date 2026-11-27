"""数据库读取加速：不换引擎，先把 SQLite 用对。

实测（2026-11-17，生产库副本 8,207 行 event）：

    retrieval_events 的 10 词 LIKE 全表扫        ≈ 12–14 ms
    同一轮 [pre计时] total=4.71s 的分解：
        image=3.402s  knowledge=0.734s  persona=0.214s  group=0.359s

也就是说：**当前慢的不是 SQLite**。首泡 4.7 秒里 3.4 秒花在取图，库查询连零头都算不上。
换引擎（Postgres / DuckDB）在这个项目里是倒退：
  · Postgres 要常驻一个服务、引入第二个写入者，与「单一状态写入者」直接冲突；
  · DuckDB 是列存分析型，行级写入与并发写都不合适，断点回放也失去意义。
真正该做的是把连接和索引用对，这三处都能立刻见效、且可回退：

  1. pragma：cache_size 原来是 -2000（2MB），比热点表还小，
     每建一次连接都要重新读页；改成 64MB + mmap + temp_store=MEMORY。
  2. 复合索引：event 只有 (ts) 和 (topic_qq) 两条。
     热查询是 `WHERE kind=? ORDER BY ts DESC` 与 `WHERE session=?`，
     两者都在排序/过滤上浪费扫描。
  3. 影子库还是 journal=delete：它每半分钟写一次，切换成 WAL 让读写不互斥。

不做的事：不加 FTS5 trigram。实测中文两字词（「今天」「天气」）在 trigram 下
匹配不到（trigram 需要 ≥3 字），而两字词正是这里最常见的查询单元；
真到十万行再上倒排表，那时收益才盖得过复杂度。
"""

import os
import sqlite3

_APPLIED = set()

_INDEXES = (
    # 生活线/事件检索：WHERE kind=? ORDER BY ts DESC（原来只能先扫 ts 再过滤 kind）
    "CREATE INDEX IF NOT EXISTS idx_event_kind_ts ON event(kind, ts)",
    # 会话级召回：WHERE session IN (...) AND ts<=?
    "CREATE INDEX IF NOT EXISTS idx_event_session_ts ON event(session, ts)",
    # 经历按时间回看
    "CREATE INDEX IF NOT EXISTS idx_episode_ts ON episode(ts)",
)


def apply_pragmas(conn, *, readonly=False):
    """给一条连接上读优化参数。失败一律忽略——这里不允许影响正常读写。

    缓存开多大要看机器：生产机只有 1.7GB 内存、可用 ~690MB，而 bridge 是按调用
    开连接、用完即关。64MB/连接会把可用内存吃干净，这里取 16MB —— 实测收益
    主要来自复合索引（4.42ms → 0.01ms），缓存只是兜底，不值得为它冒 OOM 的险。
    """
    for sql in (
        "PRAGMA busy_timeout=8000",
        "PRAGMA cache_size=-16000",       # 16MB 页缓存（原来是 2MB）
        "PRAGMA temp_store=MEMORY",
        "PRAGMA mmap_size=67108864",      # 64MB 映射，只读扫描收益最明显
    ):
        try:
            conn.execute(sql)
        except Exception:
            pass
    if not readonly:
        try:
            conn.execute("PRAGMA synchronous=NORMAL")   # WAL 下足够安全，写更快
        except Exception:
            pass
    return conn


def ensure_indexes(conn, key=""):
    """补复合索引。每个库每进程只做一次；表不存在就跳过。"""
    tag = str(key or "")
    if tag in _APPLIED:
        return 0
    made = 0
    for sql in _INDEXES:
        try:
            conn.execute(sql)
            made += 1
        except Exception:
            # 表还没建出来（首次启动 _SCHEMA 之前）或只读连接：都不是错误
            pass
    try:
        conn.commit()
    except Exception:
        pass
    _APPLIED.add(tag)
    return made


def enable_wal(path):
    """把非 WAL 的库切到 WAL（影子库原来还是 delete 模式）。"""
    if not path or not os.path.isfile(path):
        return False
    try:
        conn = sqlite3.connect(path, timeout=8)
    except Exception:
        return False
    try:
        mode = conn.execute("PRAGMA journal_mode").fetchone()
        if mode and str(mode[0]).lower() == "wal":
            return True
        conn.execute("PRAGMA journal_mode=WAL")
        return True
    except Exception:
        return False
    finally:
        try:
            conn.close()
        except Exception:
            pass


def stats(conn):
    """给观测用：当前连接实际生效的参数与索引数。"""
    out = {}
    for name in ("cache_size", "mmap_size", "journal_mode", "synchronous"):
        try:
            out[name] = conn.execute("PRAGMA " + name).fetchone()[0]
        except Exception:
            out[name] = None
    try:
        out["indexes"] = conn.execute(
            "SELECT COUNT(*) FROM sqlite_master WHERE type='index'").fetchone()[0]
    except Exception:
        out["indexes"] = None
    return out
