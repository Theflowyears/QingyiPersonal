"""Read completed drafts from the model's small JSON envelope."""

import json
import re


_JSON_DECODER = json.JSONDecoder()
_OPEN_BRACE = re.compile(r"\s*\{\s*")
_COLON = re.compile(r"\s*:\s*")
_COMMA = re.compile(r"\s*,\s*")
_FENCE = re.compile(r"\A\x60{3}(?:json\b\s*|\s*(?=\{))", re.I)
_ARR_PREFIX = re.compile(r"\[\s*\{")
_LABEL_HEAD = re.compile(r'\A(?:"?[ab]"?|候选[一二12])\s*[:：]')
_LINE_LABEL = re.compile(r'^[ \t]*(?:\*\*)?([ab])(?:\*\*)?(?:[ \t]*[.:：、][ \t]*|[ \t]+|(?=$))', re.I | re.M)
_EMBEDDED_JSON_OBJECT = re.compile(r'\{\s*"[ab]"\s*:')
_EMBEDDED_JSON_ARRAY = re.compile(r'\[\s*\{\s*"[ab]"\s*:')
_TORN_JSON_FRAGMENT = re.compile(r'\{\s*"[ab]"\s*:|"\s*[ab]\s*"\s*:')


def _clean_drafts(drafts):
    return [cleaned for item in drafts if (cleaned := str(item or "").strip())]


def completed_values(buffer):
    """Decode completed top-level strings, even when the last value is cut off."""
    decoder = _JSON_DECODER
    cursor = _OPEN_BRACE.match(buffer)
    if not cursor:
        return []
    pos = cursor.end()
    values = {}
    while pos < len(buffer):
        try:
            key, pos = decoder.raw_decode(buffer, pos)
            colon = _COLON.match(buffer, pos)
            if key not in ("a", "b") or key in values or not colon:
                break
            value, pos = decoder.raw_decode(buffer, colon.end())
        except (ValueError, TypeError):
            break
        if not isinstance(value, str):
            break
        values[key] = value
        separator = _COMMA.match(buffer, pos)
        if not separator:
            break
        pos = separator.end()
    return _clean_drafts(values.values())


def _read_json_array(payload):
    try:
        entries, _ = _JSON_DECODER.raw_decode(payload)
    except ValueError:
        return []
    if not isinstance(entries, list):
        return []
    drafts = {}
    for entry in entries:
        if not isinstance(entry, dict):
            return []
        for key, value in entry.items():
            if key not in ("a", "b") or key in drafts or not isinstance(value, str):
                return []
            drafts[key] = value
    return _clean_drafts(drafts[key] for key in ("a", "b") if key in drafts)


def read_reply(raw):
    """Normal replies pass through. A malformed envelope cannot become chat text."""
    text = str(raw or "").strip()
    if not text:
        return []
    fence = _FENCE.match(text)
    payload = text[fence.end():].strip() if fence else text
    if payload.startswith("{"):
        return completed_values(payload)
    if _ARR_PREFIX.match(payload):
        # The provider sometimes wraps the two fields in an array of objects.
        return _read_json_array(payload)
    if fence:
        return []
    arr_match = _EMBEDDED_JSON_ARRAY.search(payload)
    if arr_match:
        return _read_json_array(payload[arr_match.start():])
    obj_match = _EMBEDDED_JSON_OBJECT.search(payload)
    if obj_match:
        return completed_values(payload[obj_match.start():])
    labels = list(_LINE_LABEL.finditer(payload))
    if labels and labels[0].start() == 0 and len(labels) >= 2:
        if [label[1].lower() for label in labels] != ["a", "b"]:
            return []
        first, second = labels
        return _clean_drafts((payload[first.end():second.start()], payload[second.end():]))
    if _LABEL_HEAD.match(payload):
        return []
    if _TORN_JSON_FRAGMENT.search(payload):
        return []
    return [text]
