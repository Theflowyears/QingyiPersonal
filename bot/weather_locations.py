"""Private, operator-confirmed locations used only in weather conversations."""
import json
import os
from pathlib import Path
import re


_NAME = re.compile(r"[\w· .-]{1,36}")
_CITY = re.compile(r"[\w .,'’()-]{1,48}")


def load():
    path = Path(os.getenv("DATA_DIR", "./data")) / "personas" / "weather_locations.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as exc:
        print("[城市设置] 读取失败 " + type(exc).__name__, flush=True)
        return {}
    return data if isinstance(data, dict) and data.get("version") == 1 else {}


def _city(entry):
    value = str(entry.get("city") or "").strip() if isinstance(entry, dict) else ""
    return value if _CITY.fullmatch(value) else ""


def speaker_city(data, speaker_id, owner=False):
    uid = str(speaker_id or "")
    if owner:
        owner_entry = data.get("owner")
        if isinstance(owner_entry, dict) and (not uid or uid == str(owner_entry.get("id") or "")):
            city = _city(owner_entry)
            if city:
                return city
        return str(os.getenv("MASTER_WEATHER_CITY", "")).strip()
    members = data.get("members")
    return _city(members.get(uid)) if isinstance(members, dict) and uid else ""


def named_location(data, text):
    """Recognize a configured contact only when the name modifies the weather query."""
    members = data.get("members")
    if not isinstance(members, dict):
        return None
    eligible = []
    for member in members.values():
        name = str(member.get("name") or "").strip() if isinstance(member, dict) else ""
        city = _city(member)
        if not city or not _NAME.fullmatch(name):
            continue
        subject = (re.escape(name) + r"(?:那边|那里|那儿|那|所在地|家里|所在城市|的)?"
                   r"(?:今天|明天|后天|明早|现在)?(?:的)?\s*"
                   r"(?:天气|气温|下雨|冷不冷|热不热|几度|多少度|降温)")
        found = re.search(subject, str(text or ""))
        if found:
            eligible.append((found.start(), -len(name), name, city))
    if not eligible:
        return None
    _, _, name, city = min(eligible)
    return name, city
