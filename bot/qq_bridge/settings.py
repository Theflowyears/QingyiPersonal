"""QQ bridge process configuration and legacy model settings."""

import ceylan_runtime
import json
import os
from pathlib import Path
from project_config import BOT_TRIGGER_WORDS


ONEBOT_WS = os.getenv("ONEBOT_WS", "ws://127.0.0.1:3001").strip()
# Legacy compat - now handled by llm_router
OPENCLAW_URL = os.getenv("OPENCLAW_URL", "").strip()
OPENCLAW_TOKEN = os.getenv("OPENCLAW_GATEWAY_TOKEN", "").strip()

# Windows-compatible data directory
DATA_DIR = Path(os.getenv("DATA_DIR", "./data"))
DATA_DIR.mkdir(parents=True, exist_ok=True)

HOST_SHARE_DIR = os.getenv("HOST_SHARE_DIR", str(DATA_DIR / "share"))
CONTAINER_SHARE_DIR = os.getenv("CONTAINER_SHARE_DIR", str(DATA_DIR / "share"))

# 图片理解配置
# url：直接把 NapCat 给的图片 URL 传给模型；省流量，但要求模型服务能访问该 URL
# data_url：服务器先下载图片，再转 base64 data URL 传给模型；更稳，但更耗带宽和 token
IMAGE_SEND_MODE = os.getenv("IMAGE_SEND_MODE", "url").strip().lower()

# 单次用户消息最多带几张图片给模型
MAX_IMAGES_PER_MESSAGE = int(os.getenv("MAX_IMAGES_PER_MESSAGE", "3"))

# 用户说“上图/这图/图片”时，最多从群聊缓存里补几张最近图片
MAX_CONTEXT_IMAGES = int(os.getenv("MAX_CONTEXT_IMAGES", "2"))

# data_url 模式下，单张图片最大下载字节数，默认 4MB
MAX_IMAGE_DOWNLOAD_BYTES = int(os.getenv("MAX_IMAGE_DOWNLOAD_BYTES", str(4 * 1024 * 1024)))
# 群里文字先到、图片后到时，问图消息最多等几秒再找图
IMAGE_WAIT_AFTER_TEXT_SECONDS = float(os.getenv("IMAGE_WAIT_AFTER_TEXT_SECONDS", "2.0"))
# 补图时只取最近多少秒内的图片，避免拿很久以前的图乱答
RECENT_IMAGE_MAX_AGE_SECONDS = float(os.getenv("RECENT_IMAGE_MAX_AGE_SECONDS", "180"))
VISION_IMAGE_URL_FORMAT = os.getenv("VISION_IMAGE_URL_FORMAT", "object").strip().lower()

# 只有这些 QQ 号可以触发“任务模式”
# 改成你自己的 QQ 号；多个管理员就写多个。
ADMIN_QQ_IDS = set(filter(None, os.getenv("ADMIN_QQ_IDS", "").split(",")))
# 主人身份决定称呼与委托优先级，不取消安全隐私和个人边界。
MASTER_QQ_IDS = set(filter(None, os.getenv("MASTER_QQ_IDS", "").split(",")))
# 对主人的称呼：部署方自定义（公开仓库不内置任何真实昵称）
MASTER_DISPLAY_NAME = (os.getenv("MASTER_DISPLAY_NAME", "主人") or "主人").strip()


TRIGGER_WORDS = sorted(BOT_TRIGGER_WORDS)

# 测试用空发开关：设 QQ_DRY_RUN=1 时所有发送只打日志、不真的发到 QQ。
# 这是为了防止自动化测试/调试把假消息发进真实群。
QQ_DRY_RUN = os.getenv("QQ_DRY_RUN", "0").strip() == "1"
TTS_MAX_CHARS = int(os.getenv("TTS_MAX_CHARS", "300"))


IGNORE_SENDER_NAMES = ["Q群管家", "群管家", "QQ管家", "QQ小冰", "群机器人"]
IGNORE_USER_IDS = set()


# 任务模式最多连续输出几轮
MAX_TASK_STEPS = 6

# 普通聊天上下文轮数


# 主动触发时，额外给 OpenClaw 看的最近群消息条数
ACTIVE_GROUP_CONTEXT_LIMIT = int(os.getenv("ACTIVE_GROUP_CONTEXT_LIMIT", "15"))

# 每隔多久巡群一次：3小时
PERIODIC_REVIEW_INTERVAL_SECONDS = int(os.getenv("PERIODIC_REVIEW_INTERVAL_SECONDS", str(3 * 60 * 60)))

# 每个群最多缓存多少条最近消息
GROUP_CACHE_MAX_MESSAGES = 250

# 定时巡群要看的群。
# 空集合表示：所有机器人所在且收到过消息的群都巡。
# 如果只想巡指定群，写：PERIODIC_REVIEW_GROUPS = {"GROUP_ID_1", "GROUP_ID_2"}
PERIODIC_REVIEW_GROUPS = set()

BLOCKED_GROUP_IDS = ceylan_runtime.BLOCKED
PERIODIC_REVIEW_USE_IMAGES = os.getenv("PERIODIC_REVIEW_USE_IMAGES", "0").strip() == "1"

# 每轮巡群最多处理多少个群，防止一下子太耗 token
MAX_GROUPS_PER_REVIEW = 20

# 巡群状态落盘文件：保存缓存、last_seq、已发过的巡群回复，防止重启后失忆
PERIODIC_STATE_FILE = Path(os.getenv("PERIODIC_STATE_FILE", str(DATA_DIR / "periodic_state.json")))

# 群长期压缩记忆文件：不保存全部历史原文，只保存每个群的长期摘要
GROUP_MEMORY_STATE_FILE = Path(os.getenv("GROUP_MEMORY_STATE_FILE", str(DATA_DIR / "group_memory_state.json")))

# 每隔多久尝试压缩一次群记忆，默认 5 小时
GROUP_MEMORY_COMPACT_INTERVAL_SECONDS = int(os.getenv("GROUP_MEMORY_COMPACT_INTERVAL_SECONDS", str(5 * 60 * 60)))

# 每个群新增多少条消息后才值得压缩，避免频繁消耗 token
GROUP_MEMORY_MIN_NEW_MESSAGES = int(os.getenv("GROUP_MEMORY_MIN_NEW_MESSAGES", "20"))

# 单次压缩最多取多少条新消息
GROUP_MEMORY_RAW_LIMIT = int(os.getenv("GROUP_MEMORY_RAW_LIMIT", "140"))

# 长期摘要最大字符数，越小越省输入 token
GROUP_MEMORY_MAX_CHARS = int(os.getenv("GROUP_MEMORY_MAX_CHARS", "1800"))

# 普通回复时最多塞入多少字符长期摘要
GROUP_MEMORY_CONTEXT_MAX_CHARS = int(os.getenv("GROUP_MEMORY_CONTEXT_MAX_CHARS", "700"))


# 每轮对话保留的历史条数（user/assistant 各算一条，24 ≈ 12 轮）
# 注意：这里必须定义，否则 defaultdict 的 lambda 真正求值时会 NameError
MAX_HISTORY = int(os.getenv("MAX_HISTORY", "24"))


def get_openclaw_token():
    """Legacy OpenClaw gateway token.

    本项目已改用 llm_router 直连 DeepSeek/Qwen/GLM，OpenClaw 只是向后兼容路径；
    因此这里缺省返回空串而不是抛异常——没有它也能正常聊天。
    """
    token = os.getenv("OPENCLAW_GATEWAY_TOKEN", "").strip()
    if token:
        return token

    cfg_path = Path(os.getenv("CEYLAN_OPENCLAW_CONFIG", str(DATA_DIR / "openclaw.json")))
    if not cfg_path.exists():
        return ""

    try:
        cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
        return str(cfg.get("gateway", {}).get("auth", {}).get("token", ""))
    except Exception as e:
        print(f"[Legacy] 读取 OpenClaw 配置失败，忽略（直连模型仍可用）: {e}", flush=True)
        return ""


OPENCLAW_TOKEN = get_openclaw_token()

# 带图消息可绕过 OpenClaw，直接调用小米 MiMo OpenAI-compatible API
# 纯文本仍然走 OpenClaw
USE_DIRECT_MIMO_VISION = os.getenv("USE_DIRECT_MIMO_VISION", "1").strip() == "1"
MIMO_VISION_BASE_URL = os.getenv("MIMO_VISION_BASE_URL", "").strip().rstrip("/")
MIMO_VISION_API_KEY = os.getenv("MIMO_VISION_API_KEY", "").strip()
MIMO_VISION_MODEL = os.getenv("MIMO_VISION_MODEL", "mimo-v2.5").strip()
# 思考强度 Default：环境变量留空/未设置时不强制关闭也不强制开启，由模型默认决定
VISION_ENABLE_THINKING_RAW = os.getenv("VISION_ENABLE_THINKING", "").strip()
VISION_ENABLE_THINKING = VISION_ENABLE_THINKING_RAW in ("1", "true", "high", "medium", "low")
