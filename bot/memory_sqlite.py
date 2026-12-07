# -*- coding: utf-8 -*-
"""Unified WAL-mode SQLite memory store with persisted inverted token indexes.

Consolidates legacy JSON/JSONL memory stores (`group_facts.json`,
`world_knowledge.json`, `member_profiles.json`, `custom_memory.json`,
`vision_notes.json`, `histories.json`, `private_memory.json`,
`history_log.jsonl`, and active worldbook entries) into a single
per-instance `<memory_dir>/memory.db`.

Design invariants:
- Paths are resolved at call time from `DATA_DIR` or explicit legacy file paths
  (never frozen at import time).
- Auto-imports legacy JSON files when present and newer (`(mtime_ns, size)`)
  than `legacy_sync`; legacy originals are never deleted or overwritten.
- Strict X15 read-only paths (`ro_session`, `open_ro`, `ro_*`) never create
  directories, files, or `-wal`/`-shm` sidecars when absent.
"""

from contextlib import contextmanager
import atexit
import hashlib
import json
import math
import os
from pathlib import Path
import sqlite3
import sys
import threading
import time

import db_tune
import text_tokens

_LOCK = threading.RLock()
_WRITE_CONNS = {}  # norm_db_path -> (conn, dev_ino)
_SCHEMA_READY = {}  # norm_db_path -> dev_ino
_RO_TLS = threading.local()
_RW_TLS = threading.local()

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS legacy_sync (
    store       TEXT PRIMARY KEY,
    source_path TEXT NOT NULL DEFAULT '',
    mtime_ns    INTEGER NOT NULL DEFAULT 0,
    size        INTEGER NOT NULL DEFAULT 0,
    synced_at   REAL NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS group_facts (
    group_id               TEXT NOT NULL,
    id                     TEXT NOT NULL,
    topic                  TEXT NOT NULL DEFAULT '',
    text                   TEXT NOT NULL,
    ts                     REAL NOT NULL DEFAULT 0,
    hits                   INTEGER NOT NULL DEFAULT 1,
    status                 TEXT NOT NULL DEFAULT 'active',
    importance             REAL NOT NULL DEFAULT 0,
    aliases_json           TEXT NOT NULL DEFAULT '[]',
    superseded_json        TEXT NOT NULL DEFAULT '[]',
    source_event_ids_json  TEXT NOT NULL DEFAULT '[]',
    evidence_spans_json    TEXT NOT NULL DEFAULT '[]',
    extra_json             TEXT NOT NULL DEFAULT '{}',
    PRIMARY KEY (group_id, id)
);
CREATE INDEX IF NOT EXISTS idx_gf_group_status_ts
    ON group_facts(group_id, status, ts DESC);
CREATE INDEX IF NOT EXISTS idx_gf_group_imp
    ON group_facts(group_id, importance DESC, ts DESC);

CREATE TABLE IF NOT EXISTS group_fact_tokens (
    group_id TEXT NOT NULL,
    token    TEXT NOT NULL,
    fact_id  TEXT NOT NULL,
    weight   REAL NOT NULL DEFAULT 1.0,
    PRIMARY KEY (group_id, token, fact_id)
);
CREATE INDEX IF NOT EXISTS idx_gft_fid
    ON group_fact_tokens(group_id, fact_id);

CREATE TABLE IF NOT EXISTS world_knowledge (
    key               TEXT PRIMARY KEY,
    title             TEXT NOT NULL DEFAULT '',
    summary           TEXT NOT NULL DEFAULT '',
    ts                REAL NOT NULL DEFAULT 0,
    source            TEXT NOT NULL DEFAULT '',
    category          TEXT NOT NULL DEFAULT '',
    status            TEXT NOT NULL DEFAULT 'active',
    provenance        TEXT NOT NULL DEFAULT '',
    evidence_url      TEXT NOT NULL DEFAULT '',
    evidence          TEXT NOT NULL DEFAULT '',
    verified          INTEGER,
    quarantine_reason TEXT NOT NULL DEFAULT '',
    quarantined_at    REAL NOT NULL DEFAULT 0,
    first_seen        REAL NOT NULL DEFAULT 0,
    merged_from       TEXT NOT NULL DEFAULT '',
    merged_into       TEXT NOT NULL DEFAULT '',
    extra_json        TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_wk_status_cat_ts
    ON world_knowledge(status, category, ts DESC);

CREATE TABLE IF NOT EXISTS world_knowledge_tokens (
    token  TEXT NOT NULL,
    kb_key TEXT NOT NULL,
    weight REAL NOT NULL DEFAULT 1.0,
    PRIMARY KEY (token, kb_key)
);
CREATE INDEX IF NOT EXISTS idx_wkt_key
    ON world_knowledge_tokens(kb_key);

CREATE TABLE IF NOT EXISTS member_profiles (
    group_id    TEXT NOT NULL,
    user_id     TEXT NOT NULL,
    nick        TEXT NOT NULL DEFAULT '',
    call_name   TEXT NOT NULL DEFAULT '',
    relation    TEXT NOT NULL DEFAULT '',
    zodiac      TEXT NOT NULL DEFAULT '',
    notes       TEXT NOT NULL DEFAULT '',
    recent_json TEXT NOT NULL DEFAULT '[]',
    count       INTEGER NOT NULL DEFAULT 0,
    last_ts     REAL NOT NULL DEFAULT 0,
    updated     REAL NOT NULL DEFAULT 0,
    extra_json  TEXT NOT NULL DEFAULT '{}',
    PRIMARY KEY (group_id, user_id)
);
CREATE INDEX IF NOT EXISTS idx_mp_group_call
    ON member_profiles(group_id, call_name);
CREATE INDEX IF NOT EXISTS idx_mp_group_ts
    ON member_profiles(group_id, last_ts DESC);

CREATE TABLE IF NOT EXISTS custom_memory (
    seq  INTEGER PRIMARY KEY AUTOINCREMENT,
    id   TEXT NOT NULL UNIQUE,
    text TEXT NOT NULL,
    ts   REAL NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_cm_ts
    ON custom_memory(ts ASC, seq ASC);

CREATE TABLE IF NOT EXISTS vision_notes (
    key          TEXT PRIMARY KEY,
    sha          TEXT NOT NULL DEFAULT '',
    session      TEXT NOT NULL DEFAULT '',
    visibility   TEXT NOT NULL DEFAULT 'private',
    sensitive    INTEGER NOT NULL DEFAULT 0,
    ts           REAL NOT NULL DEFAULT 0,
    source       TEXT NOT NULL DEFAULT '',
    run_id       TEXT NOT NULL DEFAULT '',
    payload_json TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_vn_sha
    ON vision_notes(sha);
CREATE INDEX IF NOT EXISTS idx_vn_vis_ts
    ON vision_notes(visibility, ts DESC);

CREATE TABLE IF NOT EXISTS vision_note_tokens (
    token    TEXT NOT NULL,
    note_key TEXT NOT NULL,
    weight   REAL NOT NULL DEFAULT 1.0,
    PRIMARY KEY (token, note_key)
);
CREATE INDEX IF NOT EXISTS idx_vnt_key
    ON vision_note_tokens(note_key);

CREATE TABLE IF NOT EXISTS session_histories (
    session_key    TEXT PRIMARY KEY,
    kind           TEXT NOT NULL DEFAULT 'other',
    user_id        TEXT,
    group_id       TEXT,
    turns_json     TEXT NOT NULL DEFAULT '[]',
    updated        REAL NOT NULL DEFAULT 0,
    updated_source TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_sh_updated
    ON session_histories(updated DESC);

CREATE TABLE IF NOT EXISTS private_memories (
    session_key TEXT PRIMARY KEY,
    summary     TEXT NOT NULL DEFAULT '',
    updated     REAL NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS history_turns (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    session_key TEXT NOT NULL,
    role        TEXT NOT NULL DEFAULT '',
    content     TEXT NOT NULL DEFAULT '',
    ts          REAL NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_ht_sess_id
    ON history_turns(session_key, id DESC);
CREATE INDEX IF NOT EXISTS idx_ht_sess_ts
    ON history_turns(session_key, ts DESC);

CREATE TABLE IF NOT EXISTS worldbook_meta (
    namespace     TEXT PRIMARY KEY,
    revision      TEXT NOT NULL DEFAULT '',
    source_commit TEXT NOT NULL DEFAULT '',
    meta_json     TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS worldbook_entries (
    namespace      TEXT NOT NULL,
    knowledge_id   TEXT NOT NULL,
    entity_type    TEXT NOT NULL DEFAULT '',
    canonical_name TEXT NOT NULL DEFAULT '',
    aliases_json   TEXT NOT NULL DEFAULT '[]',
    content        TEXT NOT NULL DEFAULT '',
    validity       TEXT NOT NULL DEFAULT 'active',
    payload_json   TEXT NOT NULL DEFAULT '{}',
    PRIMARY KEY (namespace, knowledge_id)
);

CREATE TABLE IF NOT EXISTS worldbook_tokens (
    namespace    TEXT NOT NULL,
    token        TEXT NOT NULL,
    knowledge_id TEXT NOT NULL,
    weight       REAL NOT NULL DEFAULT 1.0,
    PRIMARY KEY (namespace, token, knowledge_id)
);
CREATE INDEX IF NOT EXISTS idx_wbt_kid
    ON worldbook_tokens(namespace, knowledge_id);
"""


def _norm_key(path):
    return os.path.normcase(os.path.abspath(str(path)))


def default_memory_dir(data_dir=None):
    base = str(data_dir or os.getenv("DATA_DIR", "./data") or "./data")
    return os.path.join(base, "memory")


def default_db_path(data_dir=None):
    return os.path.join(default_memory_dir(data_dir), "memory.db")


def db_path_for(legacy_path):
    p = os.path.abspath(str(legacy_path))
    parent = os.path.dirname(p)
    return os.path.join(parent, "memory.db")


def _dev_ino(path):
    try:
        st = os.stat(path)
        return (st.st_dev, st.st_ino)
    except OSError:
        return None


def close_all():
    with _LOCK:
        for conn, _ in list(_WRITE_CONNS.values()):
            try:
                conn.close()
            except Exception:
                pass
        _WRITE_CONNS.clear()


atexit.register(close_all)


def _pool_enabled():
    val = os.getenv("MEMORY_SQLITE_POOL")
    if val is not None:
        return val.strip().lower() not in ("0", "false", "no", "off")
    if os.name == "nt" and "unittest" in sys.modules:
        return False
    return True


def connect_rw(db_path):
    """Open (or reuse cached / rw_session) writable WAL connection to `db_path`."""
    key = _norm_key(db_path)
    rw_map = getattr(_RW_TLS, "conns", None)
    cur_id = _dev_ino(key)
    if rw_map is not None and key in rw_map:
        conn, prev_id = rw_map[key]
        if cur_id is not None and cur_id == prev_id:
            return conn
        try:
            conn.close()
        except Exception:
            pass
        rw_map.pop(key, None)

    pool = rw_map is None and _pool_enabled()
    if pool:
        with _LOCK:
            cached = _WRITE_CONNS.get(key)
            cur_id = _dev_ino(key)
            if cached is not None:
                conn, prev_id = cached
                if cur_id is not None and cur_id == prev_id:
                    return conn
                try:
                    conn.close()
                except Exception:
                    pass
                _WRITE_CONNS.pop(key, None)

    folder = os.path.dirname(os.path.abspath(db_path))
    if folder:
        os.makedirs(folder, exist_ok=True)
    conn = sqlite3.connect(db_path, check_same_thread=False, timeout=15)
    conn.row_factory = sqlite3.Row
    db_tune.apply_pragmas(conn, readonly=False)
    ready_id = _SCHEMA_READY.get(key)
    if cur_id is None or ready_id != cur_id:
        with _LOCK:
            ready_id = _SCHEMA_READY.get(key)
            cur_id = _dev_ino(key)
            if cur_id is None or ready_id != cur_id:
                try:
                    conn.execute("PRAGMA journal_mode=WAL")
                except Exception:
                    pass
                conn.executescript(SCHEMA_SQL)
                conn.commit()
                _SCHEMA_READY[key] = _dev_ino(db_path)
    if rw_map is not None:
        rw_map[key] = (conn, _dev_ino(db_path))
    elif pool:
        with _LOCK:
            while len(_WRITE_CONNS) >= 4:
                old_k, (old_c, _) = next(iter(_WRITE_CONNS.items()))
                _WRITE_CONNS.pop(old_k, None)
                try:
                    old_c.close()
                except Exception:
                    pass
            _WRITE_CONNS[key] = (conn, _dev_ino(db_path))
    return conn


@contextmanager
def rw_conn(db_path):
    """Context manager yielding a writable connection (pooled in prod, deterministic close in tests)."""
    in_session = getattr(_RW_TLS, "conns", None) is not None
    pool = in_session or _pool_enabled()
    conn = connect_rw(db_path)
    try:
        yield conn
    finally:
        if not pool:
            try:
                conn.close()
            except Exception:
                pass


@contextmanager
def rw_session():
    """Reuse writable memory.db connections on the current thread and close on exit."""
    existing = getattr(_RW_TLS, "conns", None)
    if existing is not None:
        yield existing
        return
    _RW_TLS.conns = {}
    try:
        yield _RW_TLS.conns
    finally:
        conns = getattr(_RW_TLS, "conns", None) or {}
        _RW_TLS.conns = None
        for conn, _ in conns.values():
            try:
                conn.close()
            except Exception:
                pass


def open_ro(db_path):
    """Strict X15 read-only open: returns None if file does not exist."""
    if not db_path or not os.path.isfile(db_path):
        return None
    key = _norm_key(db_path)
    session_map = getattr(_RO_TLS, "conns", None)
    if session_map is not None and key in session_map:
        return session_map[key]
    uri = Path(db_path).resolve().as_uri() + "?mode=ro"
    conn = sqlite3.connect(uri, uri=True, check_same_thread=False, timeout=5)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA query_only=ON")
    except Exception:
        pass
    db_tune.apply_pragmas(conn, readonly=True)
    if session_map is not None:
        session_map[key] = conn
    return conn


def _ro_is_managed(conn):
    session_map = getattr(_RO_TLS, "conns", None)
    return session_map is not None and conn in session_map.values()


@contextmanager
def ro_session():
    """Share read-only memory.db connections on the current thread and close on exit."""
    existing = getattr(_RO_TLS, "conns", None)
    if existing is not None:
        yield existing
        return
    _RO_TLS.conns = {}
    try:
        yield _RO_TLS.conns
    finally:
        conns = getattr(_RO_TLS, "conns", None) or {}
        _RO_TLS.conns = None
        for conn in conns.values():
            try:
                conn.close()
            except Exception:
                pass


# ── Legacy Sync Helpers ────────────────────────────────────────────────────────


def legacy_sig(path):
    try:
        st = os.stat(path)
        return (int(st.st_mtime_ns), int(st.st_size))
    except OSError:
        return None


def legacy_is_newer(conn, store, legacy_path):
    """Return True if legacy JSON/JSONL exists on disk and differs from legacy_sync."""
    sig = legacy_sig(legacy_path)
    if sig is None:
        return False
    row = conn.execute(
        "SELECT source_path, mtime_ns, size FROM legacy_sync WHERE store=?",
        (str(store),),
    ).fetchone()
    if row is None:
        return True
    if os.path.normcase(os.path.abspath(str(row["source_path"] or ""))) != _norm_key(legacy_path):
        return True
    return (int(row["mtime_ns"]), int(row["size"])) != sig


def record_legacy_sync(conn, store, legacy_path):
    sig = legacy_sig(legacy_path)
    if sig is None:
        conn.execute("DELETE FROM legacy_sync WHERE store=?", (str(store),))
        return
    conn.execute(
        "INSERT INTO legacy_sync(store, source_path, mtime_ns, size, synced_at) "
        "VALUES(?,?,?,?,?) "
        "ON CONFLICT(store) DO UPDATE SET "
        "source_path=excluded.source_path, mtime_ns=excluded.mtime_ns, "
        "size=excluded.size, synced_at=excluded.synced_at",
        (str(store), os.path.abspath(str(legacy_path)), sig[0], sig[1], time.time()),
    )


def clear_legacy_sync(conn, store):
    conn.execute("DELETE FROM legacy_sync WHERE store=?", (str(store),))


# ── Tokenization & IDF Ranking ────────────────────────────────────────────────


def weighted_tokens(fields):
    """Build {token: max_weight} from iterable of (text, weight) pairs."""
    out = {}
    for text, weight in fields:
        w_val = float(weight or 1.0)
        raw = str(text or "").strip()
        if not raw:
            continue
        for tok in text_tokens.tokens(raw):
            prev = out.get(tok, 0.0)
            if w_val > prev:
                out[tok] = w_val
    return out


def idf_weights(conn, token_table, token_col, doc_count, query_tokens,
                extra_where="", extra_params=()):
    """Compute bounded IDF weight for each query token via a single SQL query."""
    q = sorted({str(t) for t in (query_tokens or ()) if str(t)})
    if not q or doc_count <= 0:
        return {}
    ph = ",".join("?" * len(q))
    sql = f"SELECT {token_col} AS tok, COUNT(*) AS df FROM {token_table} WHERE {token_col} IN ({ph})"
    params = list(q)
    if extra_where:
        sql += f" AND ({extra_where})"
        params.extend(extra_params)
    sql += f" GROUP BY {token_col}"
    n = float(max(1, int(doc_count)))
    out = {}
    for row in conn.execute(sql, params):
        df = int(row["df"] or 0)
        if df <= 0:
            continue
        w = math.log(1.0 + n / float(df))
        out[row["tok"]] = max(0.3, min(w, 4.0))
    return out


def _sha(*parts):
    raw = "|".join(str(p or "") for p in parts)
    return hashlib.sha1(raw.encode("utf-8", "ignore")).hexdigest()[:14]


def _jloads(raw, default):
    if not raw or raw == "[]" or raw == "{}":
        return [] if isinstance(default, list) else ({} if isinstance(default, dict) else default)
    try:
        val = json.loads(raw)
        return val if isinstance(val, type(default)) else default
    except Exception:
        return default


def _jdumps(val):
    return json.dumps(val, ensure_ascii=False)


# ── Group Facts CRUD & Indexed Search ─────────────────────────────────────────

_GF_CORE_KEYS = frozenset({
    "id", "topic", "text", "ts", "hits", "status",
    "aliases", "superseded", "source_event_ids", "evidence_spans",
})


def gf_row_to_dict(row):
    d = _jloads(row["extra_json"], {})
    d["id"] = str(row["id"])
    d["topic"] = str(row["topic"] or "")
    d["text"] = str(row["text"] or "")
    d["ts"] = float(row["ts"] or 0.0)
    d["hits"] = int(row["hits"] or 1)
    d["status"] = str(row["status"] or "active")
    aliases = _jloads(row["aliases_json"], [])
    if aliases:
        d["aliases"] = aliases
    sup = _jloads(row["superseded_json"], [])
    if sup:
        d["superseded"] = sup
    sids = _jloads(row["source_event_ids_json"], [])
    if sids:
        d["source_event_ids"] = sids
    spans = _jloads(row["evidence_spans_json"], [])
    if spans:
        d["evidence_spans"] = spans
    return d


def gf_tokens_for_entry(entry):
    fields = [
        (entry.get("topic") or "", 3.0),
        (entry.get("text") or "", 1.0),
    ]
    for a in (entry.get("aliases") or []):
        fields.append((a, 2.5))
    wt = weighted_tokens(fields)
    for a in (entry.get("aliases") or []):
        al = str(a or "").strip().lower()
        if al and wt.get(al, 0.0) < 2.5:
            wt[al] = 2.5
    return wt


def gf_upsert_row(conn, gid, entry, importance):
    eid = str(entry.get("id") or "")
    if not eid:
        return
    extra = {k: v for k, v in entry.items() if k not in _GF_CORE_KEYS}
    conn.execute(
        "INSERT INTO group_facts("
        "group_id, id, topic, text, ts, hits, status, importance,"
        " aliases_json, superseded_json, source_event_ids_json,"
        " evidence_spans_json, extra_json"
        ") VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?) "
        "ON CONFLICT(group_id, id) DO UPDATE SET "
        "topic=excluded.topic, text=excluded.text, ts=excluded.ts, "
        "hits=excluded.hits, status=excluded.status, importance=excluded.importance, "
        "aliases_json=excluded.aliases_json, superseded_json=excluded.superseded_json, "
        "source_event_ids_json=excluded.source_event_ids_json, "
        "evidence_spans_json=excluded.evidence_spans_json, extra_json=excluded.extra_json",
        (
            str(gid), eid,
            str(entry.get("topic") or ""),
            str(entry.get("text") or ""),
            float(entry.get("ts") or 0.0),
            int(entry.get("hits") or 1),
            str(entry.get("status") or "active"),
            float(importance),
            _jdumps(list(entry.get("aliases") or [])),
            _jdumps(list(entry.get("superseded") or [])),
            _jdumps(list(entry.get("source_event_ids") or [])),
            _jdumps(list(entry.get("evidence_spans") or [])),
            _jdumps(extra),
        ),
    )
    conn.execute("DELETE FROM group_fact_tokens WHERE group_id=? AND fact_id=?", (str(gid), eid))
    wt = gf_tokens_for_entry(entry)
    if wt:
        conn.executemany(
            "INSERT OR IGNORE INTO group_fact_tokens(group_id, token, fact_id, weight) VALUES(?,?,?,?)",
            [(str(gid), tok, eid, w) for tok, w in wt.items()],
        )


def gf_sync_from_json(conn, legacy_path, importance_fn):
    """Import legacy group_facts.json into SQLite if missing from sync or modified externally."""
    if not legacy_is_newer(conn, "group_facts", legacy_path):
        return False
    try:
        with open(legacy_path, encoding="utf-8") as f:
            got = json.load(f) or {}
    except Exception:
        try:
            import safe_store
            safe_store.preserve_corrupt(legacy_path)
        except Exception:
            pass
        return False
    groups = got.get("groups") if isinstance(got, dict) else None
    if not isinstance(groups, dict):
        return False
    # Merge/update entries from legacy JSON without destroying unaffected groups
    for gid, g in groups.items():
        if not isinstance(g, dict):
            continue
        ents = g.get("entries") or []
        seen_ids = set()
        for e in ents:
            if not isinstance(e, dict) or not e.get("id"):
                continue
            eid = str(e["id"])
            seen_ids.add(eid)
            gf_upsert_row(conn, gid, e, importance_fn(e))
        # Remove deleted IDs in that group if legacy file was externally edited
        existing = [r["id"] for r in conn.execute("SELECT id FROM group_facts WHERE group_id=?", (str(gid),))]
        stale = [eid for eid in existing if eid not in seen_ids]
        for eid in stale:
            conn.execute("DELETE FROM group_facts WHERE group_id=? AND id=?", (str(gid), eid))
            conn.execute("DELETE FROM group_fact_tokens WHERE group_id=? AND fact_id=?", (str(gid), eid))
    record_legacy_sync(conn, "group_facts", legacy_path)
    conn.commit()
    return True


def gf_replace_all(conn, data, importance_fn):
    groups = (data or {}).get("groups") or {}
    conn.execute("DELETE FROM group_fact_tokens")
    conn.execute("DELETE FROM group_facts")
    for gid, g in groups.items():
        if not isinstance(g, dict):
            continue
        for e in (g.get("entries") or []):
            if isinstance(e, dict) and e.get("id"):
                gf_upsert_row(conn, gid, e, importance_fn(e))
    conn.commit()


def gf_query_candidates(conn, gid, qtokens, limit=400, include_archived=False):
    """Use inverted token index in SQLite with exact per-group IDF ranking."""
    q = sorted({str(t) for t in (qtokens or ()) if str(t)})
    if not q:
        return []
    row_cnt = conn.execute("SELECT COUNT(*) AS n FROM group_facts WHERE group_id=?", (str(gid),)).fetchone()
    doc_count = int((row_cnt["n"] if row_cnt else 0) or 0)
    if doc_count <= 0:
        return []
    idf = idf_weights(conn, "group_fact_tokens", "token", doc_count, q,
                      extra_where="group_id=?", extra_params=(str(gid),))
    if not idf:
        return []
    values_sql = ", ".join("(?,?)" for _ in idf)
    cte_params = []
    for tok, w in idf.items():
        cte_params.extend((tok, float(w)))
    status_clause = "f.status != 'pending_review'" if include_archived else "f.status NOT IN ('pending_review','archived')"
    sql = (
        "WITH qt(token, idf) AS (VALUES " + values_sql + "), "
        "ranked AS ("
        "  SELECT t.fact_id, "
        "         SUM(t.weight * qt.idf) + COUNT(DISTINCT t.token) * 0.5 AS tok_score "
        "  FROM group_fact_tokens t "
        "  JOIN qt ON qt.token = t.token "
        "  WHERE t.group_id = ? "
        "  GROUP BY t.fact_id"
        ") "
        "SELECT f.*, ranked.tok_score "
        "FROM ranked "
        "JOIN group_facts f ON f.group_id = ? AND f.id = ranked.fact_id "
        "WHERE " + status_clause + " "
        "ORDER BY ranked.tok_score DESC, f.importance DESC, f.ts DESC "
        "LIMIT ?"
    )
    # Reorder params so CTE values come first, then WHERE t.group_id=?, JOIN f.group_id=?, LIMIT
    all_params = cte_params + [str(gid), str(gid), max(1, int(limit))]
    rows = []
    for r in conn.execute(sql, all_params):
        d = gf_row_to_dict(r)
        d["_tok_score"] = float(r["tok_score"] or 0.0)
        rows.append(d)
    return rows


# ── Strict Read-Only Helpers for retrieval_objects & dashboard ─────────────────


def _ro_check_store(data_dir, store_name, json_rel):
    """Resolve authoritative read-only source: ('db', conn) | ('json', path) | ('absent', None) | ('unreadable', err)."""
    base = str(data_dir or os.getenv("DATA_DIR", "./data") or "./data")
    json_path = os.path.join(base, json_rel)
    db_path = os.path.join(os.path.dirname(os.path.abspath(json_path)), "memory.db")
    json_exists = os.path.isfile(json_path)
    if os.path.isfile(db_path):
        try:
            conn = open_ro(db_path)
            if conn is not None:
                # Verify integrity by checking legacy_sync vs external JSON edit
                if not json_exists or not legacy_is_newer(conn, store_name, json_path):
                    return "db", conn
                # External JSON was written/modified more recently than legacy_sync: read JSON read-only
        except sqlite3.Error as exc:
            if not json_exists:
                return "unreadable", type(exc).__name__
    if json_exists:
        return "json", json_path
    return "absent", None


def ro_group_facts(data_dir, *, candidate_query="", scopes=None):
    """Read group facts strictly read-only for R01 retrieval_objects."""
    kind, src = _ro_check_store(data_dir, "group_facts", os.path.join("memory", "group_facts.json"))
    if kind in ("absent", "unreadable"):
        return None, kind
    close_after = False
    try:
        if kind == "db":
            conn = src
            close_after = not _ro_is_managed(conn)
            target_gids = None
            if scopes:
                gids = [s.split(":", 1)[1] for s in scopes if str(s).startswith("group:") and ":" in str(s)]
                if gids:
                    target_gids = sorted(set(gids))
            qtok = text_tokens.tokens(candidate_query) if candidate_query else set()
            out = {}
            if target_gids is None:
                target_gids = [r["group_id"] for r in conn.execute("SELECT DISTINCT group_id FROM group_facts")]
            for gid in target_gids:
                if qtok:
                    rows = gf_query_candidates(conn, gid, qtok, limit=160, include_archived=True)
                    # Also include topic exact matches or newest active if few token hits
                    if not rows:
                        rows = [
                            gf_row_to_dict(r)
                            for r in conn.execute(
                                "SELECT * FROM group_facts WHERE group_id=? AND status != 'pending_review' "
                                "ORDER BY ts DESC LIMIT 60", (gid,)
                            )
                        ]
                else:
                    rows = [
                        gf_row_to_dict(r)
                        for r in conn.execute(
                            "SELECT * FROM group_facts WHERE group_id=? AND status != 'pending_review' "
                            "ORDER BY ts DESC LIMIT 300", (gid,)
                        )
                    ]
                out[gid] = rows
            return out, None
        with open(src, encoding="utf-8") as handle:
            data = json.load(handle)
        if not isinstance(data, dict):
            return None, "unreadable"
        out = {}
        for gid, grp in (data.get("groups") or {}).items():
            ents = (grp or {}).get("entries") or []
            out[str(gid)] = [e for e in ents if isinstance(e, dict) and e.get("status") != "pending_review"]
        return out, None
    except Exception:
        return None, "unreadable"
    finally:
        if close_after and isinstance(src, sqlite3.Connection):
            try:
                src.close()
            except Exception:
                pass


def ro_group_facts_page(data_dir, group_id, page, query, page_size=40):
    """Read-only indexed paging for website/ceylan_dashboard_memory.py."""
    kind, src = _ro_check_store(data_dir, "group_facts", os.path.join("memory", "group_facts.json"))
    if kind != "db":
        return None
    conn = src
    close_after = not _ro_is_managed(conn)
    try:
        gid = str(group_id)
        totals_row = conn.execute(
            "SELECT COUNT(*) AS facts,"
            " COALESCE(SUM(CASE WHEN source_event_ids_json NOT IN ('','[]') THEN 1 ELSE 0 END),0) AS source_linked,"
            " COALESCE(SUM(CASE WHEN status='archived' THEN 1 ELSE 0 END),0) AS archived,"
            " COALESCE(SUM(CASE WHEN status='pending_review' THEN 1 ELSE 0 END),0) AS pending_review "
            "FROM group_facts WHERE group_id=? AND TRIM(text) != ''",
            (gid,),
        ).fetchone()
        facts_cnt = int(totals_row["facts"] or 0)
        q = str(query or "").strip()
        if q:
            like_pat = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
            matched = int(conn.execute(
                "SELECT COUNT(*) FROM group_facts WHERE group_id=? AND TRIM(text) != '' "
                "AND (topic LIKE ? ESCAPE '\\' OR text LIKE ? ESCAPE '\\')",
                (gid, like_pat, like_pat),
            ).fetchone()[0] or 0)
            pages = max(1, (matched + page_size - 1) // page_size)
            page = min(max(1, page), pages)
            offset = (page - 1) * page_size
            sql_rows = conn.execute(
                "SELECT * FROM group_facts WHERE group_id=? AND TRIM(text) != '' "
                "AND (topic LIKE ? ESCAPE '\\' OR text LIKE ? ESCAPE '\\') "
                "ORDER BY ts DESC LIMIT ? OFFSET ?",
                (gid, like_pat, like_pat, page_size, offset),
            ).fetchall()
        else:
            matched = facts_cnt
            pages = max(1, (matched + page_size - 1) // page_size)
            page = min(max(1, page), pages)
            offset = (page - 1) * page_size
            sql_rows = conn.execute(
                "SELECT * FROM group_facts WHERE group_id=? AND TRIM(text) != '' "
                "ORDER BY ts DESC LIMIT ? OFFSET ?",
                (gid, page_size, offset),
            ).fetchall()
        rows = []
        comp_cnt = 0
        # Count historical summaries in SQL efficiently if small or via JSON extract
        comp_cnt = int(conn.execute(
            "SELECT COUNT(*) FROM group_facts WHERE group_id=? AND extra_json LIKE '%\"compressed\": true%'",
            (gid,),
        ).fetchone()[0] or 0)
        for r in sql_rows:
            d = gf_row_to_dict(r)
            revs = [str(old.get("text") or "") for old in (d.get("superseded") or [])
                    if isinstance(old, dict) and old.get("text")]
            rows.append({
                "topic": d.get("topic") or "",
                "text": d["text"],
                "ts": d.get("ts"),
                "status": d.get("status") or "active",
                "sources": len(d.get("source_event_ids") or []),
                "historic_summary": bool(d.get("compressed")),
                "prior_versions": revs,
            })
        return {
            "ok": True,
            "page": page,
            "pages": pages,
            "matched": matched,
            "rows": rows,
            "totals": {
                "facts": facts_cnt,
                "source_linked": int(totals_row["source_linked"] or 0),
                "archived": int(totals_row["archived"] or 0),
                "pending_review": int(totals_row["pending_review"] or 0),
                "historical_summaries": comp_cnt,
                "invalid": 0,
            },
        }
    finally:
        if close_after:
            try:
                conn.close()
            except Exception:
                pass


# ── World Knowledge Helpers ───────────────────────────────────────────────────


def wk_row_to_dict(row, *, raw=False):
    extra = _jloads(row["extra_json"], {})
    cat = str(row["category"] or "")
    out = dict(extra) if not raw else dict(extra)
    out.update({
        "key": str(row["key"]),
        "title": str(row["title"] or row["key"]),
        "summary": str(row["summary"] or ""),
        "ts": float(row["ts"] or 0.0),
        "source": str(row["source"] or ""),
        "category": cat if raw else (cat or "其他"),
        "status": str(row["status"] or "active"),
        "provenance": str(row["provenance"] or row["source"] or ""),
        "evidence_url": str(row["evidence_url"] or ""),
        "evidence": str(row["evidence"] or ""),
        "verified": None if row["verified"] is None else bool(row["verified"]),
        "quarantine_reason": str(row["quarantine_reason"] or ""),
        "quarantined_at": float(row["quarantined_at"] or 0.0),
        "first_seen": float(row["first_seen"] or row["ts"] or 0.0),
        "merged_from": str(row["merged_from"] or ""),
        "merged_into": str(row["merged_into"] or ""),
    })
    return out


_WK_CORE_KEYS = frozenset({
    "key", "title", "summary", "ts", "source", "category", "status",
    "provenance", "evidence_url", "evidence", "verified",
    "quarantine_reason", "quarantined_at", "first_seen",
    "merged_from", "merged_into",
})


def wk_upsert_row(conn, rec, *, raw_category=None):
    key = str(rec.get("key") or "").strip()
    if not key:
        return
    extra = {k: v for k, v in rec.items() if k not in _WK_CORE_KEYS}
    cat_val = str(rec.get("category") or "") if raw_category is None else str(raw_category)
    ver = rec.get("verified")
    ver_int = None if ver is None else (1 if ver else 0)
    conn.execute(
        "INSERT INTO world_knowledge("
        "key, title, summary, ts, source, category, status, provenance,"
        " evidence_url, evidence, verified, quarantine_reason, quarantined_at,"
        " first_seen, merged_from, merged_into, extra_json"
        ") VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) "
        "ON CONFLICT(key) DO UPDATE SET "
        "title=excluded.title, summary=excluded.summary, ts=excluded.ts,"
        " source=excluded.source, category=excluded.category, status=excluded.status,"
        " provenance=excluded.provenance, evidence_url=excluded.evidence_url,"
        " evidence=excluded.evidence, verified=excluded.verified,"
        " quarantine_reason=excluded.quarantine_reason, quarantined_at=excluded.quarantined_at,"
        " first_seen=excluded.first_seen, merged_from=excluded.merged_from,"
        " merged_into=excluded.merged_into, extra_json=excluded.extra_json",
        (
            key, str(rec.get("title") or key), str(rec.get("summary") or ""),
            float(rec.get("ts") or 0.0), str(rec.get("source") or ""),
            cat_val, str(rec.get("status") or "active"),
            str(rec.get("provenance") or rec.get("source") or ""),
            str(rec.get("evidence_url") or ""), str(rec.get("evidence") or ""),
            ver_int, str(rec.get("quarantine_reason") or ""),
            float(rec.get("quarantined_at") or 0.0),
            float(rec.get("first_seen") or rec.get("ts") or 0.0),
            str(rec.get("merged_from") or ""), str(rec.get("merged_into") or ""),
            _jdumps(extra),
        ),
    )
    conn.execute("DELETE FROM world_knowledge_tokens WHERE kb_key=?", (key,))
    wt = weighted_tokens([
        (key, 3.0),
        (rec.get("title") or "", 2.0),
        (rec.get("summary") or "", 1.0),
    ])
    if wt:
        conn.executemany(
            "INSERT OR IGNORE INTO world_knowledge_tokens(token, kb_key, weight) VALUES(?,?,?)",
            [(tok, key, w) for tok, w in wt.items()],
        )


def wk_sync_from_json(conn, legacy_path, norm_fn=None):
    if not legacy_is_newer(conn, "world_knowledge", legacy_path):
        return False
    try:
        with open(legacy_path, encoding="utf-8") as f:
            got = json.load(f) or {}
    except Exception:
        try:
            import safe_store
            safe_store.preserve_corrupt(legacy_path)
        except Exception:
            pass
        return False
    topics = got.get("topics") if isinstance(got, dict) else None
    if not isinstance(topics, list):
        return False
    conn.execute("DELETE FROM world_knowledge_tokens")
    conn.execute("DELETE FROM world_knowledge")
    for raw_it in topics:
        if not isinstance(raw_it, dict):
            continue
        raw_cat = str(raw_it.get("category") or "").strip()
        rec = norm_fn(raw_it) if norm_fn else raw_it
        if rec:
            wk_upsert_row(conn, rec, raw_category=raw_cat)
    record_legacy_sync(conn, "world_knowledge", legacy_path)
    conn.commit()
    return True


def ro_world_knowledge(data_dir, *, candidate_query="", limit=0):
    kind, src = _ro_check_store(data_dir, "world_knowledge", os.path.join("memory", "world_knowledge.json"))
    if kind in ("absent", "unreadable"):
        return None, kind
    close_after = False
    try:
        if kind == "db":
            conn = src
            close_after = not _ro_is_managed(conn)
            qtok = text_tokens.tokens(candidate_query) if candidate_query else set()
            if qtok:
                doc_cnt = int(conn.execute("SELECT COUNT(*) FROM world_knowledge WHERE status='active'").fetchone()[0] or 0)
                idf = idf_weights(conn, "world_knowledge_tokens", "token", doc_cnt, qtok)
                if idf:
                    vals = ", ".join("(?,?)" for _ in idf)
                    params = []
                    for tok, w in idf.items():
                        params.extend((tok, float(w)))
                    lim = int(limit or 120)
                    sql = (
                        "WITH qt(token, idf) AS (VALUES " + vals + "), "
                        "ranked AS (SELECT t.kb_key, SUM(t.weight * qt.idf) AS sc "
                        "FROM world_knowledge_tokens t JOIN qt ON qt.token = t.token GROUP BY t.kb_key) "
                        "SELECT k.* FROM ranked JOIN world_knowledge k ON k.key = ranked.kb_key "
                        "WHERE k.status='active' ORDER BY ranked.sc DESC, k.ts DESC LIMIT ?"
                    )
                    rows = [wk_row_to_dict(r) for r in conn.execute(sql, params + [lim])]
                    if rows:
                        return rows, None
            sql = "SELECT * FROM world_knowledge WHERE status='active' ORDER BY ts DESC"
            params = ()
            if limit:
                sql += " LIMIT ?"
                params = (int(limit),)
            return [wk_row_to_dict(r) for r in conn.execute(sql, params)], None
        with open(src, encoding="utf-8") as handle:
            data = json.load(handle)
        if not isinstance(data, dict):
            return None, "unreadable"
        import knowledge_base
        out = []
        for x in data.get("topics") or []:
            rec = knowledge_base._norm_record(x)
            if rec and knowledge_base.is_active(rec):
                out.append(rec)
        return out, None
    except Exception:
        return None, "unreadable"
    finally:
        if close_after and isinstance(src, sqlite3.Connection):
            try:
                src.close()
            except Exception:
                pass


# ── Vision Notes Helpers ──────────────────────────────────────────────────────


def vn_note_text(note):
    parts = []
    for f in ("intent", "scene", "people_action", "mood", "meme_guess"):
        val = str((note or {}).get(f) or "").strip()
        if val:
            parts.append(val)
    objs = [str(x).strip() for x in ((note or {}).get("objects") or []) if str(x or "").strip()]
    if objs:
        parts.append(" ".join(objs[:8]))
    written = str((note or {}).get("text_in_image") or "").strip()
    if written:
        parts.append(written[:120])
    return " ".join(parts)


def vn_upsert_row(conn, key, note):
    if not isinstance(note, dict) or not key:
        return
    conn.execute(
        "INSERT INTO vision_notes(key, sha, session, visibility, sensitive, ts, source, run_id, payload_json) "
        "VALUES(?,?,?,?,?,?,?,?,?) "
        "ON CONFLICT(key) DO UPDATE SET "
        "sha=excluded.sha, session=excluded.session, visibility=excluded.visibility,"
        " sensitive=excluded.sensitive, ts=excluded.ts, source=excluded.source,"
        " run_id=excluded.run_id, payload_json=excluded.payload_json",
        (
            str(key), str(note.get("sha") or ""), str(note.get("session") or ""),
            str(note.get("visibility") or "private"), 1 if note.get("sensitive") else 0,
            float(note.get("ts") or 0.0), str(note.get("source") or ""),
            str(note.get("run_id") or ""), _jdumps(note),
        ),
    )
    conn.execute("DELETE FROM vision_note_tokens WHERE note_key=?", (str(key),))
    wt = weighted_tokens([(vn_note_text(note), 1.0)])
    if wt:
        conn.executemany(
            "INSERT OR IGNORE INTO vision_note_tokens(token, note_key, weight) VALUES(?,?,?)",
            [(tok, str(key), w) for tok, w in wt.items()],
        )


def vn_sync_from_json(conn, legacy_path):
    if not legacy_is_newer(conn, "vision_notes", legacy_path):
        return False
    try:
        with open(legacy_path, encoding="utf-8") as f:
            got = json.load(f) or {}
    except Exception:
        try:
            import safe_store
            safe_store.preserve_corrupt(legacy_path)
        except Exception:
            pass
        return False
    if not isinstance(got, dict):
        return False
    conn.execute("DELETE FROM vision_note_tokens")
    conn.execute("DELETE FROM vision_notes")
    for k, rec in got.items():
        if isinstance(rec, dict):
            vn_upsert_row(conn, str(k), rec)
    record_legacy_sync(conn, "vision_notes", legacy_path)
    conn.commit()
    return True


def ro_vision_notes(data_dir, *, candidate_query="", limit=0):
    kind, src = _ro_check_store(data_dir, "vision_notes", os.path.join("memory", "vision_notes.json"))
    if kind in ("absent", "unreadable"):
        return None, kind
    close_after = False
    try:
        if kind == "db":
            conn = src
            close_after = not _ro_is_managed(conn)
            qtok = text_tokens.tokens(candidate_query) if candidate_query else set()
            if qtok:
                doc_cnt = int(conn.execute("SELECT COUNT(*) FROM vision_notes").fetchone()[0] or 0)
                idf = idf_weights(conn, "vision_note_tokens", "token", doc_cnt, qtok)
                if idf:
                    vals = ", ".join("(?,?)" for _ in idf)
                    params = []
                    for tok, w in idf.items():
                        params.extend((tok, float(w)))
                    lim = int(limit or 120)
                    sql = (
                        "WITH qt(token, idf) AS (VALUES " + vals + "), "
                        "ranked AS (SELECT t.note_key, SUM(t.weight * qt.idf) AS sc "
                        "FROM vision_note_tokens t JOIN qt ON qt.token = t.token GROUP BY t.note_key) "
                        "SELECT v.key, v.payload_json FROM ranked JOIN vision_notes v ON v.key = ranked.note_key "
                        "ORDER BY ranked.sc DESC, v.ts DESC LIMIT ?"
                    )
                    out = {}
                    for r in conn.execute(sql, params + [lim]):
                        rec = _jloads(r["payload_json"], {})
                        if rec:
                            out[str(r["key"])] = rec
                    if out:
                        return out, None
            sql = "SELECT key, payload_json FROM vision_notes ORDER BY ts DESC"
            params = ()
            if limit:
                sql += " LIMIT ?"
                params = (int(limit),)
            out = {}
            for r in conn.execute(sql, params):
                rec = _jloads(r["payload_json"], {})
                if rec:
                    out[str(r["key"])] = rec
            return out, None
        with open(src, encoding="utf-8") as handle:
            data = json.load(handle)
        if not isinstance(data, dict):
            return None, "unreadable"
        return data, None
    except Exception:
        return None, "unreadable"
    finally:
        if close_after and isinstance(src, sqlite3.Connection):
            try:
                src.close()
            except Exception:
                pass


# ── Custom Memory & Session History Helpers (Read-Only Dashboard Support) ──────


def ro_session_histories(data_dir):
    kind, src = _ro_check_store(data_dir, "histories", os.path.join("memory", "histories.json"))
    if kind in ("absent", "unreadable"):
        return None
    close_after = False
    try:
        if kind == "db":
            conn = src
            close_after = not _ro_is_managed(conn)
            out = {}
            for r in conn.execute("SELECT * FROM session_histories ORDER BY updated DESC"):
                out[str(r["session_key"])] = {
                    "kind": r["kind"] or "other",
                    "user_id": r["user_id"],
                    "group_id": r["group_id"],
                    "turns": _jloads(r["turns_json"], []),
                    "updated": float(r["updated"] or 0.0),
                }
            return out
        with open(src, encoding="utf-8") as f:
            raw = json.load(f)
        return raw if isinstance(raw, dict) else {}
    except Exception:
        return None
    finally:
        if close_after and isinstance(src, sqlite3.Connection):
            try:
                src.close()
            except Exception:
                pass


def ro_private_memories(data_dir):
    kind, src = _ro_check_store(data_dir, "private_memory", os.path.join("memory", "private_memory.json"))
    if kind in ("absent", "unreadable"):
        return {}
    close_after = False
    try:
        if kind == "db":
            conn = src
            close_after = not _ro_is_managed(conn)
            return {
                str(r["session_key"]): str(r["summary"] or "")
                for r in conn.execute("SELECT session_key, summary FROM private_memories")
            }
        with open(src, encoding="utf-8") as f:
            raw = json.load(f)
        return raw if isinstance(raw, dict) else {}
    except Exception:
        return {}
    finally:
        if close_after and isinstance(src, sqlite3.Connection):
            try:
                src.close()
            except Exception:
                pass


# ── Migration & Maintenance Utility ──────────────────────────────────────────


def migrate_all(data_dir=None, *, dry_run=False):
    """Migrate all memory stores in `data_dir` into SQLite and run PRAGMA quick_check."""
    base = str(data_dir or os.getenv("DATA_DIR", "./data") or "./data")
    prev_dd = os.environ.get("DATA_DIR")
    prev_pd = os.environ.get("PERSONA_DATA_DIR")
    os.environ["DATA_DIR"] = base
    os.environ["PERSONA_DATA_DIR"] = os.path.join(base, "persona")
    summary = {"data_dir": base, "dry_run": bool(dry_run), "stores": {}}
    try:
        if dry_run:
            for name, rel in (
                ("group_facts", "memory/group_facts.json"),
                ("world_knowledge", "memory/world_knowledge.json"),
                ("member_profiles", "memory/member_profiles.json"),
                ("custom_memory", "memory/custom_memory.json"),
                ("vision_notes", "memory/vision_notes.json"),
                ("histories", "memory/histories.json"),
                ("private_memory", "memory/private_memory.json"),
                ("history_log", "memory/history_log.jsonl"),
                ("persona_db", "persona/persona.db"),
            ):
                summary["stores"][name] = os.path.isfile(os.path.join(base, rel))
            import self_model as sm
            summary["stores"]["cognition_db"] = os.path.isfile(sm._db_path())
            return summary

        import group_memory_store as gms
        import knowledge_base as kb
        import member_memory as mm
        import custom_memory as cm
        import vision_notes as vn
        import worldbook_store as wb
        import history_log as hl
        import persona_store as ps
        import self_model as sm

        gms._load(force=True)
        kb.load()
        mm._load(force=True)
        cm.load()
        vn._load()
        hl._sync_sqlite_if_needed()
        wb_store = wb.WorldbookStore(base)
        active_wb = wb_store.load_active()
        if active_wb:
            wb_store._ensure_sqlite_index(active_wb)

        # Backfill histories.json & private_memory.json if present
        hist_json = os.path.join(base, "memory", "histories.json")
        pm_json = os.path.join(base, "memory", "private_memory.json")
        if os.path.isfile(hist_json) or os.path.isfile(pm_json):
            import qq_bridge.history as qhist
            qhist.sync_sqlite_from_legacy(base)

        # Ensure token indexes on persona & self_model ledgers
        ps.counts()
        c = sm._db()
        c.close()

        with rw_conn(default_db_path(base)) as conn:
            qc = conn.execute("PRAGMA quick_check").fetchone()[0]
            summary["quick_check"] = qc
            for tbl in ("group_facts", "world_knowledge", "member_profiles",
                        "custom_memory", "vision_notes", "session_histories",
                        "private_memories", "history_turns", "worldbook_entries"):
                summary["stores"][tbl] = int(conn.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0])
    finally:
        if prev_dd is None:
            os.environ.pop("DATA_DIR", None)
        else:
            os.environ["DATA_DIR"] = prev_dd
        if prev_pd is None:
            os.environ.pop("PERSONA_DATA_DIR", None)
        else:
            os.environ["PERSONA_DATA_DIR"] = prev_pd
    return summary


if __name__ == "__main__":
    import argparse

    ap = argparse.ArgumentParser(description="Unified SQLite Memory Store Migration")
    ap.add_argument("--data-dir", default=None)
    ap.add_argument("--migrate", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ns = ap.parse_args()
    if ns.migrate or ns.dry_run:
        print(json.dumps(migrate_all(ns.data_dir, dry_run=ns.dry_run), ensure_ascii=False, indent=2))
