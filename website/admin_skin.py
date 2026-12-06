"""Locally hosted assets and template for the administration console."""
import json
import os
from pathlib import Path

from markupsafe import escape

WEB_ROOT = Path(__file__).resolve().parent
STATIC_DIR = WEB_ROOT / "static"
SANCTUM_DIR = STATIC_DIR / "sanctum"
SANCTUM_INDEX_PATH = SANCTUM_DIR / "index.html"
DASHBOARD_TEMPLATE_PATH = WEB_ROOT / "console.html"
CHAT_TEMPLATE_PATH = WEB_ROOT / "chat.html"
ASSET_TYPES = {
    "console.css": "text/css",
    "console.js": "application/javascript",
    "console-legacy.css": "text/css",
    "chat.css": "text/css",
    "chat.js": "application/javascript",
    "chat-icon.svg": "image/svg+xml",
    "chat-192.png": "image/png",
    "chat-512.png": "image/png",
}


def asset_version():
    versions = []
    for name in ASSET_TYPES:
        try:
            versions.append((STATIC_DIR / name).stat().st_mtime_ns)
        except OSError:
            continue
    return str(max(versions, default=1))


def classic_dashboard_page():
    """Serve the preserved classic console backup (website/console.html)."""
    display_name = os.getenv("BOT_DISPLAY_NAME", "").strip() or "QQ AI 助手"
    template = DASHBOARD_TEMPLATE_PATH.read_text(encoding="utf-8")
    return template.replace("{{ASSET_VER}}", asset_version()).replace(
        "{{BOT_NAME}}", str(escape(display_name)))


def dashboard_page():
    """Serve the Sanctum React console when built, falling back to classic."""
    display_name = os.getenv("BOT_DISPLAY_NAME", "").strip() or "清漪"
    if SANCTUM_INDEX_PATH.is_file():
        role = "admin"
        username = ""
        try:
            from flask import has_request_context, session
            if has_request_context() and session.get("ceylan_admin"):
                role = "observer" if session.get("ceylan_role") == "observer" else "admin"
                username = (
                    os.getenv("CEYLAN_OBSERVER_USER", "").strip()
                    if role == "observer"
                    else os.getenv("CEYLAN_ADMIN_USER", "ceylan")
                )
        except Exception:
            pass
        boot_payload = json.dumps({
            "botName": display_name,
            "basePath": "/admin/dashboard",
            "chatUrl": "/admin/chat",
            "classicUrl": "/admin/classic",
            "logoutUrl": "/admin/logout",
            "deploymentUrl": "/admin/deployment",
            "production": True,
            "role": role,
            "username": username,
        }, ensure_ascii=False)
        boot_script = "<script>window.__SANCTUM_BOOT__=%s;</script>" % boot_payload
        html = SANCTUM_INDEX_PATH.read_text(encoding="utf-8")
        return (
            html.replace("<!-- SANCTUM_BOOT -->", boot_script)
            .replace("{{BOT_NAME}}", str(escape(display_name)))
            .replace("{{ASSET_VER}}", asset_version())
        )
    return classic_dashboard_page()


def chat_page(read_only=False):
    display_name = os.getenv("BOT_DISPLAY_NAME", "").strip() or "QQ AI 助手"
    template = CHAT_TEMPLATE_PATH.read_text(encoding="utf-8")
    return template.replace("{{ASSET_VER}}", asset_version()).replace(
        "{{READ_ONLY}}", "true" if read_only else "false").replace(
        "{{BOT_NAME}}", str(escape(display_name)))
