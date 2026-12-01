"""Direct media analysis and bounded table statistics for QQ attachments."""

import asyncio
import csv
from decimal import Decimal, InvalidOperation
import io
import re
from urllib.parse import urlsplit
import xml.etree.ElementTree as ET
import zipfile

import httpx


MAX_FILE = 2 * 1024 * 1024
MAX_ROWS = 3000
MAX_COLUMNS = 60
_QQ_MEDIA = {"multimedia.nt.qq.com.cn", "gchat.qpic.cn", "c2cpicdw.qpic.cn", "ftn.qq.com"}


def allowed_url(value):
    try:
        url = urlsplit(str(value or ""))
        return (url.scheme == "https" and url.hostname in _QQ_MEDIA
                and not url.username and not url.password and url.port in (None, 443))
    except ValueError:
        return False


def _read_xml(archive, name, *, budget=MAX_FILE):
    info = archive.getinfo(name)
    cap = max(1, int(budget))
    if info.file_size > cap:
        raise ValueError("表格内容超过本地读取上限")
    with archive.open(info) as stream:
        payload = stream.read(cap + 1)
    if len(payload) > cap:
        raise ValueError("表格内容超过本地读取上限")
    head = payload[:4096].upper()
    if b"<!DOCTYPE" in head or b"<!ENTITY" in head:
        raise ValueError("不支持含实体声明的表格文件")
    return ET.fromstring(payload), len(payload)


def _xlsx_rows(raw):
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        paths = sorted((p for p in archive.namelist() if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", p)),
                       key=lambda p: int(re.search(r"\d+", p)[0]))
        if not paths:
            raise ValueError("文件内没有工作表")
        remaining = MAX_FILE
        shared = []
        if "xl/sharedStrings.xml" in archive.namelist():
            shared_root, used = _read_xml(archive, "xl/sharedStrings.xml", budget=remaining)
            remaining -= used
            for field in shared_root.findall("{*}si"):
                shared.append("".join(t.text or "" for t in field.iterfind(".//{*}t")))
        root, _ = _read_xml(archive, paths[0], budget=max(1, remaining))
        rows = []
        for row in root.iterfind(".//{*}sheetData/{*}row"):
            output = []
            for cell in row.findall("{*}c"):
                index = 0
                for c in re.match(r"[A-Z]{0,3}", cell.get("r", ""))[0]:
                    index = index * 26 + ord(c) - 64
                index = index - 1 if index else len(output)
                if index >= MAX_COLUMNS:
                    continue
                output.extend([None] * (index + 1 - len(output)))
                value = cell.findtext("{*}v", "")
                kind = cell.get("t", "n")
                if kind == "s" and value.isdigit() and len(value) <= 7 and int(value) < len(shared):
                    value = shared[int(value)]
                elif kind == "inlineStr":
                    value = "".join(t.text or "" for t in cell.iterfind(".//{*}t"))
                elif kind in ("b", "e"):
                    value = ""
                output[index] = value
            rows.append(output)
            if len(rows) > MAX_ROWS:
                break
        return rows, len(paths)


def inspect_table(raw):
    if raw.startswith(b"PK\x03\x04"):
        rows, count = _xlsx_rows(raw)
        caption = f"工作簿包含 {count} 张表，以下是第 1 张表的统计。"
    else:
        if b"\x00" in raw or raw.lstrip().startswith(b"<"):
            raise ValueError("请发 CSV 或 XLSX 文件")
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = raw.decode("gb18030")
        if not any(sep in text[:10000] for sep in (",", "\t", ";", "\n")):
            raise ValueError("识别不到表格分隔符")
        try:
            dialect = csv.Sniffer().sniff(text[:4096], delimiters=",\t;")
        except csv.Error:
            dialect = "excel"
        rows = []
        for row in csv.reader(io.StringIO(text), dialect):
            rows.append(row[:MAX_COLUMNS])
            if len(rows) > MAX_ROWS:
                break
        caption = "CSV 的前部统计。" if len(rows) > MAX_ROWS else "CSV 统计。"

    rows = [r for r in rows if any(r)][:MAX_ROWS]
    if not rows:
        raise ValueError("表格没有内容")
    width = max(map(len, rows))
    results = []
    for column in range(width):
        numbers = []
        for row in rows:
            token = str(row[column] or "").strip() if column < len(row) else ""
            if not re.fullmatch(r"[-+]?\d{1,18}(?:\.\d{1,12})?", token):
                continue
            try:
                numbers.append(Decimal(token))
            except InvalidOperation:
                continue
        if numbers:
            total = sum(numbers)
            results.append(f"第 {column+1} 列：{len(numbers)} 个数值，合计 {total:f}，平均 {total / len(numbers):.4f}。")
    budget = f"显示前 {MAX_ROWS} 行的计算。" if len(rows) == MAX_ROWS else ""
    return "\n".join([caption, f"读取到 {len(rows)} 行非空记录、最多 {width} 列。{budget}", *results[:12]])


async def table(url):
    if not allowed_url(url):
        return {"ok": False, "error": "请通过 QQ 发原始 CSV 或 XLSX 附件"}
    try:
        async with httpx.AsyncClient(timeout=8, follow_redirects=False) as client:
            async with client.stream("GET", url) as response:
                response.raise_for_status()
                data = bytearray()
                async for part in response.aiter_bytes(65536):
                    data.extend(part)
                    if len(data) > MAX_FILE:
                        raise ValueError("附件超过 2 MB，请拆分后再发")
        return {"ok": True, "text": await asyncio.to_thread(inspect_table, bytes(data))}
    except (ValueError, ET.ParseError, zipfile.BadZipFile, httpx.HTTPError, csv.Error) as exc:
        return {"ok": False, "error": str(exc)[:80] if isinstance(exc, ValueError) else type(exc).__name__}


async def video(url):
    if not allowed_url(url):
        return {"ok": False, "error": "请通过 QQ 发送原始视频附件"}
    import bili_vision
    try:
        result = await asyncio.wait_for(bili_vision.understand({}, None, url), 65)
    except TimeoutError:
        return {"ok": False, "error": "视频解析超过等待时间"}
    if not result.get("ok"):
        return {"ok": False, "error": result.get("reason") or "视频暂时读不到"}
    return {"ok": True, "text": bili_vision.to_prompt(result, budget=1800)}
