"""Verified, scoped workflows for an already-open QQ or Qzone screen."""

from contextlib import closing, contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import time

from .driver import DesktopError, DesktopNotInvoked, MAX_VALUE


READ_FEATURES = {"chat.read", "space.read"}
STATE_FEATURES = {"profile.signature", "profile.avatar", "space.like", "space.visibility"}
EVENT_FEATURES = {"chat.private", "chat.group", "chat.forward", "space.publish", "space.comment"}
FEATURES = READ_FEATURES | STATE_FEATURES | EVENT_FEATURES
LINE_BREAK = re.compile(r"\r\n?|\n")


def _text(value, maximum=MAX_VALUE, *, empty=False):
    return (isinstance(value, str) and len(value) <= maximum and "\x00" not in value
            and (empty or bool(value.strip())))


def _selector(value):
    return _text(value, 180) and value not in {"id:", "name:"}


def _selector_key(value):
    return value if value.startswith(("id:", "name:")) else "name:" + value


def validate(plan):
    if not isinstance(plan, dict) or type(plan.get("version")) is not int or plan["version"] != 1:
        raise ValueError("Expected a version 1 workflow plan.")
    feature = plan.get("feature")
    if not isinstance(feature, str) or feature not in FEATURES:
        raise ValueError("Unsupported workflow feature.")
    fields = {"version", "feature", "account", "target", "receipt"}
    if feature not in READ_FEATURES:
        fields.update({"operation_id", "fields", "submit", "expected"})
    elif "line_mode" in plan:
        if plan["line_mode"] not in ("snapshot", "terminated"):
            raise ValueError("The polling line mode must be snapshot or terminated.")
        fields.add("line_mode")
    if set(plan) != fields:
        raise ValueError("Unexpected or missing workflow fields.")
    guards = {}
    for key in ("account", "target"):
        guard = plan[key]
        if (not isinstance(guard, dict) or set(guard) != {"control", "equals"}
                or not _selector(guard["control"]) or not _text(guard["equals"], 200)):
            raise ValueError("Each account and target needs an exact control and value.")
        if _selector_key(guard["control"]) in {_selector_key(item) for item in guards}:
            raise ValueError("The account and target must use separate controls.")
        guards[guard["control"]] = guard["equals"]
    if not _selector(plan["receipt"]):
        raise ValueError("An exact receipt control is required.")
    if feature in READ_FEATURES:
        return guards
    if (not _text(plan["operation_id"], 96)
            or any(not (char.isascii() and (char.isalnum() or char in "._-"))
                   for char in plan["operation_id"])):
        raise ValueError("Provide a stable operation ID of letters, numbers, dots, dashes or underscores.")
    if (not _selector(plan["submit"]) or not _text(plan["expected"], 4096, empty=feature in STATE_FEATURES)
            or (feature in EVENT_FEATURES and LINE_BREAK.search(plan["expected"]))):
        raise ValueError("A submit control and a valid expected result are required.")
    editable = plan["fields"]
    if (not isinstance(editable, dict) or len(editable) > 8
            or any(not _selector(key) or not _text(value, 4096, empty=True)
                   for key, value in editable.items())):
        raise ValueError("Provide up to eight exact editable controls.")
    edit_keys = {_selector_key(item) for item in editable}
    guard_keys = {_selector_key(item) for item in guards}
    action_keys = {_selector_key(plan["submit"]), _selector_key(plan["receipt"])}
    if len(edit_keys) != len(editable) or edit_keys & (guard_keys | action_keys):
        raise ValueError("Editable controls must be distinct from guards, the submit control and the receipt.")
    if len(action_keys) != 2 or action_keys & guard_keys:
        raise ValueError("The submit control, guards and receipt must be distinct.")
    return guards


def load_plan(path):
    maximum = 192 * 1024
    with Path(path).open("rb") as file:
        data = file.read(maximum + 1)
    if len(data) > maximum:
        raise ValueError("The workflow plan exceeds the size limit.")
    def unique(pairs):
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError("The workflow repeats a JSON object key.")
        return result
    plan = json.loads(data.decode("utf-8-sig"), object_pairs_hook=unique)
    validate(plan)
    return plan


def _digest(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _fingerprint(plan):
    return _digest(json.dumps(plan, ensure_ascii=True, sort_keys=True))


@contextmanager
def _lock(state):
    """Serialize UI operations that share this journal, including other processes."""
    lock_path = state.with_suffix(state.suffix + ".lock")
    handle = os.open(lock_path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        if os.name == "nt":
            import msvcrt
            try:
                msvcrt.locking(handle, msvcrt.LK_NBLCK, 1)
            except OSError as exc:
                raise DesktopError("Another workflow owns this journal.") from exc
        else:
            import fcntl
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise DesktopError("Another workflow owns this journal.") from exc
        yield
    finally:
        os.close(handle)


def _verified(feature, expected, baseline_length, baseline_digest, observed):
    if feature in STATE_FEATURES:
        return observed == expected
    if len(observed) <= baseline_length or _digest(observed[:baseline_length]) != baseline_digest:
        return False
    suffix = observed[baseline_length:]
    if baseline_length and observed[baseline_length - 1] not in "\r\n" and not suffix.startswith(("\r", "\n")):
        return False
    return LINE_BREAK.split(suffix).count(expected) == 1


def _reply(plan, status, **fields):
    return {"feature": plan["feature"], "status": status, **fields}


def _init_journal(db):
    with db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("""CREATE TABLE IF NOT EXISTS action (
            id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, verified INTEGER NOT NULL,
            baseline_length INTEGER NOT NULL, baseline_digest TEXT NOT NULL)""")
        columns = {row[1] for row in db.execute("PRAGMA table_info(action)")}
        if "phase" not in columns:
            db.execute("ALTER TABLE action ADD COLUMN phase TEXT NOT NULL DEFAULT 'legacy'")
        if "scope" not in columns:
            db.execute("ALTER TABLE action ADD COLUMN scope TEXT")
        db.execute("CREATE INDEX IF NOT EXISTS action_pending_scope ON action(scope) WHERE phase='armed'")


def run(driver, pid, plan, *, apply=False, state=None):
    guards = validate(plan)
    feature = plan["feature"]
    receipt = plan["receipt"]

    def read(selector):
        return driver.request(pid, "read", selector, guards=guards)

    if feature in READ_FEATURES:
        return _reply(plan, "observed", value=read(receipt))
    if not apply:
        read(receipt)
        return _reply(plan, "scope_verified")
    if state is None:
        raise ValueError("An explicit journal path is required for mutations.")

    state = Path(state).resolve()
    state.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    key = plan["operation_id"]
    fingerprint = _fingerprint(plan)
    scope = _digest(json.dumps([plan[item]["equals"] for item in ("account", "target")]))
    with _lock(state):
        if not state.exists():
            os.close(os.open(state, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
        with closing(sqlite3.connect(state, timeout=2)) as db:
            db.execute("PRAGMA synchronous=FULL")
            _init_journal(db)
            row = db.execute("SELECT fingerprint, verified, baseline_length, baseline_digest, phase "
                             "FROM action WHERE id=?", (key,)).fetchone()
            if row:
                if row[0] != fingerprint:
                    raise ValueError("This operation ID already belongs to a different plan.")
                if row[1]:
                    return _reply(plan, "verified", replay=True, submit_attempted=False, evidence=row[4])
                if row[4] == "armed":
                    return _reconcile(db, driver, pid, plan, guards, row[2], row[3], attempted=False)
                if row[4] == "retired":
                    return _reply(plan, "unknown", replay=True, submit_attempted=False,
                                  reason="retired_without_receipt")
                if row[4] != "preparing":
                    return _reply(plan, "unknown", replay=True, submit_attempted=False,
                                  reason="submission_stage_unrecorded")
            if db.execute("SELECT 1 FROM action WHERE scope=? AND phase='armed'", (scope,)).fetchone():
                return _reply(plan, "not_submitted", replay=False, submit_attempted=False,
                              reason="pending_in_scope")

            baseline = read(receipt)
            size, digest = len(baseline), _digest(baseline)
            satisfied = feature in STATE_FEATURES and baseline == plan["expected"]
            phase = "already_satisfied" if satisfied else "preparing"
            with db:
                db.execute("""INSERT INTO action
                    (id, fingerprint, verified, baseline_length, baseline_digest, phase, scope)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(id) DO UPDATE SET verified=excluded.verified,
                        baseline_length=excluded.baseline_length, baseline_digest=excluded.baseline_digest,
                        phase=excluded.phase""", (key, fingerprint, satisfied, size, digest, phase, scope))
            if satisfied:
                return _reply(plan, "verified", replay=False, submit_attempted=False, evidence=phase)
            try:
                for selector, value in sorted(plan["fields"].items()):
                    driver.request(pid, "write", selector, value, guards=guards)
                    if read(selector) != value:
                        raise DesktopError("A prepared field did not match its intended value.")
                if read(receipt) != baseline:
                    raise DesktopError("The result changed before submission.")
            except DesktopError:
                return _reply(plan, "not_submitted", replay=False, submit_attempted=False,
                              reason="preparation_unverified")
            submit_guards = {**guards, **plan["fields"], receipt: baseline}
            with db:
                db.execute("UPDATE action SET phase='armed' WHERE id=?", (key,))
            try:
                driver.request(pid, "invoke", plan["submit"], guards=submit_guards)
            except DesktopNotInvoked:
                with db:
                    db.execute("UPDATE action SET phase='preparing' WHERE id=?", (key,))
                return _reply(plan, "not_submitted", replay=False, submit_attempted=False,
                              reason="submit_preflight_rejected")
            except DesktopError:
                return _reply(plan, "unknown", replay=False, submit_attempted=True,
                              reason="submit_ack_unavailable")
            return _reconcile(db, driver, pid, plan, guards, size, digest, attempted=True)


def retire(plan, state):
    """Release a pending scope while preserving the uncertain operation ID."""
    validate(plan)
    if plan["feature"] in READ_FEATURES:
        raise ValueError("Only a pending mutation can be retired.")
    state = Path(state).resolve(strict=True)
    key = plan["operation_id"]
    with _lock(state), closing(sqlite3.connect(state, timeout=2)) as db:
        db.execute("PRAGMA synchronous=FULL")
        _init_journal(db)
        row = db.execute("SELECT fingerprint, phase FROM action WHERE id=?", (key,)).fetchone()
        if not row or row[0] != _fingerprint(plan) or row[1] not in {"armed", "retired"}:
            raise ValueError("This plan does not match a pending submission in the journal.")
        with db:
            db.execute("UPDATE action SET phase='retired' WHERE id=?", (key,))
    return _reply(plan, "retired", evidence="outcome_unknown")


def _reconcile(db, driver, pid, plan, guards, size, digest, *, attempted):
    deadline = time.monotonic() + (2 if attempted else 0)
    while True:
        try:
            observed = driver.request(pid, "read", plan["receipt"], guards=guards)
        except DesktopError:
            return _reply(plan, "unknown", replay=not attempted, submit_attempted=attempted,
                          reason="receipt_unavailable")
        if _verified(plan["feature"], plan["expected"], size, digest, observed):
            with db:
                db.execute("UPDATE action SET verified=1, phase='receipt_observed' WHERE id=?",
                           (plan["operation_id"],))
            return _reply(plan, "verified", replay=not attempted, submit_attempted=attempted,
                          evidence="receipt_observed")
        if time.monotonic() >= deadline:
            return _reply(plan, "unknown", replay=not attempted, submit_attempted=attempted,
                          reason="receipt_not_observed")
        time.sleep(0.12)
