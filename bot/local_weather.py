"""Read weather forecasts directly and render only fields the provider returned."""

import asyncio
from collections import OrderedDict
from datetime import date
import re
from threading import Lock
import time
from urllib.parse import quote

import httpx


SOURCES = ("wttr.in", "wttr.is")
FRESH_SECONDS = 300
STALE_SECONDS = 1200
_cache = OrderedDict()
_cache_lock = Lock()
_inflight = {}


def _number(value, minimum, maximum):
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return number if minimum <= number <= maximum else None


def _first(rows):
    return rows[0] if isinstance(rows, list) and rows and isinstance(rows[0], dict) else {}


def parse(city, source, payload):
    current = _first(payload.get("current_condition"))
    temp = _number(current.get("temp_C"), -100, 70)
    if temp is None:
        return None
    forecasts = []
    for day in (payload.get("weather") or [])[:3]:
        if not isinstance(day, dict):
            forecasts.append({})
            continue
        lo = _number(day.get("mintempC"), -100, 70)
        hi = _number(day.get("maxtempC"), -100, 70)
        try:
            day_date = date.fromisoformat(str(day.get("date"))).isoformat()
        except ValueError:
            day_date = ""
        chances = [_number(h.get("chanceofrain"), 0, 100) for h in (day.get("hourly") or []) if isinstance(h, dict)]
        forecasts.append({"date": day_date, "min": lo, "max": hi,
                          "rain": max((n for n in chances if n is not None), default=None)})
    first = forecasts[0] if forecasts else {}
    second = forecasts[1] if len(forecasts) > 1 else {}
    label = _first(current.get("lang_zh")).get("value") or _first(current.get("weatherDesc")).get("value")
    return {"city": city, "source": source, "now_temp": temp,
            "desc": re.sub(r"[\r\n]+", " ", str(label or ""))[:55],
            "feels": _number(current.get("FeelsLikeC"), -120, 85),
            "humidity": _number(current.get("humidity"), 0, 100),
            "wind": _number(current.get("windspeedKmph"), 0, 500),
            "forecast": forecasts, "today_min": first.get("min"), "today_max": first.get("max"),
            "rain_chance": first.get("rain"), "tomorrow_min": second.get("min"), "tomorrow_max": second.get("max")}


async def _fetch(city):
    async with httpx.AsyncClient(timeout=1.9, follow_redirects=False) as client:
        async def request(source, delay):
            if delay:
                await asyncio.sleep(delay)
            try:
                response = await client.get(f"https://{source}/{quote(city, safe='')}",
                                            params={"format": "j1", "lang": "zh"})
                response.raise_for_status()
                return parse(city, source, response.json())
            except (httpx.HTTPError, ValueError, TypeError, AttributeError) as exc:
                print(f"[天气] provider={source} outcome={type(exc).__name__}", flush=True)
                return None

        tasks = [asyncio.create_task(request(source, i * 0.27)) for i, source in enumerate(SOURCES)]
        try:
            for result in asyncio.as_completed(tasks, timeout=2.2):
                if (parsed := await result) is not None:
                    return parsed
        except TimeoutError:
            print("[天气] 数据服务超时", flush=True)
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
    return None


async def get(city):
    city = str(city or "").strip()
    if not re.fullmatch(r"[\w .,'’()-]{1,48}", city):
        return None
    key = city.casefold()
    with _cache_lock:
        cached = _cache.get(key)
        if cached and time.monotonic() - cached[0] <= FRESH_SECONDS:
            _cache.move_to_end(key)
            return dict(cached[1])

    slot = (asyncio.get_running_loop(), key)
    async def refresh():
        try:
            result = await _fetch(city)
            if result:
                with _cache_lock:
                    _cache[key] = (time.monotonic(), result)
                    _cache.move_to_end(key)
                    while len(_cache) > 64:
                        _cache.popitem(last=False)
                return dict(result)
            if cached and time.monotonic() - cached[0] <= STALE_SECONDS:
                return {**cached[1], "stale": True}
            return None
        finally:
            with _cache_lock:
                _inflight.pop(slot, None)

    with _cache_lock:
        task = _inflight.get(slot)
        if task is None:
            task = asyncio.create_task(refresh())
            _inflight[slot] = task
    return await asyncio.shield(task)


def forecast_day(question):
    query = str(question or "")
    if re.search(r"下(?:个)?(?:周|星期|礼拜)|(?:未来|接下来)?(?:一周|[四五六七八九十4-9]\s*天)|大后天", query):
        return None
    if "后天" in query:
        return 2
    return 1 if re.search(r"明天|明早|明晚|明日", query) else 0


def cold_followup(city, data, address=""):
    if data.get("stale") or data.get("city") != city:
        return ""
    real = _number(data.get("now_temp"), -100, 70)
    feels = _number(data.get("feels"), -120, 85)
    if real is None or (feels if feels is not None else real) > 16:
        return ""
    who = (str(address).strip() + "，") if address else ""
    degree = f"现在才 {real}℃" if real <= 16 else f"现在 {real}℃，体感只有 {feels}℃"
    return f"{who}你那边（{city}）{degree}，出门记得穿暖一点。"


def render(city, data, question="", *, place=None):
    place = place or city
    if not data:
        return f"{place}的天气暂时没查到。"
    offset = forecast_day(question)
    if offset is None:
        return f"我这里只能查到{city}今天到后天的天气。"
    label = ("今天", "明天", "后天")[offset]
    forecast = data.get("forecast")
    forecasts = forecast if isinstance(forecast, list) else []
    if not forecasts:
        forecasts = [{"min": data.get("today_min"), "max": data.get("today_max"), "rain": data.get("rain_chance")},
                     {"min": data.get("tomorrow_min"), "max": data.get("tomorrow_max")}]
    day = forecasts[offset] if len(forecasts) > offset else {}
    parts = []
    if not offset and data.get("now_temp") is not None:
        desc = data.get("desc") or ""
        parts.append(f"现在 {data['now_temp']}℃" + (f"，{desc}" if desc else ""))
        feels = _number(data.get("feels"), -120, 85)
        if feels is not None and feels != _number(data["now_temp"], -100, 70):
            parts.append(f"体感 {feels}℃")
    if day.get("min") is not None and day.get("max") is not None:
        parts.append(f"{label} {day['min']}–{day['max']}℃")
    if day.get("rain") is not None:
        parts.append(f"{label}最高降雨概率 {day['rain']}%")
        if _number(day["rain"], 0, 100) is not None and int(day["rain"]) >= 60:
            parts.append("出门带把伞比较稳妥")
    if not offset and day.get("max") is None and isinstance(forecast, str) and forecast.strip():
        parts.append(re.sub(r"\s+", " ", forecast.strip())[:90].rstrip("。"))
    if not parts:
        return f"{place}{label}的预报暂时没查到。"
    tail = "（近期缓存）" if data.get("stale") else ""
    return f"{place}，" + "，".join(parts) + "。" + tail
