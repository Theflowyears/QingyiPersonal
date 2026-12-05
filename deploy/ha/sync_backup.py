#!/usr/bin/env python3
"""Primary -> Standby consistent snapshot & backup sync (HK -> US)."""
import argparse
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ha_common  # noqa: E402

CODE_DIRS = ("bot", "website", "tests", "deploy", "desktop/qq_native", "tingxian-assets")
CODE_FILES = ("launcher.py", "requirements.txt", "verify_qq_native.py")
SKIP_NAMES = {"launcher.lock", ".launcher.guard", "startup.json", ".startup-stop", "deployment.json",
              "bot_out.log", "bot_err.log"}


def _sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def _sqlite_backup(src_db, dst_db):
    os.makedirs(os.path.dirname(dst_db), exist_ok=True)
    src = sqlite3.connect(src_db, timeout=30.0)
    dst = sqlite3.connect(dst_db)
    try:
        with dst:
            src.backup(dst)
        dst.execute("PRAGMA journal_mode=DELETE")
        dst.commit()
    finally:
        dst.close()
        src.close()


def stage_snapshot(src_root, stage_dir, *, napcat_root="/opt/napcat"):
    """Build a WAL-free, session-safe backup snapshot into `stage_dir`.

    - Copies the runtime, tests, deployment scripts, and native QQ package.
    - Snapshots every `.db` inside `<src_root>/data` using `sqlite3.backup()` (skipping raw `-wal`/`-shm`).
    - Copies non-db files in `<src_root>/data` and `config.env`.
    - Copies `<napcat_root>/config` and `<napcat_root>/plugins`, STRICTLY excluding `<napcat_root>/qq`.
    """
    os.makedirs(stage_dir, exist_ok=True)
    db_hashes = {}

    for folder in CODE_DIRS:
        s = os.path.join(src_root, folder)
        d = os.path.join(stage_dir, folder)
        if os.path.isdir(s):
            shutil.copytree(
                s,
                d,
                ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo", ".git"),
                dirs_exist_ok=True,
            )

    for fname in CODE_FILES:
        s = os.path.join(src_root, fname)
        if os.path.isfile(s):
            shutil.copy2(s, os.path.join(stage_dir, fname))

    cfg_src = os.path.join(src_root, "config.env")
    cfg_sha = ""
    if os.path.isfile(cfg_src):
        cfg_dst = os.path.join(stage_dir, "config.env")
        shutil.copy2(cfg_src, cfg_dst)
        try:
            os.chmod(cfg_dst, 0o600)
        except Exception:
            pass
        cfg_sha = _sha256_file(cfg_dst)

    data_src = os.path.join(src_root, "data")
    data_dst = os.path.join(stage_dir, "data")
    if os.path.isdir(data_src):
        for dirpath, dirnames, filenames in os.walk(data_src):
            dirnames[:] = [dn for dn in dirnames if dn != "__pycache__"]
            rel_dir = os.path.relpath(dirpath, data_src)
            out_dir = data_dst if rel_dir == "." else os.path.join(data_dst, rel_dir)
            os.makedirs(out_dir, exist_ok=True)
            for fn in sorted(filenames):
                if fn in SKIP_NAMES or fn.endswith((".db-wal", ".db-shm", ".tmp")):
                    continue
                sp = os.path.join(dirpath, fn)
                dp = os.path.join(out_dir, fn)
                if fn.endswith(".db"):
                    _sqlite_backup(sp, dp)
                    rel_db = os.path.relpath(dp, stage_dir).replace(os.sep, "/")
                    db_hashes[rel_db] = _sha256_file(dp)
                else:
                    shutil.copy2(sp, dp)

    # Copy NapCat config + plugins only; NEVER copy /opt/napcat/qq live QQ session tokens
    if napcat_root and os.path.isdir(napcat_root):
        nc_stage = os.path.join(stage_dir, "napcat")
        for sub in ("config", "plugins"):
            s = os.path.join(napcat_root, sub)
            d = os.path.join(nc_stage, sub)
            if os.path.isdir(s):
                shutil.copytree(s, d, dirs_exist_ok=True)

    manifest = {
        "schema_version": 1,
        "created_at": time.time(),
        "created_iso": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "db_count": len(db_hashes),
        "db_hashes": db_hashes,
        "config_sha256": cfg_sha,
    }
    ha_common.write_json_atomic(os.path.join(stage_dir, "sync_manifest.json"), manifest, mode=0o600)
    return manifest


def push_to_standby(
    *,
    src_root="/opt/qqbot",
    napcat_root="/opt/napcat",
    us_host="",
    us_user="root",
    ssh_key="",
    standby_dir="/opt/qqbot-standby",
):
    us_host = us_host or ha_common.get_cfg("US_HOST", "")
    us_user = us_user or ha_common.get_cfg("US_SSH_USER", "root")
    ssh_key = ssh_key or ha_common.get_cfg("BACKUP_SSH_KEY", "/opt/qingyi-ha/keys/ha_backup_ed25519")
    if not us_host:
        raise RuntimeError("US_HOST is not configured")

    stage_dir = tempfile.mkdtemp(prefix="qqbot-sync-stage-")
    try:
        manifest = stage_snapshot(src_root, stage_dir, napcat_root=napcat_root)
        ssh_opts = (
            "ssh -i %s -o BatchMode=yes -o StrictHostKeyChecking=accept-new -o ConnectTimeout=15"
            % ssh_key
        )
        remote_target = "%s@%s:%s/" % (us_user, us_host, standby_dir.rstrip("/"))
        cmd = [
            "rsync",
            "-az",
            "--delete",
            "--exclude=config.us.override.env",
            "--exclude=sync_verified.json",
            "-e",
            ssh_opts,
            stage_dir.rstrip("/") + "/",
            remote_target,
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
        if res.returncode != 0:
            raise RuntimeError("rsync failed (%d): %s" % (res.returncode, (res.stderr or res.stdout)[-300:]))

        verify_py = """
import json, os, sqlite3, time
root = %r
mpath = os.path.join(root, "sync_manifest.json")
manifest = json.load(open(mpath, encoding="utf-8"))
checked = {}
bad = {}
for rel in sorted((manifest.get("db_hashes") or {}).keys()):
    p = os.path.join(root, rel)
    try:
        c = sqlite3.connect("file:" + p + "?mode=ro", uri=True, timeout=10.0)
        val = str((c.execute("PRAGMA quick_check").fetchone() or [""])[0])
        c.close()
        if val.lower() == "ok":
            checked[rel] = "ok"
        else:
            bad[rel] = val
    except Exception as exc:
        bad[rel] = type(exc).__name__
out = {
    "verified_at": time.time(),
    "created_at": manifest.get("created_at"),
    "db_total": len(checked) + len(bad),
    "db_ok": len(checked),
    "db_bad": bad,
    "ok": (len(bad) == 0 and len(checked) > 0),
}
tmp = os.path.join(root, "sync_verified.json.tmp")
with open(tmp, "w", encoding="utf-8") as f:
    json.dump(out, f, ensure_ascii=False, indent=2)
os.replace(tmp, os.path.join(root, "sync_verified.json"))
print(json.dumps(out, ensure_ascii=False))
if not out["ok"]:
    raise SystemExit(2)
""" % (standby_dir,)

        verify_cmd = [
            "ssh",
            "-i",
            ssh_key,
            "-o",
            "BatchMode=yes",
            "-o",
            "StrictHostKeyChecking=accept-new",
            "-o",
            "ConnectTimeout=15",
            "%s@%s" % (us_user, us_host),
            "python3",
            "-",
        ]
        v_res = subprocess.run(verify_cmd, input=verify_py, capture_output=True, text=True, timeout=60)
        if v_res.returncode != 0:
            raise RuntimeError("remote DB verify failed: %s" % (v_res.stderr or v_res.stdout)[-300:])
        verified = json.loads((v_res.stdout or "{}").strip().splitlines()[-1])
        ha_common.write_json_atomic(
            "/opt/qingyi-ha/last_sync.json",
            {"synced_at": time.time(), "manifest": manifest, "verified": verified},
        )
        return {"ok": True, "manifest": manifest, "verified": verified}
    finally:
        shutil.rmtree(stage_dir, ignore_errors=True)


def main():
    parser = argparse.ArgumentParser(description="Qingyi HK -> US consistent backup sync")
    parser.add_argument("--src", default="/opt/qqbot")
    parser.add_argument("--napcat", default="/opt/napcat")
    parser.add_argument("--standby", default="/opt/qqbot-standby")
    args = parser.parse_args()
    out = push_to_standby(src_root=args.src, napcat_root=args.napcat, standby_dir=args.standby)
    print("[备援同步] 成功: dbs=%s/%s" % (out["verified"]["db_ok"], out["verified"]["db_total"]), flush=True)


if __name__ == "__main__":
    main()
