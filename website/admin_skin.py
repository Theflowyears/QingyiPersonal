"""Locally hosted assets and template for the administration console."""
import os
from pathlib import Path

from markupsafe import escape

WEB_ROOT = Path(__file__).resolve().parent
STATIC_DIR = WEB_ROOT / "static"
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


def dashboard_page():
    display_name = os.getenv("BOT_DISPLAY_NAME", "").strip() or "QQ AI 助手"
    template = DASHBOARD_TEMPLATE_PATH.read_text(encoding="utf-8")
    return template.replace("{{ASSET_VER}}", asset_version()).replace(
        "{{BOT_NAME}}", str(escape(display_name)))


def chat_page(read_only=False):
    display_name = os.getenv("BOT_DISPLAY_NAME", "").strip() or "QQ AI 助手"
    template = CHAT_TEMPLATE_PATH.read_text(encoding="utf-8")
    return template.replace("{{ASSET_VER}}", asset_version()).replace(
        "{{READ_ONLY}}", "true" if read_only else "false").replace(
        "{{BOT_NAME}}", str(escape(display_name)))
