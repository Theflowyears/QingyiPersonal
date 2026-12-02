"""Resolve a chat-completions URL while keeping the provider's API prefix."""

import re
from urllib.parse import urlsplit


def chat_endpoint(base):
    base = base.rstrip("/")
    if base.endswith("/chat/completions"):
        return base
    parsed = urlsplit(base)
    deepseek_root = parsed.hostname == "api.deepseek.com" and not parsed.path
    if not deepseek_root and not re.search(r"/v\d+(?:[a-z]+\d*)?$", parsed.path, re.IGNORECASE):
        base += "/v1"
    return base + "/chat/completions"
