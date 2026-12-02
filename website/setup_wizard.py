# -*- coding: utf-8 -*-
"""首次运行「快速配置向导」——公开白板版的入门面板。

把已有的三块能力串成一条引导流：填模型 API → 扫码登录 QQ → 看后台状态。
重活全部复用现有端点（napcat/qr、napcat/status、health），本模块只补：
  · 向导页 /setup 与少量 setup 专用 API
  · 安全地把 API key 写进 config.env（文本/视觉等通道是进程启动时读 env，
    所以保存后需重启 bot 才生效——向导明确提示并提供受控重启）

安全与门控（与 AGENTS.md 一致）：
  · 所有端点都要求管理员会话（ceylan_admin），不引入新的认证体系。
  · 「完成」落一个 data/.setup_complete 标记；一旦完成，向导页重定向回面板、
    写配置/测试/重启等端点一律 409——已配置的生产部署里本模块完全惰性。
  · 首次模型向导允许写白名单内的 LLM_* 通道键。
  · 已安装实例可通过独立的 QQ 连接页查找、核验和保存通道。
  · 受控重启只重启 qqbot 服务，绝不触碰 NapCat 容器（QQ 登录态红线）。
"""
import json
import hmac
import os
import subprocess
import time
from pathlib import Path
from urllib.request import ProxyHandler, build_opener

from flask import jsonify, request, session, redirect, Response
from bot.safe_store import file_transaction
from deploy import setup_connections as connections
from deploy.startup import NoRedirect, atomic_text, endpoint, read_env


# 向导暴露的模型通道（都是 bot 启动时从 env 读的 LLM_* 前缀）。
CHANNELS = {
    "text":    ("LLM_TEXT_",    "文本对话 · 必需"),
    "vision":  ("LLM_VISION_",  "视觉识别 · 可留空沿用文本"),
    "summary": ("LLM_SUMMARY_", "记忆摘要 · 可留空"),
    "deep":    ("LLM_DEEP_",    "深度长文 · 可留空"),
}
_FIELDS = ("base_url", "model", "api_key")
_QQ_FORM = Path(connections.__file__).with_name("connection_form.html")


def _data_dir():
    return (Path(__file__).resolve().parent.parent / os.getenv("DATA_DIR", "./data")).resolve()


def _marker():
    return _data_dir() / ".setup_complete"


def _setup_complete():
    return _marker().is_file()


def _config_path():
    return Path(__file__).resolve().parent.parent / "config.env"


def _update_env(updates):
    """就地更新 config.env 的指定键，保留注释与其它键；原子写回。绝不打印值。"""
    path = _config_path()
    with file_transaction(path):
        lines = path.read_text(encoding="utf-8-sig").splitlines() if path.exists() else []
        remaining = dict(updates)
        out = []
        for line in lines:
            stripped = line.strip()
            key, sep, _ = stripped.partition("=")
            key = key.strip()
            if sep and key in updates and not stripped.startswith("#"):
                if key in remaining:
                    out.append(f"{key}={remaining.pop(key)}")
            else:
                out.append(line)
        out.extend(f"{key}={value}" for key, value in remaining.items())
        atomic_text(path, "\n".join(out) + "\n")


def _read_env():
    path = _config_path()
    return read_env(path) if path.exists() else {}


def _channels_state():
    env = _read_env()
    out = {}
    for role, (prefix, label) in CHANNELS.items():
        out[role] = {
            "label": label,
            "base_url": env.get(prefix + "BASE_URL", ""),
            "model": env.get(prefix + "MODEL", ""),
            "has_key": bool(env.get(prefix + "API_KEY", "")),
        }
    return out


def _require_admin():
    if not session.get("ceylan_admin"):
        return jsonify({"error": "unauthorized", "need_login": True}), 401
    if session.get("ceylan_role") == "observer":
        return jsonify({"error": "observer_readonly"}), 403
    return None


def _require_incomplete():
    if _setup_complete():
        return jsonify({"error": "setup_already_complete",
                        "message": "初始化已完成，请在常规面板修改配置"}), 409
    return None


def install(app):
    def qq_form(html):
        return Response(html.replace("<!-- CONNECTION_FORM -->", _QQ_FORM.read_text(encoding="utf-8")),
                        mimetype="text/html", headers={"Cache-Control": "no-store"})

    def qq_secret():
        return hmac.digest(str(app.secret_key).encode(), b"setup OneBot discovery", "sha256")

    @app.get("/admin/connections")
    def qq_page():
        if not session.get("ceylan_admin"):
            return redirect("/admin/login")
        if session.get("ceylan_role") == "observer":
            return Response(status=403)
        return qq_form(CONNECTIONS_HTML)

    @app.get("/admin/api/setup/qq-candidates")
    def qq_candidates():
        error = _require_admin()
        if error:
            return error
        response = jsonify(candidates=connections.candidates(_config_path(), qq_secret()))
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.post("/admin/api/setup/<task>")
    def qq_action(task):
        if task not in {"qq-import", "test-qq", "save-qq"}:
            return jsonify(error="请求不存在"), 404
        error = _require_admin()
        if error:
            return error
        if request.content_length is None or request.content_length > 65536:
            return jsonify(error="请求内容须小于 64 KB"), 400
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return jsonify(error="配置须为 JSON 对象"), 400
        mode = data.get("qq_mode")
        if not isinstance(mode, str):
            mode = ""
        try:
            if task == "qq-import":
                return jsonify(connections.import_options(data))
            url, token, backend = connections.select_connection(data, _config_path(), qq_secret())
        except ValueError as exc:
            return jsonify(error=str(exc)), 400
        try:
            native = data.get("native_config") if mode == "native" else None
            if task == "test-qq":
                return jsonify(connections.probe_onebot(url, token))
            if mode not in {"web", "auto", "import", "advanced", "native"}:
                raise ValueError("请选择网页私聊或 QQ 接入方式。")
            if mode == "native":
                from desktop.qq_native.transport import parse_config

                if not isinstance(native, dict):
                    raise ValueError("请选择有效的 Moonbridge QQ 配置文件。")
                parse_config(native)
                path = _data_dir() / "qq_native" / "config.json"
                with file_transaction(path):
                    if path.is_file():
                        if json.loads(path.read_text(encoding="utf-8")) != native:
                            raise ValueError("这个实例已有另一份 Moonbridge 配置，请在实例目录核对后更换。")
                    else:
                        atomic_text(path, json.dumps(native, ensure_ascii=False) + "\n")
            elif mode != "web":
                result = connections.probe_onebot(url, token)
                if result["state"] not in {"online", "login"}:
                    return jsonify(error=result["message"]), 400
            enable = mode != "web"
            updates = {"ONEBOT_ENABLED": str(int(enable)), "QQ_DRY_RUN": str(int(not enable))}
            if url and mode != "web":
                updates.update(ONEBOT_WS=url, ONEBOT_ACCESS_TOKEN=token, ONEBOT_TOKEN="",
                               ONEBOT_BACKEND_MODE=backend)
            if mode == "native":
                updates.update(ONEBOT_BACKEND_MODE="native", QQ_NATIVE_CONFIG="")
            _update_env(updates)
            return jsonify(ok=True, restart_needed=True,
                           message="已保存。重启 QingyiPersonal 后会使用新设置。")
        except (TypeError, ValueError, OSError):
            return jsonify(error="无法保存或核验，请检查所选配置和网关状态。"), 400

    @app.get("/setup")
    def setup_page():
        if not session.get("ceylan_admin"):
            return redirect("/admin/login")
        if session.get("ceylan_role") == "observer":
            return Response(status=403)
        if _setup_complete():
            return redirect("/admin/dashboard")
        return qq_form(WIZARD_HTML)

    @app.get("/admin/api/setup/state")
    def setup_state():
        err = _require_admin()
        if err:
            return err
        env = _read_env()
        enabled = env.get("ONEBOT_ENABLED", os.getenv("ONEBOT_ENABLED", "1")).lower() not in {"0", "false", "off"}
        mode = env.get("ONEBOT_BACKEND_MODE", os.getenv("ONEBOT_BACKEND_MODE", "auto"))
        return jsonify({"ok": True, "complete": _setup_complete(), "qq_enabled": enabled, "transport_mode": mode,
                        "channels": _channels_state(),
                        "config_exists": _config_path().exists()})

    @app.post("/admin/api/setup/save-keys")
    def setup_save_keys():
        err = _require_admin() or _require_incomplete()
        if err:
            return err
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return jsonify({"error": "配置必须是 JSON 对象"}), 400
        channels = data.get("channels") or {}
        if not isinstance(channels, dict):
            return jsonify({"error": "channels 格式错误"}), 400
        updates = {}
        for role, vals in channels.items():
            if role not in CHANNELS:
                return jsonify({"error": "未知通道：%s" % role}), 400
            if not isinstance(vals, dict):
                return jsonify({"error": "通道 %s 格式错误" % role}), 400
            prefix = CHANNELS[role][0]
            for field in _FIELDS:
                if field not in vals:
                    continue
                v = vals[field]
                if not isinstance(v, str) or len(v) > 512 or any(ord(char) < 32 for char in v):
                    return jsonify({"error": "%s.%s 的长度或格式无效" % (role, field)}), 400
                v = v.strip()
                if field == "base_url" and v and not endpoint(v, "http", "https"):
                    return jsonify({"error": "%s 的 base_url 需使用 HTTPS 或本机 HTTP" % role}), 400
                if field == "api_key":
                    try:
                        connections.auth_value(v)
                    except ValueError as exc:
                        return jsonify(error=str(exc)), 400
                env_key = prefix + {"base_url": "BASE_URL", "model": "MODEL",
                                    "api_key": "API_KEY"}[field]
                updates[env_key] = v
        if not updates:
            return jsonify({"error": "没有要保存的字段"}), 400
        try:
            _update_env(updates)
        except OSError as e:
            return jsonify({"error": "写入 config.env 失败：%s" % type(e).__name__}), 500
        return jsonify({"ok": True, "saved": len(updates), "restart_needed": True,
                        "message": "已保存到 config.env；文本/视觉通道需重启 bot 生效"})

    @app.post("/admin/api/setup/test-model")
    def setup_test_model():
        err = _require_admin() or _require_incomplete()
        if err:
            return err
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return jsonify({"error": "配置必须是 JSON 对象"}), 400
        base_url = str(data.get("base_url") or "").strip().rstrip("/")
        model = str(data.get("model") or "").strip()
        api_key = str(data.get("api_key") or "").strip()
        if not endpoint(base_url, "http", "https"):
            return jsonify({"ok": False, "error": "请填写 HTTPS 或本机 HTTP 模型接口地址"}), 400
        if not model or len(model) > 160 or not isinstance(data.get("role", "text"), str):
            return jsonify({"ok": False, "error": "请检查模型 ID 和密钥格式"}), 400
        role = data.get("role", "text")
        if role not in CHANNELS:
            return jsonify(ok=False, error="未知模型用途"), 400
        if not api_key:
            env = _read_env()
            prefix = CHANNELS[role][0]
            stored = env.get(prefix + "BASE_URL")
            if stored and connections.chat_endpoint(stored) == connections.chat_endpoint(base_url):
                api_key = env.get(prefix + "API_KEY", "")
        if not api_key:
            return jsonify(ok=False, error="请填写此供应商的 API 密钥"), 400
        payload = {"model": model, "messages": [{"role": "user", "content": "ping"}], "max_tokens": 32}
        t0 = time.time()
        try:
            parsed = connections.model_request(connections.chat_endpoint(base_url), api_key, payload,
                                               build_opener(ProxyHandler({}), NoRedirect()))
            choices = parsed.get("choices")
            reply = choices[0] if isinstance(choices, list) and choices and isinstance(choices[0], dict) else {}
            message = reply.get("message")
            if not isinstance(message, dict):
                return jsonify(ok=False, error="模型服务没有返回可用回复，请检查模型 ID。")
            preview = str(message.get("content", "")).replace(api_key, "••••")[:40]
            return jsonify(ok=True, latency_ms=int((time.time() - t0) * 1000), reply_preview=preview)
        except ValueError as exc:
            return jsonify(ok=False, error=str(exc))

    @app.post("/admin/api/setup/restart")
    def setup_restart():
        err = _require_admin() or _require_incomplete()
        if err:
            return err
        # 只重启 qqbot 服务；绝不触碰 NapCat 容器。
        invocation = os.getenv("INVOCATION_ID")
        if os.name != "nt" and invocation:
            try:
                result = subprocess.run(["systemctl", "show", "qqbot.service", "-p", "InvocationID", "--value"],
                                        capture_output=True, text=True, timeout=5, check=True)
                if result.stdout.strip() == invocation:
                    queued = subprocess.run(["systemctl", "--no-block", "restart", "qqbot.service"],
                                            capture_output=True, text=True, timeout=5)
                    if queued.returncode == 0:
                        return jsonify({"ok": True, "method": "systemd",
                                        "message": "systemd 已接收重启请求，稍后重新登录检查。"})
            except (OSError, subprocess.SubprocessError):
                pass
        return jsonify({"ok": False, "manual": True,
                        "message": "本机安装向导中先停止后台，再点击启动。systemd 部署由管理员执行 systemctl restart qqbot.service。"})

    @app.post("/admin/api/setup/complete")
    def setup_complete():
        err = _require_admin() or _require_incomplete()
        if err:
            return err
        try:
            _data_dir().mkdir(parents=True, exist_ok=True)
            _marker().write_text(time.strftime("%Y-%m-%d %H:%M:%S"), encoding="utf-8")
        except OSError as e:
            return jsonify({"error": "无法写完成标记：%s" % type(e).__name__}), 500
        return jsonify({"ok": True, "message": "初始化完成"})


WIZARD_HTML = r"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>快速配置向导 · QingyiPersonal</title>
<style>
:root{--bg:#0d1117;--card:#161b22;--line:#2b3440;--tx:#e6edf3;--dim:#8b98a5;--ac:#4a9eff;--ok:#3fb950;--warn:#d29922;--err:#f85149}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--tx);font:14px/1.6 system-ui,"PingFang SC","Microsoft YaHei",sans-serif}
.wrap{max-width:860px;margin:0 auto;padding:28px 20px 80px}
h1{font-size:22px;margin:0 0 4px}.sub{color:var(--dim);margin:0 0 24px}
.steps{display:flex;gap:8px;margin-bottom:24px}
.step{flex:1;text-align:center;padding:10px;border:1px solid var(--line);border-radius:10px;color:var(--dim);cursor:pointer;background:var(--card)}
.step.on{border-color:var(--ac);color:var(--tx)}
.step.done{border-color:var(--ok)}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:20px;margin-bottom:16px}
.card h2{font-size:16px;margin:0 0 12px}
label{display:block;color:var(--dim);font-size:12px;margin:10px 0 4px}
input,select{width:100%;padding:9px 10px;border:1px solid var(--line);border-radius:8px;background:#0d1117;color:var(--tx);font-size:13px}
.row{display:flex;gap:10px}.row>div{flex:1}
button{padding:9px 16px;border:none;border-radius:8px;background:var(--ac);color:#fff;cursor:pointer;font-size:13px;margin-top:14px}
button.ghost{background:transparent;border:1px solid var(--line);color:var(--tx)}
button:disabled{opacity:.5;cursor:default}
.hint{color:var(--dim);font-size:12px;margin-top:8px}
.msg{margin-top:10px;font-size:13px}.msg.ok{color:var(--ok)}.msg.err{color:var(--err)}.msg.warn{color:var(--warn)}
.chan{border:1px solid var(--line);border-radius:10px;padding:14px;margin-bottom:12px}
.chan .t{font-weight:600;margin-bottom:2px}.chan .d{color:var(--dim);font-size:12px}
#qr{max-width:240px;border-radius:10px;border:1px solid var(--line);display:none;margin-top:12px}
.badge{display:inline-block;padding:2px 10px;border-radius:20px;font-size:12px;border:1px solid var(--line)}
.badge.ok{color:var(--ok);border-color:var(--ok)}.badge.warn{color:var(--warn);border-color:var(--warn)}
pre{background:#0d1117;border:1px solid var(--line);border-radius:8px;padding:12px;overflow:auto;font-size:12px}
a{color:var(--ac)}
</style></head><body><div class="wrap">
<h1>快速配置向导</h1>
<p class="sub">配置模型、按需连接 QQ、检查后台。也可直接用网页私聊。</p>
<div class="steps">
  <div class="step on" id="st0" onclick="go(0)">① 模型 API</div>
  <div class="step" id="st1" onclick="go(1)">② QQ 登录</div>
  <div class="step" id="st2" onclick="go(2)">③ 后台状态</div>
</div>

<div id="p0">
  <div class="card"><h2>模型通道</h2>
    <p class="hint">先配文本对话即可使用网页私聊。接口地址来自供应商文档，模型 ID 来自模型列表，API 密钥由供应商签发并用于鉴权和计费。可粘贴基础地址或完整生成接口。</p>
    <button type="button" class="ghost" onclick="deepseek()">使用 DeepSeek 文本模板</button>
    <p class="hint">DeepSeek 模板自动填写地址和模型。<a href="https://platform.deepseek.com/api_keys" target="_blank" rel="noopener noreferrer">创建供应商 API 密钥</a></p>
    <div id="chans"></div>
    <button onclick="saveKeys()">保存到 config.env</button>
    <button class="ghost" onclick="restartBot()">保存并重启服务</button>
    <div class="msg" id="savemsg"></div>
  </div>
</div>

<div id="p1" style="display:none">
  <div class="card"><h2>QQ 账号登录</h2>
    <p class="hint">网页私聊可以跳过这一步。已有本机网关可自动发现，也可以从网关配置文件读取连接信息。<a href="/admin/connections">打开 QQ 连接引导</a></p>
    <div>状态：<span class="badge" id="napstate">检测中…</span></div>
    <img id="qr" alt="登录二维码">
    <div class="msg" id="napmsg"></div>
    <button class="ghost" onclick="pollNap()">立即刷新</button>
  </div>
</div>

<div id="p2" style="display:none">
  <div class="card"><h2>后台状态</h2>
    <pre id="health">加载中…</pre>
    <button class="ghost" onclick="loadHealth()">刷新</button>
  </div>
  <div class="card"><h2>完成</h2>
    <p class="hint">保存 API 后可完成初始化。需要迁移或配置备援时，打开「部署与备援」。</p>
    <button onclick="finish()">完成初始化，进入面板</button>
    <div class="msg" id="finmsg"></div>
  </div>
</div>

<p class="hint">返回 <a href="/admin/dashboard">常规面板</a> · <a href="/admin/deployment">部署与备援</a></p>
</div>
<script>
var ROLES=[
  ["text","文本对话","用于回答网页和 QQ 的文字消息。先配这一个即可开始聊天。"],
  ["vision","视觉识别","用于看图片、读图中文字、理解未知表情包。若留空，只有文本模型也支持图片时才能处理原图。"],
  ["summary","记忆摘要","把较长聊天整理成摘要。可先沿用文本模型。"],
  ["deep","深度长文","为故事、长篇回复等任务选一个擅长长输出的模型。可先沿用文本模型。"]
];
var setupState=null;
function $(id){return document.getElementById(id)}
function esc(s){return String(s==null?"":s).replace(/[&<>"]/g,function(c){return{"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]})}
function go(n){for(var i=0;i<3;i++){$("p"+i).style.display=i===n?"":"none";$("st"+i).className="step"+(i===n?" on":"")}if(n===1)pollNap();if(n===2)loadHealth()}
function buildChans(st){var h="";ROLES.forEach(function(r){var c=(st&&st.channels&&st.channels[r[0]])||{};
 h+=r[0]==="text"?'<div class="chan">':'<details class="chan"><summary>'+r[1]+' · 按需配置</summary>';
 h+='<div class="t">'+r[1]+'</div><div class="d">'+r[2]+'</div>'
 +'<label>接口地址</label><input id="'+r[0]+'_base_url" value="'+esc(c.base_url)+'" placeholder="https://api.example.com/v1">'
 +'<div class="row"><div><label>模型 ID</label><input id="'+r[0]+'_model" value="'+esc(c.model)+'" placeholder="model-name"></div>'
 +'<div><label>API Key'+(c.has_key?'（已配置，留空不改）':'')+'</label><input id="'+r[0]+'_api_key" type="password" placeholder="'+(c.has_key?'••••••••':'sk-…')+'"></div></div>'
 +'<button class="ghost" onclick="testChan(\''+r[0]+'\')">测试文本请求</button><span class="msg" id="'+r[0]+'_test"></span>'
 +(r[0]==="text"?'</div>':'</details>')});
 $("chans").innerHTML=h}
function deepseek(){if(!$("text_base_url"))return;$("text_base_url").value="https://api.deepseek.com";$("text_model").value="deepseek-flash";$("text_api_key").value="";$("text_api_key").focus()}
function collect(role){var o={};["base_url","model","api_key"].forEach(function(f){var v=$(role+"_"+f).value.trim();if(v!=="")o[f]=v});return o}
function testChan(role){var m=$(role+"_test");m.className="msg";m.textContent="测试中…";
 var body=collect(role);body.role=role;if(!body.base_url||!body.model){m.className="msg warn";m.textContent="请先填写接口地址和模型 ID";return}
 fetch("/admin/api/setup/test-model",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)})
 .then(function(r){return r.json()}).then(function(d){if(d.ok){m.className="msg ok";m.textContent="✓ 连通 "+(d.latency_ms||"?")+"ms"+(d.reply_preview?" · "+d.reply_preview:"")}else{m.className="msg err";m.textContent="✗ "+(d.error||"失败")}})
 .catch(function(e){m.className="msg err";m.textContent="请求失败"})}
function saveKeys(){var ch={};ROLES.forEach(function(r){var o=collect(r[0]);if(Object.keys(o).length)ch[r[0]]=o});
 var m=$("savemsg");if(!Object.keys(ch).length){m.className="msg warn";m.textContent="没有可保存的字段";return Promise.resolve(false)}
 return fetch("/admin/api/setup/save-keys",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({channels:ch})})
 .then(function(r){return r.json()}).then(function(d){if(d.ok){m.className="msg ok";m.textContent="✓ "+d.message;loadState();return true}m.className="msg err";m.textContent=d.error||d.message||"保存失败";return false})
 .catch(function(){m.className="msg err";m.textContent="请求失败";return false})}
async function restartBot(){if(!await saveKeys())return;var m=$("savemsg");
 fetch("/admin/api/setup/restart",{method:"POST"}).then(function(r){return r.json()}).then(function(d){
  if(d.ok){m.className="msg ok";m.textContent="✓ "+d.message}else{m.className="msg warn";m.textContent=d.message||"请手动重启"}}).catch(function(){})}
function pollNap(){
 if(!setupState)return;
 if(!setupState.qq_enabled || setupState.transport_mode==="native" || setupState.transport_mode==="onebot"){
   $("qr").style.display="none";
   $("napstate").textContent=setupState.qq_enabled?"按已配置方式接入":"网页直连";
   $("napmsg").textContent=setupState.qq_enabled?"请在控制台查看连接状态。":"可以跳过此步骤。";
   return;
 }
 fetch("/admin/api/bot/napcat/status").then(function(r){return r.json()}).then(function(d){
 var b=$("napstate");var online=d.online;var txt=online?"在线":(d.has_qr?"待扫码":(d.container==="running"?"容器运行中·未登录":"容器未运行"));
 b.textContent=txt;b.className="badge "+(online?"ok":"warn");
 var q=$("qr");if(d.has_qr&&!online){q.src="/admin/api/bot/napcat/qr?t="+Date.now();q.style.display="block"}else{q.style.display="none"}
 $("napmsg").textContent=online?"✓ QQ 已登录":(d.container!=="running"?"NapCat 容器未运行：先运行 python setup.py --napcat 或手动启动容器":"用 QQ 扫描二维码登录");
}).catch(function(){$("napstate").textContent="无法获取"})}
function loadHealth(){fetch("/admin/api/bot/health").then(function(r){return r.json()}).then(function(d){$("health").textContent=JSON.stringify(d,null,2)}).catch(function(){$("health").textContent="无法获取健康状态"})}
function finish(){var m=$("finmsg");fetch("/admin/api/setup/complete",{method:"POST"}).then(function(r){return r.json()}).then(function(d){
 if(d.ok){m.className="msg ok";m.textContent="✓ 完成，正在进入面板…";setTimeout(function(){location.href="/admin/dashboard"},900)}else{m.className="msg err";m.textContent=d.error||d.message||"失败"}}).catch(function(){m.className="msg err";m.textContent="请求失败"})}
function loadState(){fetch("/admin/api/setup/state").then(function(r){return r.json()}).then(function(d){if(d.complete){location.href="/admin/dashboard";return}setupState=d;buildChans(d)}).catch(function(){buildChans(null)})}
setInterval(function(){if($("p1").style.display!=="none")pollNap()},3000);
loadState();
</script></body></html>
"""


CONNECTIONS_HTML = WIZARD_HTML.split("</head><body>", 1)[0] + r"""</head><body>
<main class="wrap">
  <h1>连接 QQ 与模型</h1>
  <p class="sub">已有网关可在这里查找和检查。模型供应商和各功能的用途在模型配置页。</p>
  <p><a href="/setup">首次配置文本模型</a> · <a href="/admin/dashboard#models">管理各类 API</a> · <a href="/admin/dashboard">返回控制台</a></p>
  <div class="card">
    <!-- CONNECTION_FORM -->
    <button id="save-qq" type="button">保存所选接入方式</button>
    <p class="hint">保存时会检查网关。使用快速安装包的实例可在安装向导点「重启后台」。由 systemd 管理的服务从服务器管理入口重启。</p>
    <div id="save-message" class="msg" role="status"></div>
  </div>
</main>
<script>
(() => {
  async function api(path, body) {
    const response = await fetch('/admin/api/setup' + path, {
      method:body ? 'POST' : 'GET', cache:'no-store',
      headers:body ? {'Content-Type':'application/json'} : undefined,
      body:body ? JSON.stringify(body) : undefined
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || '请求失败');
    return data;
  }
  QingyiQQ.init(api);
  const save = document.getElementById('save-qq');
  const message = document.getElementById('save-message');
  let activeQQ;
  save.disabled = true;
  api('/state').then(data => {
    activeQQ = data.qq_enabled;
    message.textContent = activeQQ ? '当前设置为接入 QQ。' : '当前设置为网页私聊。';
    save.disabled = false;
  }).catch(error => { message.textContent = error.message; });
  save.onclick = async () => {
    const selection = await QingyiQQ.selection().catch(error => {
      message.textContent = error.message;
      return null;
    });
    if (!selection) return;
    if (activeQQ && selection.qq_mode === 'web' && !confirm('改为网页私聊后，重启会停用 QQ 收发。继续保存吗？')) return;
    save.disabled = true;
    message.textContent = '正在核验并保存…';
    try {
      message.textContent = (await api('/save-qq', selection)).message;
      activeQQ = selection.qq_mode !== 'web';
    } catch (error) { message.textContent = error.message; }
    finally { save.disabled = false; }
  };
})();
</script></body></html>
"""
