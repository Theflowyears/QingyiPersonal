#!/usr/bin/env python3
"""US Warm Standby Promotion & Non-Disruptive Dry-Run Validator."""
import argparse
import json
import os
import shutil
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ha_common  # noqa: E402
import qr_email_alert  # noqa: E402

NAPCAT_IMAGE = "mlikiowa/napcat-docker:v4.15.19"
CORE_IMPORTS = ("flask", "httpx", "websockets", "jieba", "paramiko", "dashscope", "pydantic", "yaml")


def check_standby_readiness(*, standby_dir="/opt/qqbot-standby", venv_python="/opt/qqbot/venv/bin/python"):
    """Validate US standby integrity read-only (safe for dry-run and heartbeat checks)."""
    vpath = os.path.join(standby_dir, "sync_verified.json")
    verified = ha_common.read_json(vpath, default={})
    db_checks = {}
    bad_dbs = []
    data_dir = os.path.join(standby_dir, "data")
    if os.path.isdir(data_dir):
        for dp, _, fns in os.walk(data_dir):
            for fn in sorted(fns):
                if fn.endswith(".db"):
                    p = os.path.join(dp, fn)
                    ok, msg = ha_common.check_sqlite_db(p)
                    rel = os.path.relpath(p, standby_dir).replace(os.sep, "/")
                    db_checks[rel] = msg
                    if not ok:
                        bad_dbs.append(rel)

    venv_ok = False
    if os.path.isfile(venv_python):
        r = subprocess.run(
            [venv_python, "-c", "import " + ", ".join(CORE_IMPORTS)],
            capture_output=True,
            text=True,
            timeout=20,
        )
        venv_ok = r.returncode == 0

    docker_res = subprocess.run(
        ["docker", "image", "inspect", NAPCAT_IMAGE],
        capture_output=True,
        text=True,
        timeout=15,
    )
    docker_ok = docker_res.returncode == 0

    created_at = float(verified.get("created_at") or verified.get("verified_at") or 0.0)
    age_sec = int(max(0.0, time.time() - created_at)) if created_at > 0 else -1
    ready = bool(verified.get("ok")) and len(db_checks) > 0 and not bad_dbs and venv_ok and docker_ok
    return {
        "ready": ready,
        "verified_flag": bool(verified.get("ok")),
        "sync_age_sec": age_sec,
        "db_count": len(db_checks),
        "bad_dbs": bad_dbs,
        "venv_ok": venv_ok,
        "docker_image_ok": docker_ok,
        "override_exists": os.path.isfile(os.path.join(standby_dir, "config.us.override.env")),
    }


def dry_run_report(*, standby_dir="/opt/qqbot-standby", send_test_email=False):
    """Verify full promotion readiness without starting qqbot or napcat."""
    checks = check_standby_readiness(standby_dir=standby_dir)
    base_cfg = ha_common.load_env_file(os.path.join(standby_dir, "config.env"))
    over_cfg = ha_common.load_env_file(os.path.join(standby_dir, "config.us.override.env"))
    merged_keys = sorted(set(base_cfg.keys()) | set(over_cfg.keys()))

    email_res = {"ok": True, "skipped": True}
    if send_test_email:
        email_res = qr_email_alert.send_qr_alert_email(
            reason="非破坏性三节点故障切换演练（HK 主节点保持在线）",
            rpo_text="备用库 %d 个 SQLite 全部 PRAGMA quick_check=ok（同步距今 %ds）"
            % (checks["db_count"], checks["sync_age_sec"]),
            test_mode=True,
        )

    return {
        "ok": bool(checks["ready"] and email_res.get("ok")),
        "dry_run": True,
        "started_services": False,
        "checks": checks,
        "override_keys": sorted(over_cfg.keys()),
        "merged_key_count": len(merged_keys),
        "email": email_res,
    }


def promote_live(*, standby_dir="/opt/qqbot-standby", live_dir="/opt/qqbot", napcat_dir="/opt/napcat", reason=""):
    """Promote US standby to active primary (ONLY called after AU quorum directive)."""
    hk_url = ha_common.get_cfg("HK_PROBE_URL", "")
    if hk_url:
        probe = ha_common.probe_https(hk_url, timeout=6)
        if probe.get("ok"):
            raise RuntimeError("split_brain_guard: HK HTTPS responded %s; aborting US promotion" % probe.get("status"))

    checks = check_standby_readiness(standby_dir=standby_dir)
    if not checks["ready"]:
        raise RuntimeError("standby_not_ready: " + json.dumps(checks, ensure_ascii=False))
    containers = subprocess.run(["docker", "ps", "-a", "--format", "{{.Names}}"],
                                capture_output=True, text=True, check=True, timeout=15)
    existing_napcat = "napcat" in containers.stdout.splitlines()

    cmd = [
        "rsync", "-a", "--delete",
        "--exclude=venv",
        "--exclude=logs",
        "--exclude=sync_manifest.json",
        "--exclude=sync_verified.json",
        "--exclude=config.us.override.env",
        "--exclude=napcat",
        "--exclude=config.env",
        "--exclude=data/deployment.json",
        standby_dir.rstrip("/") + "/",
        live_dir.rstrip("/") + "/",
    ]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    if r.returncode != 0:
        raise RuntimeError("standby copy failed: " + (r.stderr or r.stdout)[-300:])

    merged_cfg = ha_common.merge_env_files(
        os.path.join(standby_dir, "config.env"),
        os.path.join(standby_dir, "config.us.override.env"),
        os.path.join(live_dir, "config.env"),
    )

    for sub in ("config", "plugins"):
        s = os.path.join(standby_dir, "napcat", sub)
        d = os.path.join(napcat_dir, sub)
        if os.path.isdir(s):
            os.makedirs(d, exist_ok=True)
            shutil.copytree(s, d, dirs_exist_ok=True)

    for exp_svc in ("qingyi-native-qq-desktop.service", "qingyi-native-qq-lab.service"):
        subprocess.run(["systemctl", "stop", exp_svc], capture_output=True, timeout=20)

    subprocess.run(["systemctl", "start", "qqbot"], check=True, timeout=60)

    # First boot uses loopback ports. An existing configured container retains its identity.
    docker_cmd = [
        "docker", "run", "-d", "--name", "napcat",
        "--restart", "unless-stopped",
        "-p", "127.0.0.1:3001:3001",
        "-p", "127.0.0.1:6099:6099",
    ]
    bot_uid = str(merged_cfg.get("BOT_QQ_UID") or "").strip()
    if bot_uid:
        docker_cmd.extend(["-e", "ACCOUNT=" + bot_uid])
    docker_cmd.extend([
        "-v", os.path.join(napcat_dir, "qq") + ":/app/.config/QQ",
        "-v", os.path.join(napcat_dir, "config") + ":/app/napcat/config",
        "-v", os.path.join(napcat_dir, "plugins") + ":/app/napcat/plugins",
        NAPCAT_IMAGE,
    ])
    subprocess.run(["docker", "start", "napcat"] if existing_napcat else docker_cmd, check=True, timeout=60)

    rpo_text = "SQLite %d/ok，备份同步距今 %ds" % (checks["db_count"], checks["sync_age_sec"])
    log_f = open("/opt/qingyi-ha/qr_alert.log", "a", encoding="utf-8")
    subprocess.Popen(
        [sys.executable, "/opt/qingyi-ha/qr_email_alert.py", "--reason", reason or "AU 仲裁触发自动切换", "--rpo", rpo_text],
        stdout=log_f,
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )
    return {"ok": True, "promoted": True, "rpo": rpo_text}


def main():
    parser = argparse.ArgumentParser(description="Qingyi US Standby Promotion Tool")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--send-test-email", action="store_true")
    parser.add_argument("--reason", default="")
    parser.add_argument("--standby-dir", default="/opt/qqbot-standby")
    args = parser.parse_args()

    if args.dry_run:
        res = dry_run_report(standby_dir=args.standby_dir, send_test_email=args.send_test_email)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res.get("ok") else 1

    res = promote_live(standby_dir=args.standby_dir, reason=args.reason)
    print(json.dumps(res, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
