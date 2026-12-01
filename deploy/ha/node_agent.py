#!/usr/bin/env python3
"""HK / US Node Heartbeat Agent communicating with AU Arbiter via SSH forced-command RPC."""
import argparse
try:
    import fcntl
except ImportError:
    fcntl = None
import json
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ha_common  # noqa: E402


def _svc_active(name):
    try:
        r = subprocess.run(["systemctl", "is-active", name], capture_output=True, text=True, timeout=5)
        return r.stdout.strip() == "active"
    except Exception:
        return False


def _docker_running(name):
    try:
        r = subprocess.run(
            ["docker", "inspect", "-f", "{{.State.Running}}", name],
            capture_output=True,
            text=True,
            timeout=5,
        )
        return r.returncode == 0 and r.stdout.strip().lower() == "true"
    except Exception:
        return False


def _epoch_path():
    return os.getenv("HA_EPOCH_FILE", "/opt/qingyi-ha/fencing_epoch.json")


def load_fencing_epoch():
    data = ha_common.read_json(_epoch_path(), default={})
    try:
        return max(0, int((data or {}).get("epoch") or 0))
    except (TypeError, ValueError):
        return 0


def advance_fencing_epoch(epoch):
    try:
        val = int(epoch or 0)
    except (TypeError, ValueError):
        return load_fencing_epoch()
    cur = load_fencing_epoch()
    if val > cur:
        if not ha_common.write_json_atomic(_epoch_path(), {"epoch": val, "updated_at": time.time()}):
            raise RuntimeError("Cannot persist fencing epoch; directive was not applied.")
        return val
    return cur


def call_arbiter_rpc(endpoint, payload=None, *, sender=None):
    """Send an HMAC-signed RPC over SSH forced-command to the AU arbiter."""
    au_host = ha_common.get_cfg("AU_HOST", "")
    au_user = ha_common.get_cfg("AU_SSH_USER", "ubuntu")
    au_key = ha_common.get_cfg("SIGNAL_SSH_KEY", "/opt/qingyi-ha/keys/ha_signal_ed25519")
    secret = ha_common.get_cfg("HA_SHARED_SECRET", "")
    strict = ha_common.parse_bool(ha_common.get_cfg("HA_SSH_STRICT", "0"))
    if not (au_host and secret):
        return {"ok": False, "error": "missing_au_config"}

    req_obj = {"endpoint": endpoint}
    if endpoint != "status":
        req_obj["envelope"] = ha_common.sign_payload(secret, payload or {}, sender=sender)

    cmd = [
        "ssh",
        "-i",
        au_key,
        "-o",
        "BatchMode=yes",
        "-o",
        "StrictHostKeyChecking=" + ("yes" if strict else "accept-new"),
        "-o",
        "ConnectTimeout=10",
        "%s@%s" % (au_user, au_host),
    ]
    res = subprocess.run(
        cmd,
        input=json.dumps(req_obj, ensure_ascii=False),
        capture_output=True,
        text=True,
        timeout=20,
    )
    if res.returncode != 0:
        return {"ok": False, "error": "ssh_%d: %s" % (res.returncode, (res.stderr or "")[:100])}
    try:
        return json.loads((res.stdout or "{}").strip())
    except Exception as exc:
        return {"ok": False, "error": "bad_json_%s" % type(exc).__name__}


def preview_only():
    return ha_common.parse_bool(ha_common.get_cfg("HA_PREVIEW_ONLY", "0"))


def run_hk():
    qqbot_up = _svc_active("qqbot")
    napcat_up = _docker_running("napcat")
    web_res = ha_common.probe_https("http://127.0.0.1:5000/admin/login", timeout=4)
    sync_meta = ha_common.read_json("/opt/qingyi-ha/last_sync.json", default={})

    payload = {
        "role": "hk",
        "qqbot_active": qqbot_up,
        "napcat_up": napcat_up,
        "web_ok": bool(web_res.get("ok")),
        "last_sync_ts": float(sync_meta.get("synced_at") or 0.0),
    }
    resp = call_arbiter_rpc("heartbeat", payload, sender="hk")
    ha_common.write_json_atomic("/opt/qingyi-ha/agent_hk_last.json", {"ts": time.time(), "resp": resp})

    d = resp.get("directive") or {}
    if resp.get("ok") and not preview_only() and not d.get("simulated"):
        d_epoch = int(d.get("epoch") or 0)
        seen_epoch = load_fencing_epoch()
        if d_epoch < seen_epoch:
            print("[HA代理-HK] 忽略过期指令 epoch=%d < local=%d" % (d_epoch, seen_epoch), flush=True)
            return resp
        advance_fencing_epoch(d_epoch)
        if d.get("action") == "fence_hk":
            # Non-simulated fence order from AU when US owns production -> prevent split-brain
            if qqbot_up:
                subprocess.run(["systemctl", "stop", "qqbot"], capture_output=True, timeout=30)
            if napcat_up:
                subprocess.run(["docker", "stop", "napcat"], capture_output=True, timeout=30)
            print("[HA代理-HK] 收到 fence_hk 指令，已停止本地 qqbot/napcat 防止双活", flush=True)
    return resp


def run_us():
    import promote_us

    hk_url = ha_common.get_cfg("HK_PROBE_URL", "")
    hk_probe = ha_common.probe_https(hk_url, timeout=8) if hk_url else {"ok": False}
    preview = preview_only()
    ready = {} if preview else promote_us.check_standby_readiness()
    qqbot_up = _svc_active("qqbot")
    napcat_up = _docker_running("napcat")

    payload = {
        "role": "us",
        "standby_ready": bool(ready.get("ready")),
        "hk_probe_ok": bool(hk_probe.get("ok")),
        "qqbot_active": qqbot_up,
        "sync_age_sec": int(ready.get("sync_age_sec", -1)),
        "sync_db_count": int(ready.get("db_count", 0)),
    }
    resp = call_arbiter_rpc("heartbeat", payload, sender="us")
    ha_common.write_json_atomic("/opt/qingyi-ha/agent_us_last.json", {"ts": time.time(), "resp": resp})

    d = resp.get("directive") or {}
    if resp.get("ok") and not preview and not d.get("simulated"):
        d_epoch = int(d.get("epoch") or 0)
        seen_epoch = load_fencing_epoch()
        if d_epoch < seen_epoch:
            print("[HA代理-US] 忽略过期指令 epoch=%d < local=%d" % (d_epoch, seen_epoch), flush=True)
            return resp
        advance_fencing_epoch(d_epoch)
        action = d.get("action")
        if action == "promote" and not qqbot_up:
            lock_path = "/var/lock/qingyi-promote.lock"
            os.makedirs(os.path.dirname(lock_path), exist_ok=True)
            with open(lock_path, "w") as lf:
                fcntl.flock(lf.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                promote_us.promote_live(reason=str(d.get("reason") or "AU 仲裁触发自动切换"))
                print("[HA代理-US] 已自动拉起备用清漪与 NapCat 并启动扫码提醒", flush=True)
        elif action == "standby" and (qqbot_up or napcat_up):
            if qqbot_up:
                subprocess.run(["systemctl", "stop", "qqbot"], capture_output=True, timeout=30)
            if napcat_up:
                subprocess.run(["docker", "stop", "napcat"], capture_output=True, timeout=30)
            print("[HA代理-US] 主权已回切港机，已停止美机 qqbot/napcat 防止双活", flush=True)
    return resp


def main():
    parser = argparse.ArgumentParser(description="Qingyi HA Node Agent")
    parser.add_argument("--role", required=True, choices=("hk", "us"))
    args = parser.parse_args()
    res = run_hk() if args.role == "hk" else run_us()
    print(json.dumps({"role": args.role, "ok": res.get("ok"), "action": (res.get("directive") or {}).get("action")}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
