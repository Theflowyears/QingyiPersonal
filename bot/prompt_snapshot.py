"""Capture a bounded, redacted view of assembled model messages."""
import json
import os
import time
from pathlib import Path


def remember_prompt_snapshot(messages, kind="group", session="", mode=""):
    """留下「她这次真的看到了什么」的最后一份快照。

    面板上那个「提示词预览」以前只会重新拼一段文风块 —— 那是**我们以为**
    她会看到的，不是她真的看到的。这里落的是最终发出去的那一份。
    只存每类最新一条；图片的 base64 换成占位符（快照用来看结构，不是搬图）；
    文件 0600，只能通过管理员会话读。
    """
    try:
        items = []
        for m in (messages or []):
            c = m.get("content") if isinstance(m, dict) else None
            if isinstance(c, list):
                parts = []
                for seg in c:
                    if isinstance(seg, dict) and seg.get("type") == "image_url":
                        parts.append("[图片已省略]")
                    elif isinstance(seg, dict):
                        parts.append(str(seg.get("text") or ""))
                    else:
                        parts.append(str(seg))
                body = "\n".join(parts)
            else:
                body = str(c or "")
            items.append({"role": str((m or {}).get("role") or ""),
                          "chars": len(body), "text": body[:20000]})
        # 只留 items[:8] 是错的：剪掉的是**尾巴**，而这一轮的当前消息、时间语境、
        # 好感真值、看图提示全在最后几条。于是预览看着像样，实际把最要紧的部分
        # 全丢了（还骗过我一次：从快照里找不到好感真值，差点判成没注入）。
        # 现在留「开头的人格/上下文 + 结尾的最近几轮」，中间省略要显式标出来。
        count = len(items)
        if count > 12:
            head = items[:4]
            tail = items[-6:]
            gap = {"role": "system", "chars": 0,
                   "text": "……（中间省略 %d 条）……" % (count - len(head) - len(tail))}
            items = head + [gap] + tail
        snap = {"ts": time.time(), "kind": str(kind or "group")[:8],
                "session": str(session or "")[:60], "mode": str(mode or "")[:12],
                "count": count,
                "total_chars": sum(int(x["chars"]) for x in items),
                "messages": items}
        root = Path(os.getenv("DATA_DIR", "./data"))
        path = root / "prompt_snapshot.json"
        data = {}
        if path.exists():
            try:
                loaded = json.loads(path.read_text(encoding="utf-8"))
                data = loaded if isinstance(loaded, dict) else {}
            except Exception:
                data = {}
        data[snap["kind"]] = snap
        root.mkdir(parents=True, exist_ok=True)
        tmp = root / "prompt_snapshot.tmp"
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        try:
            os.chmod(tmp, 0o600)
        except Exception:
            pass
        tmp.replace(path)
        try:
            os.chmod(path, 0o600)
        except Exception:
            pass
        return True
    except Exception as e:
        print("[提示词快照] 写入失败 " + type(e).__name__, flush=True)
        return False
